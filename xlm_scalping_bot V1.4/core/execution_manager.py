"""
실행 관리자 V1.2

주문 생성, 체결 관리, 청산 실행
- ExitType 정확한 추적 (A1 버그 수정)
- Trade logging + DB 저장 (A2)
- Re-quote + taker fallback 옵션 (C)
"""
import asyncio
from decimal import Decimal
from datetime import datetime, timedelta
from typing import Optional, Tuple, TYPE_CHECKING
from dataclasses import dataclass
import logging

from config.settings import (
    MARKET, ENTRY, EXIT, FEE_RATE, BASE_CURRENCY
)
from api.upbit_rest import UpbitRestClient, OrderResult, UpbitAPIError
from core.state_machine import (
    BotContext, StateMachine, BotState, PositionState, Position
)
from data.orderbook_manager import OrderbookManager
from strategy.entry_signal import EntrySignal
from strategy.exit_signal import ExitType
from utils.tick_utils import round_down_to_tick, add_ticks
from utils.time_utils import now_utc, seconds_since, format_iso8601

if TYPE_CHECKING:
    from db.database import Database
    from utils.logger import TradeLogger

logger = logging.getLogger("xlm_bot")


# Execution 설정값 - 설정파일에서 import 시도, 없으면 기본값
try:
    from config.settings import EXECUTION
except ImportError:
    # 기본값 사용
    class _DefaultExecution:
        ENABLE_REQUOTE = False
        REQUOTE_INTERVAL_SEC = 2.0
        MAX_REQUOTE_COUNT = 3
        ENABLE_TAKER_FALLBACK = False
    EXECUTION = _DefaultExecution()


@dataclass
class TradeResult:
    """거래 결과 (로깅/DB 저장용)"""
    trade_id: Optional[int] = None
    symbol: str = MARKET
    entry_time: Optional[datetime] = None
    exit_time: Optional[datetime] = None
    entry_price: Optional[Decimal] = None
    exit_price: Optional[Decimal] = None
    qty: Optional[Decimal] = None
    pnl_krw: Optional[Decimal] = None
    pnl_pct: Optional[Decimal] = None
    fees_krw: Optional[Decimal] = None
    exit_type: Optional[str] = None
    strategy_mode: Optional[str] = None
    entry_order_uuid: Optional[str] = None
    exit_order_uuid: Optional[str] = None


class ExecutionManager:
    """
    주문 실행 관리 V1.2
    
    - 진입 주문: limit + post_only (re-quote 지원)
    - TP 주문: limit + post_only (re-quote 지원)
    - SL/TimeStop: marketable limit (best_bid - 1*tick)
    - 긴급 청산: market 주문
    - Exit type 정확한 추적
    - Trade 로깅 + DB 저장
    """
    
    def __init__(
        self,
        rest_client: UpbitRestClient,
        state_machine: StateMachine,
        orderbook_mgr: OrderbookManager,
        db: Optional['Database'] = None,
        trade_logger: Optional['TradeLogger'] = None
    ):
        self.rest = rest_client
        self.sm = state_machine
        self.ctx = state_machine.ctx
        self.orderbook_mgr = orderbook_mgr
        self.db = db
        self.trade_logger = trade_logger
        
        # Re-quote 상태 추적
        self._entry_requote_count = 0
        self._tp_requote_count = 0
        self._last_entry_price: Optional[Decimal] = None
        self._last_tp_price: Optional[Decimal] = None
    
    # =========================================================================
    # 진입 주문 (re-quote 지원)
    # =========================================================================
    
    async def submit_entry_order(
        self,
        signal: EntrySignal,
        tick_size: Decimal,
        strategy_mode: str = ""
    ) -> Optional[OrderResult]:
        """
        진입 주문 제출
        
        Args:
            signal: 진입 신호
            tick_size: 호가 단위
            strategy_mode: 'TREND' | 'RANGE'
        
        Returns:
            OrderResult 또는 None (실패시)
        """
        if not signal.should_enter or not signal.price or not signal.quantity:
            logger.warning("Invalid entry signal")
            return None
        
        try:
            # limit + post_only
            result = await self.rest.create_order(
                market=MARKET,
                side='bid',
                volume=signal.quantity,
                price=signal.price,
                ord_type='limit',
                time_in_force='post_only'
            )
            
            # 상태 업데이트
            self.ctx.position.entry_order_uuid = result.uuid
            self.ctx.position.entry_order_time = now_utc()
            self.ctx.position.entry_price = signal.price
            self.ctx.position.entry_qty = signal.quantity
            self.ctx.position.strategy_mode = strategy_mode  # V1.2
            
            # Re-quote 상태 초기화
            self._entry_requote_count = 0
            self._last_entry_price = signal.price
            
            self.sm.transition_position_state(
                PositionState.ENTRY_PENDING,
                f"Entry order submitted: {result.uuid}"
            )
            
            logger.info(
                f"Entry order submitted: uuid={result.uuid}, "
                f"price={signal.price}, qty={signal.quantity}, mode={strategy_mode}"
            )
            
            return result
            
        except UpbitAPIError as e:
            logger.error(f"Entry order failed: {e.name} - {e.message}")
            
            # post_only rejected (maker 될 수 없음)
            if 'post_only' in e.message.lower():
                logger.warning("post_only rejected - market too aggressive")
            
            return None
        
        except Exception as e:
            logger.error(f"Entry order exception: {e}")
            return None
    
    async def check_entry_fill(self, tick_size: Decimal, atr: float) -> bool:
        """
        진입 주문 체결 확인 (re-quote 지원)
        
        Returns:
            처리 완료 여부 (상태 전이 발생)
        """
        position = self.ctx.position
        
        if not position.entry_order_uuid:
            return False
        
        try:
            order = await self.rest.get_order(position.entry_order_uuid)
        except Exception as e:
            logger.error(f"Get order failed: {e}")
            return False
        
        # 체결 완료 (done)
        if order.state == 'done':
            return await self._handle_entry_filled(order, tick_size, atr)
        
        # 부분 체결 + 타임아웃
        elapsed = seconds_since(position.entry_order_time)
        
        # Re-quote 로직 (C 기능)
        if EXECUTION.ENABLE_REQUOTE and elapsed < ENTRY.ENTRY_TIMEOUT_SEC:
            if await self._maybe_requote_entry(order, tick_size):
                return False  # re-quote 진행 중
        
        timeout = ENTRY.ENTRY_TIMEOUT_SEC
        
        if elapsed >= timeout:
            if order.executed_volume > 0:
                # 부분 체결 - 남은 거 취소 후 진행
                await self._cancel_order(position.entry_order_uuid)
                return await self._handle_entry_filled(order, tick_size, atr)
            else:
                # 미체결 - 취소 후 FLAT
                await self._cancel_order(position.entry_order_uuid)
                self.ctx.position.reset()
                self.sm.transition_position_state(
                    PositionState.FLAT,
                    f"Entry timeout ({elapsed:.1f}s), no fill"
                )
                return True
        
        return False
    
    async def _maybe_requote_entry(
        self,
        order: OrderResult,
        tick_size: Decimal
    ) -> bool:
        """
        진입 주문 re-quote (가격 변동 시)
        
        Returns:
            True if re-quote 수행됨
        """
        if self._entry_requote_count >= EXECUTION.MAX_REQUOTE_COUNT:
            return False
        
        elapsed = seconds_since(self.ctx.position.entry_order_time)
        if elapsed < EXECUTION.REQUOTE_INTERVAL_SEC:
            return False
        
        # 현재 best_bid 확인
        best_bid = self.orderbook_mgr.best_bid
        if not best_bid:
            return False
        
        # 가격이 변했는지 확인
        if self._last_entry_price and best_bid == self._last_entry_price:
            return False
        
        # 기존 주문 취소
        await self._cancel_order(order.uuid)
        
        try:
            # 새 가격으로 재주문
            new_result = await self.rest.create_order(
                market=MARKET,
                side='bid',
                volume=order.remaining_volume,
                price=best_bid,
                ord_type='limit',
                time_in_force='post_only'
            )
            
            self.ctx.position.entry_order_uuid = new_result.uuid
            self.ctx.position.entry_order_time = now_utc()
            self.ctx.position.entry_price = best_bid
            self._last_entry_price = best_bid
            self._entry_requote_count += 1
            
            logger.info(
                f"Entry re-quote #{self._entry_requote_count}: "
                f"{order.price} -> {best_bid}"
            )
            
            return True
            
        except UpbitAPIError as e:
            if 'post_only' in e.message.lower():
                # Taker fallback (옵션)
                if EXECUTION.ENABLE_TAKER_FALLBACK:
                    return await self._taker_entry_fallback(order.remaining_volume, tick_size)
            logger.warning(f"Entry re-quote failed: {e}")
            return False
    
    async def _taker_entry_fallback(
        self,
        volume: Decimal,
        tick_size: Decimal
    ) -> bool:
        """Taker fallback 진입 (IOC)"""
        best_ask = self.orderbook_mgr.best_ask
        if not best_ask:
            return False
        
        try:
            result = await self.rest.create_order(
                market=MARKET,
                side='bid',
                volume=volume,
                price=best_ask,
                ord_type='limit',
                time_in_force='ioc'  # Immediate or Cancel
            )
            
            self.ctx.position.entry_order_uuid = result.uuid
            self.ctx.position.entry_order_time = now_utc()
            self.ctx.position.entry_price = best_ask
            
            logger.warning(f"Entry taker fallback: {result.uuid} at {best_ask}")
            return True
            
        except Exception as e:
            logger.error(f"Taker fallback failed: {e}")
            return False
    
    async def _handle_entry_filled(
        self,
        order: OrderResult,
        tick_size: Decimal,
        atr: float
    ) -> bool:
        """진입 체결 처리"""
        position = self.ctx.position
        
        # 체결 정보 저장
        executed_qty = order.executed_volume
        avg_price = order.avg_price or order.price
        
        position.entry_fill_price = avg_price
        position.entry_fill_qty = executed_qty
        position.entry_fill_time = now_utc()
        
        # 청산 레벨 계산
        from strategy.exit_signal import ExitSignalGenerator
        exit_gen = ExitSignalGenerator(self.orderbook_mgr)
        
        tp_price, sl_trigger, time_stop_deadline = exit_gen.calculate_exit_levels(
            avg_price, atr, tick_size
        )
        
        position.tp_price = tp_price
        position.sl_trigger = sl_trigger
        position.time_stop_deadline = time_stop_deadline
        
        # TP 주문의 pending_exit_type 설정 (V1.2 핵심)
        position.pending_exit_type = ExitType.TP.name
        
        # 상태 전이
        self.sm.transition_position_state(
            PositionState.LONG,
            f"Entry filled: price={avg_price}, qty={executed_qty}"
        )
        
        logger.info(
            f"Entry filled: price={avg_price}, qty={executed_qty}, "
            f"TP={tp_price}, SL={sl_trigger}"
        )
        
        # TP 주문 제출
        await self._submit_tp_order(tick_size)
        
        # Re-quote 상태 초기화
        self._tp_requote_count = 0
        self._last_tp_price = tp_price
        
        return True
    
    async def _submit_tp_order(self, tick_size: Decimal) -> Optional[str]:
        """TP 주문 제출"""
        position = self.ctx.position
        
        if not position.entry_fill_qty or not position.tp_price:
            return None
        
        try:
            result = await self.rest.create_order(
                market=MARKET,
                side='ask',
                volume=position.entry_fill_qty,
                price=position.tp_price,
                ord_type='limit',
                time_in_force='post_only'
            )
            
            position.tp_order_uuid = result.uuid
            position.pending_exit_type = ExitType.TP.name  # V1.2
            logger.info(f"TP order submitted: {result.uuid} at {position.tp_price}")
            
            return result.uuid
            
        except UpbitAPIError as e:
            # post_only rejected - 1틱 올려서 재시도 (1회)
            if 'post_only' in e.message.lower():
                new_tp = add_ticks(position.tp_price, 1, tick_size)
                logger.warning(f"TP post_only rejected, retrying at {new_tp}")
                
                try:
                    result = await self.rest.create_order(
                        market=MARKET,
                        side='ask',
                        volume=position.entry_fill_qty,
                        price=new_tp,
                        ord_type='limit',
                        time_in_force='post_only'
                    )
                    position.tp_order_uuid = result.uuid
                    position.tp_price = new_tp
                    position.pending_exit_type = ExitType.TP.name
                    return result.uuid
                except Exception:
                    pass
            
            logger.error(f"TP order failed: {e}")
            return None
    
    # =========================================================================
    # 청산 주문 (exit_type 추적)
    # =========================================================================
    
    async def execute_exit(
        self,
        exit_type: ExitType,
        tick_size: Decimal
    ) -> bool:
        """
        청산 실행
        
        Args:
            exit_type: 청산 유형 (SL, TIME_STOP)
            tick_size: 호가 단위
        
        Returns:
            성공 여부
        """
        position = self.ctx.position
        
        # V1.2: pending_exit_type 저장 (핵심!)
        position.pending_exit_type = exit_type.name
        
        # TP 주문 취소
        if position.tp_order_uuid:
            await self._cancel_order(position.tp_order_uuid)
            position.tp_order_uuid = None
        
        # marketable limit 주문 (best_bid - 1tick)
        best_bid = self.orderbook_mgr.best_bid
        if not best_bid:
            # 호가 없으면 시장가
            return await self._emergency_market_sell(exit_type)
        
        exit_price = add_ticks(best_bid, -1, tick_size)
        
        try:
            result = await self.rest.create_order(
                market=MARKET,
                side='ask',
                volume=position.entry_fill_qty,
                price=exit_price,
                ord_type='limit'  # post_only 없음
            )
            
            position.exit_order_uuid = result.uuid
            position.exit_order_time = now_utc()
            
            self.sm.transition_position_state(
                PositionState.EXIT_PENDING,
                f"{exit_type.name} order submitted: {result.uuid}"
            )
            
            logger.info(f"{exit_type.name} order: {result.uuid} at {exit_price}")
            return True
            
        except Exception as e:
            logger.error(f"Exit order failed: {e}")
            return await self._emergency_market_sell(exit_type)
    
    async def check_exit_fill(self) -> bool:
        """
        청산 주문 체결 확인
        
        Returns:
            처리 완료 여부
        """
        position = self.ctx.position
        
        if not position.exit_order_uuid:
            return False
        
        try:
            order = await self.rest.get_order(position.exit_order_uuid)
        except Exception as e:
            logger.error(f"Get exit order failed: {e}")
            return False
        
        # 체결 완료
        if order.state == 'done':
            # V1.2: 저장된 pending_exit_type 사용
            exit_type_str = position.pending_exit_type or ExitType.SL.name
            exit_type = ExitType[exit_type_str] if exit_type_str in ExitType.__members__ else ExitType.SL
            return await self._finalize_trade(order, exit_type)
        
        # 타임아웃 체크
        elapsed = seconds_since(position.exit_order_time)
        
        if elapsed >= EXIT.SL_FILL_TIMEOUT_SEC:
            # 남은 수량 시장가 매도
            remaining = order.remaining_volume
            
            if remaining > 0:
                await self._cancel_order(position.exit_order_uuid)
                await self._market_sell_remaining()
            
            # finalize는 마지막에
            exit_type_str = position.pending_exit_type or ExitType.SL.name
            exit_type = ExitType[exit_type_str] if exit_type_str in ExitType.__members__ else ExitType.SL
            return await self._finalize_trade(order, exit_type)
        
        return False
    
    async def check_tp_fill(self) -> bool:
        """
        TP 체결 확인
        
        Returns:
            True if TP filled
        """
        position = self.ctx.position
        
        if not position.tp_order_uuid:
            return False
        
        try:
            order = await self.rest.get_order(position.tp_order_uuid)
        except Exception as e:
            logger.error(f"Get TP order failed: {e}")
            return False
        
        if order.state == 'done':
            logger.info(f"TP filled: {position.tp_order_uuid}")
            # V1.2: TP는 명시적으로 ExitType.TP 사용
            position.pending_exit_type = ExitType.TP.name
            return await self._finalize_trade(order, ExitType.TP)
        
        # TP Re-quote (C 기능)
        if EXECUTION.ENABLE_REQUOTE:
            await self._maybe_requote_tp(order, self.ctx.tick_size)
        
        return False
    
    async def _maybe_requote_tp(
        self,
        order: OrderResult,
        tick_size: Decimal
    ) -> bool:
        """TP 주문 re-quote"""
        if self._tp_requote_count >= EXECUTION.MAX_REQUOTE_COUNT:
            return False
        
        # TP는 더 보수적으로 re-quote (가격이 유리해졌을 때만)
        best_ask = self.orderbook_mgr.best_ask
        if not best_ask:
            return False
        
        # 현재 TP 가격보다 best_ask가 높으면 re-quote 고려
        # (실제로는 TP를 낮추는 건 비합리적이므로 패스)
        return False
    
    async def _emergency_market_sell(self, exit_type: ExitType) -> bool:
        """긴급 시장가 매도"""
        position = self.ctx.position
        
        # V1.2: pending_exit_type 저장
        if exit_type == ExitType.EMERGENCY:
            position.pending_exit_type = ExitType.EMERGENCY.name
        
        # 잔고 재조회
        xlm_balance = await self.rest.get_available_balance(BASE_CURRENCY)
        
        if xlm_balance <= 0:
            logger.warning("No XLM balance for emergency sell")
            return False
        
        try:
            result = await self.rest.create_order(
                market=MARKET,
                side='ask',
                volume=xlm_balance,
                price=None,  # 시장가
                ord_type='market'
            )
            
            position.exit_order_uuid = result.uuid
            position.exit_order_time = now_utc()
            
            self.sm.transition_position_state(
                PositionState.EXIT_PENDING,
                f"Emergency market sell: {result.uuid}"
            )
            
            logger.warning(f"Emergency market sell: {result.uuid}, qty={xlm_balance}")
            return True
            
        except Exception as e:
            logger.error(f"Emergency sell failed: {e}")
            self.sm.force_error("Emergency sell failed")
            return False
    
    async def _market_sell_remaining(self) -> bool:
        """남은 수량 시장가 매도"""
        # 잔고 재조회
        xlm_balance = await self.rest.get_available_balance(BASE_CURRENCY)
        
        if xlm_balance <= 0:
            return True  # 매도할 것 없음
        
        try:
            result = await self.rest.create_order(
                market=MARKET,
                side='ask',
                volume=xlm_balance,
                price=None,
                ord_type='market'
            )
            
            logger.info(f"Market sell remaining: {result.uuid}, qty={xlm_balance}")
            
            # 체결 대기 (짧게)
            await asyncio.sleep(1)
            
            return True
            
        except Exception as e:
            logger.error(f"Market sell remaining failed: {e}")
            return False
    
    async def _finalize_trade(
        self,
        exit_order: OrderResult,
        exit_type: ExitType
    ) -> bool:
        """
        거래 완료 처리 V1.2
        
        - PnL 계산
        - 연속 손실 카운트 업데이트
        - 일일 PnL 업데이트
        - Trade 로깅 (A2)
        - DB 저장 (A2)
        - 상태 리셋
        """
        position = self.ctx.position
        
        # PnL 계산
        entry_price = position.entry_fill_price
        exit_price = exit_order.avg_price or exit_order.price
        qty = position.entry_fill_qty
        
        pnl_krw = Decimal("0")
        pnl_pct = Decimal("0")
        fee_total = Decimal("0")
        
        if entry_price and exit_price and qty:
            # 수익 계산 (수수료 제외)
            entry_value = entry_price * qty
            exit_value = exit_price * qty
            
            # 수수료 추정
            fee_total = (entry_value + exit_value) * FEE_RATE
            
            pnl_krw = exit_value - entry_value - fee_total
            pnl_pct = (pnl_krw / entry_value) * 100 if entry_value > 0 else Decimal("0")
            
            # 연속 손실 카운트
            if pnl_krw < 0:
                self.ctx.consecutive_losses += 1
                self.ctx.daily_losses += 1
            else:
                self.ctx.consecutive_losses = 0
                self.ctx.daily_wins += 1
            
            # 일일 PnL 업데이트
            self.ctx.daily_pnl_krw += pnl_krw
            self.ctx.daily_trades += 1
            
            if self.ctx.daily_start_equity and self.ctx.daily_start_equity > 0:
                self.ctx.daily_realized_pnl_pct = (
                    self.ctx.daily_pnl_krw / self.ctx.daily_start_equity * 100
                )
            
            # 실제 exit_type 결정 (저장된 값 우선)
            actual_exit_type = position.pending_exit_type or exit_type.name
            
            logger.info(
                f"Trade closed [{actual_exit_type}]: "
                f"entry={entry_price}, exit={exit_price}, qty={qty}, "
                f"PnL={pnl_krw:.0f} KRW ({pnl_pct:.2f}%), "
                f"consecutive_losses={self.ctx.consecutive_losses}"
            )
            
            # A2: Trade 로깅
            await self._log_trade(
                entry_price=entry_price,
                exit_price=exit_price,
                qty=qty,
                pnl_krw=pnl_krw,
                pnl_pct=pnl_pct,
                fee_total=fee_total,
                exit_type=actual_exit_type,
                exit_order=exit_order
            )
        
        # 포지션 리셋
        self.ctx.position.reset()
        
        self.sm.transition_position_state(
            PositionState.FLAT,
            f"Trade closed: {exit_type.name}"
        )
        
        return True
    
    async def _log_trade(
        self,
        entry_price: Decimal,
        exit_price: Decimal,
        qty: Decimal,
        pnl_krw: Decimal,
        pnl_pct: Decimal,
        fee_total: Decimal,
        exit_type: str,
        exit_order: OrderResult
    ) -> None:
        """A2: Trade 로깅 + DB 저장"""
        position = self.ctx.position
        
        # Trade Logger (파일)
        if self.trade_logger:
            self.trade_logger.exit(
                exit_type=exit_type,
                entry_price=str(entry_price),
                exit_price=str(exit_price),
                qty=str(qty),
                pnl_krw=f"{pnl_krw:.0f}",
                pnl_pct=f"{pnl_pct:.2f}",
                cum_pnl=f"{self.ctx.daily_pnl_krw:.0f}"
            )
        
        # DB 저장
        if self.db:
            try:
                await self.db.save_trade(
                    entry_order_uuid=position.entry_order_uuid or "",
                    exit_order_uuid=exit_order.uuid,
                    market=MARKET,
                    entry_price=str(entry_price),
                    exit_price=str(exit_price),
                    quantity=str(qty),
                    entry_time=format_iso8601(position.entry_fill_time) if position.entry_fill_time else "",
                    exit_time=format_iso8601(now_utc()),
                    exit_type=exit_type,
                    pnl_krw=str(pnl_krw),
                    pnl_pct=str(pnl_pct),
                    fee_total=str(fee_total)
                )
                logger.debug(f"Trade saved to DB: exit_type={exit_type}")
            except Exception as e:
                logger.error(f"Failed to save trade to DB: {e}")
    
    # =========================================================================
    # 유틸리티
    # =========================================================================
    
    async def _cancel_order(self, uuid: str) -> bool:
        """주문 취소"""
        try:
            await self.rest.cancel_order(uuid)
            logger.info(f"Order cancelled: {uuid}")
            return True
        except UpbitAPIError as e:
            if 'already' in e.message.lower():
                # 이미 체결/취소됨
                return True
            logger.warning(f"Cancel failed: {e}")
            return False
        except Exception as e:
            logger.error(f"Cancel exception: {e}")
            return False
    
    async def emergency_close_position(self) -> bool:
        """
        긴급 포지션 청산 (ERROR 상태 진입 시)
        
        Returns:
            성공 여부
        """
        position = self.ctx.position
        
        # V1.2: pending_exit_type 설정
        position.pending_exit_type = ExitType.EMERGENCY.name
        
        # TP 주문 취소
        if position.tp_order_uuid:
            await self._cancel_order(position.tp_order_uuid)
        
        # 진입 주문 취소
        if position.entry_order_uuid:
            await self._cancel_order(position.entry_order_uuid)
        
        # 시장가 매도
        result = await self._emergency_market_sell(ExitType.EMERGENCY)
        
        # 상태 리셋
        self.ctx.position.reset()
        self.sm.transition_position_state(PositionState.FLAT, "Emergency close")
        
        return result

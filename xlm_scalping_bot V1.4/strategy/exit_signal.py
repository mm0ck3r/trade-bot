"""
청산 신호 생성 V1.3

V1.3 변경사항:
- RR 1.5:1 (TP 1.5 ATR, SL 1.0 ATR)
- Time Stop 180초 (3분)
- Trailing Stop 추가 (0.5 ATR 수익 시 활성화)
"""
from decimal import Decimal
from datetime import datetime
from dataclasses import dataclass
from typing import Optional
from enum import Enum, auto
import logging

from config.settings import EXIT, TRAILING
from core.state_machine import Position
from data.orderbook_manager import OrderbookManager
from utils.time_utils import now_utc, seconds_since

logger = logging.getLogger("xlm_bot")


class ExitType(Enum):
    """청산 유형"""
    NONE = auto()         # 청산 조건 없음
    TP = auto()           # Take Profit
    SL = auto()           # Stop Loss
    TIME_STOP = auto()    # 시간 기반 청산
    TRAILING_STOP = auto()  # V1.3: Trailing Stop
    EMERGENCY = auto()    # 긴급 청산


@dataclass
class ExitSignal:
    """청산 신호"""
    should_exit: bool = False
    exit_type: ExitType = ExitType.NONE
    reason: str = ""


class ExitSignalGenerator:
    """
    청산 신호 생성기 V1.3
    
    청산 조건:
    - TP: TP 주문 체결 (별도 관리)
    - SL: best_bid ≤ sl_trigger
    - TimeStop: 180초 경과 AND 현재가 ≤ 진입가
    - Trailing: 0.5 ATR 수익 후 0.7 ATR 하락 시
    """
    
    def __init__(self, orderbook_mgr: OrderbookManager):
        self.orderbook_mgr = orderbook_mgr
        self.time_stop_sec = EXIT.TIME_STOP_SEC
        
        # V1.3: Trailing Stop
        self._trailing_enabled = TRAILING.ENABLE
        self._trailing_activation_atr = TRAILING.ACTIVATION_ATR_MULT
        self._trailing_trail_atr = TRAILING.TRAIL_ATR_MULT
        self._trailing_min_ticks = TRAILING.TRAIL_MIN_TICKS
        
        # Trailing 상태 추적
        self._highest_price: Optional[float] = None
        self._trailing_activated: bool = False
        self._current_atr: Optional[float] = None
    
    def reset_trailing(self) -> None:
        """Trailing Stop 상태 리셋"""
        self._highest_price = None
        self._trailing_activated = False
        self._current_atr = None
    
    def update_atr(self, atr: float) -> None:
        """ATR 값 업데이트 (외부에서 호출)"""
        self._current_atr = atr
    
    def check_exit(
        self,
        position: Position,
        current_price: Optional[float] = None
    ) -> ExitSignal:
        """
        청산 조건 체크
        
        Args:
            position: 현재 포지션
            current_price: 현재가 (None이면 best_bid 사용)
        
        Returns:
            ExitSignal 객체
        """
        signal = ExitSignal()
        
        # 포지션 정보 확인
        if not position.entry_fill_price or not position.entry_fill_time:
            signal.reason = "No position data"
            return signal
        
        # 현재가
        if current_price is None:
            best_bid = self.orderbook_mgr.best_bid
            if not best_bid:
                signal.reason = "No best_bid available"
                return signal
            current_price = float(best_bid)
        
        entry_price = float(position.entry_fill_price)
        entry_time = position.entry_fill_time
        
        # 1. SL 체크 (항상 먼저)
        if position.sl_trigger:
            sl_trigger = float(position.sl_trigger)
            if current_price <= sl_trigger:
                signal.should_exit = True
                signal.exit_type = ExitType.SL
                signal.reason = f"SL triggered: price {current_price:.2f} <= {sl_trigger:.2f}"
                logger.warning(signal.reason)
                self.reset_trailing()
                return signal
        
        # 2. V1.3: Trailing Stop 체크
        if self._trailing_enabled and self._current_atr:
            trailing_signal = self._check_trailing_stop(
                entry_price, current_price
            )
            if trailing_signal.should_exit:
                self.reset_trailing()
                return trailing_signal
        
        # 3. TimeStop 체크
        if position.time_stop_deadline:
            elapsed = seconds_since(entry_time)
            
            if elapsed >= self.time_stop_sec:
                # 시간 초과 + 손실 상태
                if current_price <= entry_price:
                    signal.should_exit = True
                    signal.exit_type = ExitType.TIME_STOP
                    signal.reason = (
                        f"TimeStop triggered: {elapsed:.0f}s elapsed, "
                        f"price {current_price:.2f} <= entry {entry_price:.2f}"
                    )
                    logger.warning(signal.reason)
                    self.reset_trailing()
                    return signal
        
        return signal
    
    def _check_trailing_stop(
        self,
        entry_price: float,
        current_price: float
    ) -> ExitSignal:
        """
        V1.3: Trailing Stop 체크
        
        1. 수익이 ACTIVATION_ATR (0.5 ATR) 이상이면 활성화
        2. 활성화 후 고점 대비 TRAIL_ATR (0.7 ATR) 하락 시 청산
        """
        signal = ExitSignal()
        atr = self._current_atr
        
        if not atr or atr <= 0:
            return signal
        
        # 현재 수익 (가격 기준)
        profit = current_price - entry_price
        activation_threshold = atr * self._trailing_activation_atr
        
        # Trailing 활성화 체크
        if not self._trailing_activated:
            if profit >= activation_threshold:
                self._trailing_activated = True
                self._highest_price = current_price
                logger.info(
                    f"Trailing Stop activated: profit={profit:.2f} >= "
                    f"threshold={activation_threshold:.2f}"
                )
        
        # 활성화된 상태면 trailing 로직
        if self._trailing_activated:
            # 고점 업데이트
            if self._highest_price is None or current_price > self._highest_price:
                self._highest_price = current_price
            
            # 고점 대비 하락폭
            trail_distance = self._highest_price - current_price
            trail_threshold = atr * self._trailing_trail_atr
            
            # Trailing Stop 발동
            if trail_distance >= trail_threshold:
                signal.should_exit = True
                signal.exit_type = ExitType.TRAILING_STOP
                signal.reason = (
                    f"Trailing Stop: high={self._highest_price:.2f}, "
                    f"current={current_price:.2f}, drop={trail_distance:.2f} >= {trail_threshold:.2f}"
                )
                logger.warning(signal.reason)
        
        return signal
    
    def calculate_exit_levels(
        self,
        entry_fill_price: Decimal,
        atr: float,
        tick_size: Decimal
    ) -> tuple[Decimal, Decimal, datetime]:
        """
        청산 레벨 계산 V1.3
        
        Args:
            entry_fill_price: 실제 진입 체결가
            atr: ATR 값
            tick_size: 호가 단위
        
        Returns:
            (tp_price, sl_trigger, time_stop_deadline) 튜플
        """
        from utils.tick_utils import round_down_to_tick
        
        atr_decimal = Decimal(str(atr))
        
        # V1.3: TP distance = max(3*tick, 1.5*ATR)
        tp_distance = max(
            tick_size * EXIT.TP_MIN_TICKS,
            atr_decimal * Decimal(str(EXIT.TP_ATR_MULT))
        )
        
        # SL distance = max(2*tick, 1.0*ATR)
        sl_distance = max(
            tick_size * EXIT.SL_MIN_TICKS,
            atr_decimal * Decimal(str(EXIT.SL_ATR_MULT))
        )
        
        tp_price = round_down_to_tick(entry_fill_price + tp_distance, tick_size)
        sl_trigger = round_down_to_tick(entry_fill_price - sl_distance, tick_size)
        
        # time_stop_deadline (V1.3: 180초)
        from datetime import timedelta
        time_stop_deadline = now_utc() + timedelta(seconds=self.time_stop_sec)
        
        # V1.3: ATR 저장 (Trailing용)
        self._current_atr = atr
        self.reset_trailing()
        
        logger.info(
            f"Exit levels V1.3: TP={tp_price} (1.5 ATR), SL={sl_trigger} (1.0 ATR), "
            f"TimeStop={self.time_stop_sec}s, Trailing={'ON' if self._trailing_enabled else 'OFF'}"
        )
        
        return tp_price, sl_trigger, time_stop_deadline

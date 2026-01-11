"""
메인 루프 V1.4

V1.4 변경사항 (거래 횟수 증가):
- Trade Flow 완화: 50만원, 55%
- EMA 갭 축소: 0.03%
- Armed TTL 연장: 90초

V1.3 유지:
- TREND-ONLY 전략
- 시간대 필터 (새벽 금지)
- BTC 동조화 필터
- Trailing Stop
"""
import asyncio
from decimal import Decimal
from datetime import datetime, timedelta
from typing import Optional, Dict, List
import logging
import time

from config.settings import (
    MARKET, MARKET_BTC, MAIN_LOOP_INTERVAL_SEC, RISK, FILTERS,
    REST_ORDERBOOK_POLL_INTERVAL_SEC, REST_ORDERBOOK_FAIL_LIMIT,
    TRADE_FLOW, ENTRY_SETUP, TIME_FILTER, BTC_FILTER
)
from config import UPBIT_ACCESS_KEY, UPBIT_SECRET_KEY
from api import (
    RateLimiter, UpbitRestClient, UpbitWebSocket,
    OrderbookData, CandleData, TradeData
)
from core.state_machine import (
    BotContext, StateMachine, BotState, PositionState
)
from core.execution_manager import ExecutionManager
from data import (
    CandleManager, OrderbookManager, IndicatorCalculator,
    TradeFlowManager
)
from strategy import (
    Filters, RegimeClassifier, RegimeType, RegimeResult,
    EntrySignalGenerator, ExitSignalGenerator, ExitType
)
from db import Database
from utils import (
    get_logger, get_trade_logger,
    now_utc, now_kst, is_new_day_kst, seconds_since
)

logger = logging.getLogger("xlm_bot")


class MainLoop:
    """
    봇 메인 루프 V1.4
    
    V1.4: 거래 횟수 증가
    - Trade Flow 완화 (50만원, 55%)
    - EMA 갭 축소 (0.03%)
    - Armed TTL 연장 (90초)
    """
    
    def __init__(self):
        # 컨텍스트 및 상태 머신
        self.ctx = BotContext()
        self.sm = StateMachine(self.ctx)
        
        # API 클라이언트
        self.rate_limiter = RateLimiter()
        self.rest = UpbitRestClient(
            UPBIT_ACCESS_KEY,
            UPBIT_SECRET_KEY,
            self.rate_limiter
        )
        self.ws = UpbitWebSocket()
        
        # 데이터 매니저
        self.candle_mgr = CandleManager()
        self.orderbook_mgr = OrderbookManager()
        self.indicator_calc = IndicatorCalculator()
        self.trade_flow_mgr = TradeFlowManager(window_sec=TRADE_FLOW.WINDOW_SEC)
        
        # V1.3: BTC 캔들 매니저 (별도)
        self.btc_candle_mgr = CandleManager()
        
        # 전략 컴포넌트
        self.filters = Filters(self.orderbook_mgr, self.candle_mgr)
        self.regime_classifier = RegimeClassifier()
        self.entry_gen = EntrySignalGenerator(self.orderbook_mgr)
        self.exit_gen = ExitSignalGenerator(self.orderbook_mgr)
        
        # 데이터베이스
        self.db = Database()
        
        # 로거
        self.trade_logger = get_trade_logger()
        
        # 실행 관리자
        self.exec_mgr = ExecutionManager(
            self.rest, self.sm, self.orderbook_mgr,
            db=self.db,
            trade_logger=self.trade_logger
        )
        
        # 실행 플래그
        self._running = False
        
        # REST fallback 상태
        self._last_rest_orderbook_poll_ts: float = 0.0
        self._rest_orderbook_fail_count: int = 0
        
        # Setup armed 상태
        self._setup_armed: bool = False
        self._setup_armed_until: Optional[datetime] = None
        self._setup_regime: Optional[RegimeType] = None
        self._cached_indicators = None
        self._cached_atr: Optional[float] = None
    
    async def initialize(self) -> bool:
        """초기화"""
        logger.info("Initializing bot V1.4...")
        
        try:
            await self.db.connect()
            
            self.ctx.tick_size = await self.rest.get_tick_size(MARKET)
            logger.info(f"tick_size: {self.ctx.tick_size}")
            
            if not await self.ws.connect():
                logger.error("WebSocket connection failed")
                return False
            
            # 콜백 등록
            self.ws.on_orderbook(self._on_orderbook)
            self.ws.on_candle(self._on_candle)
            self.ws.on_trade(self._on_trade)
            
            # V1.3: BTC 캔들도 구독
            await self.ws.subscribe(
                orderbook_codes=[f"{MARKET}.5"],
                candle_types=["1m", "5m"],
                candle_codes=[MARKET, MARKET_BTC],  # BTC 추가
                trade_codes=[MARKET]
            )
            
            await self.ws.start_receiving()
            
            await self._load_initial_candles()
            
            equity = await self.rest.get_equity_krw()
            self.ctx.reset_daily(equity)
            logger.info(f"Daily start equity: {equity:,.0f} KRW")
            
            self.sm.transition_bot_state(BotState.RUNNING, "Initialization complete")
            
            await self.db.log_event(
                'BOT_STARTED',
                bot_state='RUNNING',
                details={'equity': str(equity), 'tick_size': str(self.ctx.tick_size), 'version': 'V1.4'}
            )
            
            logger.info("Bot V1.4 initialized successfully")
            return True
            
        except Exception as e:
            logger.error(f"Initialization failed: {e}")
            self.sm.force_error(str(e))
            return False
    
    async def _load_initial_candles(self) -> None:
        """초기 캔들 데이터 로드"""
        # XLM 캔들
        candles_1m = await self.rest.get_candles_minutes(MARKET, unit=1, count=200)
        self.candle_mgr.load_from_rest(candles_1m, '1m')
        
        candles_5m = await self.rest.get_candles_minutes(MARKET, unit=5, count=50)
        self.candle_mgr.load_from_rest(candles_5m, '5m')
        
        # V1.3: BTC 캔들
        if BTC_FILTER.ENABLE:
            btc_1m = await self.rest.get_candles_minutes(MARKET_BTC, unit=1, count=50)
            self.btc_candle_mgr.load_from_rest(btc_1m, '1m')
            
            btc_5m = await self.rest.get_candles_minutes(MARKET_BTC, unit=5, count=20)
            self.btc_candle_mgr.load_from_rest(btc_5m, '5m')
    
    def _on_orderbook(self, data: OrderbookData) -> None:
        """호가 데이터 수신 콜백"""
        self.orderbook_mgr.update_from_ws(data)
    
    def _on_candle(self, data: CandleData) -> None:
        """캔들 데이터 수신 콜백"""
        if data.market == MARKET:
            self.candle_mgr.update_from_ws(data)
        elif data.market == MARKET_BTC:
            self.btc_candle_mgr.update_from_ws(data)
    
    def _on_trade(self, data: TradeData) -> None:
        """체결 데이터 수신 콜백"""
        self.trade_flow_mgr.update(data)
    
    async def run(self) -> None:
        """메인 루프 실행"""
        if not await self.initialize():
            logger.error("Initialization failed, exiting")
            return
        
        self._running = True
        logger.info("Main loop started")
        
        try:
            while self._running:
                loop_start = asyncio.get_event_loop().time()
                
                await self._loop_iteration()
                
                elapsed = asyncio.get_event_loop().time() - loop_start
                sleep_time = max(0, MAIN_LOOP_INTERVAL_SEC - elapsed)
                await asyncio.sleep(sleep_time)
                
        except asyncio.CancelledError:
            logger.info("Main loop cancelled")
        except Exception as e:
            logger.error(f"Main loop error: {e}")
            self.sm.force_error(str(e))
        finally:
            await self.shutdown()
    
    async def _loop_iteration(self) -> None:
        """단일 루프 반복"""
        
        await self._refresh_orderbook_if_stale()
        await self._check_daily_reset()
        self._check_cooldown_expiry()
        await self._check_risk_limits()
        
        bot_state = self.ctx.bot_state
        pos_state = self.ctx.position.state
        
        if bot_state in (BotState.HALTED, BotState.ERROR, BotState.COOLDOWN):
            return
        
        # RUNNING 상태
        if pos_state == PositionState.FLAT:
            await self._handle_flat_state()
        elif pos_state == PositionState.ENTRY_PENDING:
            await self._handle_entry_pending_state()
        elif pos_state == PositionState.LONG:
            await self._handle_long_state()
        elif pos_state == PositionState.EXIT_PENDING:
            await self._handle_exit_pending_state()
    
    async def _refresh_orderbook_if_stale(self) -> None:
        """Orderbook stale 시 REST fallback"""
        age = self.orderbook_mgr.get_age_seconds()
        
        if age is not None and age <= FILTERS.ORDERBOOK_STALE_SEC:
            return
        
        now_mono = time.monotonic()
        if now_mono - self._last_rest_orderbook_poll_ts < REST_ORDERBOOK_POLL_INTERVAL_SEC:
            return
        
        self._last_rest_orderbook_poll_ts = now_mono
        
        try:
            payload = await self.rest.get_orderbook([MARKET])
            self.orderbook_mgr.update_from_rest(payload)
            self._rest_orderbook_fail_count = 0
        except Exception as e:
            self._rest_orderbook_fail_count += 1
            logger.warning(f"REST orderbook fetch failed ({self._rest_orderbook_fail_count}): {e}")
            
            if self._rest_orderbook_fail_count >= REST_ORDERBOOK_FAIL_LIMIT:
                pos_state = self.ctx.position.state
                if pos_state in (PositionState.LONG, PositionState.EXIT_PENDING):
                    await self.exec_mgr.emergency_close_position()
                self.sm.transition_bot_state(BotState.HALTED, "REST orderbook fail limit")
    
    async def _check_daily_reset(self) -> None:
        """일일 리셋 체크"""
        if is_new_day_kst(self.ctx.last_daily_reset):
            logger.info("=== Daily Reset (KST 00:00) ===")
            
            self.trade_logger.daily_summary(
                self.ctx.daily_trades,
                self.ctx.daily_wins,
                self.ctx.daily_losses,
                f"{self.ctx.daily_pnl_krw:,.0f}",
                f"{self.ctx.daily_realized_pnl_pct:.2f}"
            )
            
            equity = await self.rest.get_equity_krw()
            self.ctx.reset_daily(equity)
            
            self._reset_setup_armed()
            
            if self.ctx.bot_state == BotState.HALTED:
                self.sm.transition_bot_state(BotState.RUNNING, "Daily reset")
            
            logger.info(f"New day started, equity: {equity:,.0f} KRW")
    
    def _check_cooldown_expiry(self) -> None:
        """COOLDOWN 만료 체크"""
        if self.ctx.bot_state != BotState.COOLDOWN:
            return
        
        if self.ctx.cooldown_until and now_utc() >= self.ctx.cooldown_until:
            self.ctx.cooldown_until = None
            self.ctx.consecutive_losses = 0
            self.sm.transition_bot_state(BotState.RUNNING, "Cooldown expired")
    
    async def _check_risk_limits(self) -> None:
        """리스크 한도 체크"""
        if self.ctx.bot_state != BotState.RUNNING:
            return
        
        if self.ctx.consecutive_losses >= RISK.CONSECUTIVE_LOSS_LIMIT:
            self.ctx.cooldown_until = now_utc() + timedelta(seconds=RISK.COOLDOWN_SEC)
            self.sm.transition_bot_state(BotState.COOLDOWN, f"{self.ctx.consecutive_losses} consecutive losses")
            return
        
        if self.ctx.daily_realized_pnl_pct <= Decimal(str(RISK.DAILY_LOSS_HALT_PCT)):
            self.sm.transition_bot_state(BotState.HALTED, f"Daily loss limit: {self.ctx.daily_realized_pnl_pct:.2f}%")
    
    # =========================================================================
    # V1.3: 시간대 필터
    # =========================================================================
    
    def _check_time_filter(self) -> bool:
        """
        V1.3: 시간대 필터
        
        Returns:
            True if 거래 허용 시간
        """
        if not TIME_FILTER.ENABLE:
            return True
        
        current_hour = now_kst().hour
        
        if current_hour in TIME_FILTER.BLOCKED_HOURS:
            logger.debug(f"Time filter: blocked hour {current_hour}")
            return False
        
        return True
    
    # =========================================================================
    # V1.3: BTC 동조화 필터
    # =========================================================================
    
    def _check_btc_filter(self) -> bool:
        """
        V1.3: BTC 동조화 필터
        
        Returns:
            True if BTC 조건 만족
        """
        if not BTC_FILTER.ENABLE:
            return True
        
        btc_candles_1m = self.btc_candle_mgr.get_candles_1m(count=10)
        btc_candles_5m = self.btc_candle_mgr.get_candles_5m(count=5)
        
        if len(btc_candles_1m) < 5:
            logger.debug("BTC filter: not enough candles")
            return True  # 데이터 부족 시 통과
        
        # BTC 1분 변동률 체크
        if len(btc_candles_1m) >= 2:
            prev_close = btc_candles_1m[-2].get('close_price', 0)
            curr_close = btc_candles_1m[-1].get('close_price', 0)
            
            if prev_close > 0:
                change_1m_pct = ((curr_close - prev_close) / prev_close) * 100
                
                if change_1m_pct < BTC_FILTER.BTC_DROP_1M_PCT_MAX:
                    logger.debug(f"BTC filter: 1m drop {change_1m_pct:.2f}% < {BTC_FILTER.BTC_DROP_1M_PCT_MAX}%")
                    return False
        
        # BTC 5분 변동률 체크
        if len(btc_candles_5m) >= 2:
            prev_close = btc_candles_5m[-2].get('close_price', 0)
            curr_close = btc_candles_5m[-1].get('close_price', 0)
            
            if prev_close > 0:
                change_5m_pct = ((curr_close - prev_close) / prev_close) * 100
                
                if change_5m_pct < BTC_FILTER.BTC_DROP_5M_PCT_MAX:
                    logger.debug(f"BTC filter: 5m drop {change_5m_pct:.2f}% < {BTC_FILTER.BTC_DROP_5M_PCT_MAX}%")
                    return False
        
        # BTC EMA 추세 체크
        if BTC_FILTER.BTC_EMA9_ABOVE_EMA21 and len(btc_candles_1m) >= 21:
            btc_indicators = self.indicator_calc.calculate(btc_candles_1m)
            
            if btc_indicators.ema9 and btc_indicators.ema21:
                if btc_indicators.ema9 <= btc_indicators.ema21:
                    logger.debug(f"BTC filter: EMA9({btc_indicators.ema9:.0f}) <= EMA21({btc_indicators.ema21:.0f})")
                    return False
        
        return True
    
    # =========================================================================
    # FLAT 상태 처리
    # =========================================================================
    
    async def _handle_flat_state(self) -> None:
        """FLAT 상태 처리"""
        
        # Setup armed 만료 체크
        if self._setup_armed and self._setup_armed_until:
            if now_utc() > self._setup_armed_until:
                logger.debug("Setup armed expired")
                self._reset_setup_armed()
        
        # 새 캔들 도착 시 setup 평가
        if self.candle_mgr.has_new_candle_1m():
            await self._evaluate_setup()
        
        # Armed 상태면 trigger 평가
        if self._setup_armed and ENTRY_SETUP.ENABLE_TRIGGER_MODE:
            await self._evaluate_trigger()
    
    async def _evaluate_setup(self) -> None:
        """Setup 조건 평가"""
        
        # V1.3: 시간대 필터 먼저 체크
        if not self._check_time_filter():
            return
        
        # V1.3: BTC 필터 체크
        if not self._check_btc_filter():
            return
        
        candles = self.candle_mgr.get_candles_1m(count=70)
        if len(candles) < 30:
            return
        
        indicators = self.indicator_calc.calculate(candles)
        self._cached_indicators = indicators
        self._cached_atr = indicators.atr
        
        filter_result = self.filters.check(indicators, self.ctx.tick_size)
        regime_result = self.regime_classifier.classify(indicators, filter_result)
        
        # V1.3: TREND만 허용
        if regime_result.regime != RegimeType.TREND:
            self._reset_setup_armed()
            return
        
        self._setup_armed = True
        self._setup_armed_until = now_utc() + timedelta(seconds=ENTRY_SETUP.ARMED_TTL_SEC)
        self._setup_regime = regime_result.regime
        
        logger.info(f"Setup armed: regime=TREND, TTL={ENTRY_SETUP.ARMED_TTL_SEC}s")
        
        if not ENTRY_SETUP.ENABLE_TRIGGER_MODE:
            await self._try_entry(indicators, regime_result)
        
        if candles:
            await self._save_indicators(candles[-1], indicators)
    
    async def _evaluate_trigger(self) -> None:
        """Trigger 조건 평가"""
        if not self._cached_indicators:
            return
        
        # V1.3: 시간대/BTC 필터 재확인
        if not self._check_time_filter():
            self._reset_setup_armed()
            return
        
        if not self._check_btc_filter():
            self._reset_setup_armed()
            return
        
        tf_snapshot = self.trade_flow_mgr.get_snapshot()
        
        if not self._check_trigger_conditions(tf_snapshot):
            return
        
        filter_result = self.filters.check(self._cached_indicators, self.ctx.tick_size)
        regime_result = RegimeResult(regime=self._setup_regime, reason="setup_armed")
        
        await self._try_entry(self._cached_indicators, regime_result)
        self._reset_setup_armed()
    
    def _check_trigger_conditions(self, tf) -> bool:
        """
        V1.3: 강화된 Trigger 조건 체크
        """
        # Stale 체크
        if tf.last_trade_age_sec is None:
            return False
        
        if tf.last_trade_age_sec > TRADE_FLOW.MAX_LAST_TRADE_AGE_SEC:
            logger.debug(f"Trigger: stale ({tf.last_trade_age_sec:.1f}s)")
            return False
        
        # V1.3: 체결 건수 체크
        if tf.trade_count < TRADE_FLOW.MIN_TRADE_COUNT:
            logger.debug(f"Trigger: trade_count {tf.trade_count} < {TRADE_FLOW.MIN_TRADE_COUNT}")
            return False
        
        # 체결 금액 체크 (V1.3: 100만원)
        if tf.total_krw < TRADE_FLOW.MIN_TOTAL_KRW:
            logger.debug(f"Trigger: total_krw {tf.total_krw:,.0f} < {TRADE_FLOW.MIN_TOTAL_KRW:,.0f}")
            return False
        
        # 매수 비율 체크 (V1.3: 60%)
        if tf.buy_ratio < TRADE_FLOW.MIN_BUY_RATIO:
            logger.debug(f"Trigger: buy_ratio {tf.buy_ratio:.2f} < {TRADE_FLOW.MIN_BUY_RATIO}")
            return False
        
        # Imbalance 체크 (TREND 전용)
        from config.settings import ENTRY
        imbalance = self.orderbook_mgr.imbalance
        if imbalance is None or imbalance < ENTRY.TREND_IMBALANCE_MIN:
            logger.debug(f"Trigger: imbalance {imbalance} < {ENTRY.TREND_IMBALANCE_MIN}")
            return False
        
        logger.info(
            f"Trigger V1.4: count={tf.trade_count}, total={tf.total_krw:,.0f}, "
            f"buy_ratio={tf.buy_ratio:.2f}, imbalance={imbalance:.3f}"
        )
        return True
    
    async def _try_entry(self, indicators, regime_result) -> None:
        """진입 시도"""
        equity = await self.rest.get_equity_krw()
        entry_signal = self.entry_gen.generate(
            indicators,
            regime_result,
            equity,
            self.ctx.tick_size
        )
        
        if entry_signal.should_enter:
            await self.exec_mgr.submit_entry_order(
                entry_signal,
                self.ctx.tick_size,
                strategy_mode=regime_result.regime.name
            )
            
            if self.ctx.position.entry_order_uuid:
                self.trade_logger.entry(
                    str(entry_signal.price),
                    str(entry_signal.quantity),
                    f"{equity:,.0f}"
                )
    
    def _reset_setup_armed(self) -> None:
        """Setup armed 상태 리셋"""
        self._setup_armed = False
        self._setup_armed_until = None
        self._setup_regime = None
        self._cached_indicators = None
    
    # =========================================================================
    # 포지션 상태 처리
    # =========================================================================
    
    async def _handle_entry_pending_state(self) -> None:
        """ENTRY_PENDING 상태 처리"""
        candles = self.candle_mgr.get_candles_1m(count=30)
        indicators = self.indicator_calc.calculate(candles)
        atr = indicators.atr or 1.0
        
        await self.exec_mgr.check_entry_fill(self.ctx.tick_size, atr)
    
    async def _handle_long_state(self) -> None:
        """LONG 상태 처리 - V1.3: Trailing Stop 포함"""
        
        # V1.3: ATR 업데이트 (Trailing용)
        if self._cached_atr:
            self.exit_gen.update_atr(self._cached_atr)
        
        # TP 체결 확인
        if await self.exec_mgr.check_tp_fill():
            self.exit_gen.reset_trailing()
            return
        
        # 청산 조건 체크 (SL, TimeStop, Trailing)
        exit_signal = self.exit_gen.check_exit(self.ctx.position)
        
        if exit_signal.should_exit:
            success = await self.exec_mgr.execute_exit(
                exit_signal.exit_type,
                self.ctx.tick_size
            )
            
            if success:
                self.exit_gen.reset_trailing()
            else:
                logger.error("Exit execution failed")
    
    async def _handle_exit_pending_state(self) -> None:
        """EXIT_PENDING 상태 처리"""
        await self.exec_mgr.check_exit_fill()
        self.exit_gen.reset_trailing()
    
    async def _save_indicators(self, candle: dict, indicators) -> None:
        """지표 DB 저장"""
        try:
            await self.db.save_indicators_1m(
                candle.get('candle_datetime_utc', ''),
                indicators.ema9 or 0,
                indicators.ema21 or 0,
                indicators.ema21_slope_pct or 0,
                indicators.rsi or 0,
                indicators.atr or 0,
                indicators.atr_pct or 0,
                indicators.bb_upper or 0,
                indicators.bb_middle or 0,
                indicators.bb_lower or 0,
                indicators.bb_bandwidth_pct or 0,
                indicators.vwap or 0
            )
        except Exception as e:
            logger.debug(f"Failed to save indicators: {e}")
    
    async def shutdown(self) -> None:
        """종료 처리"""
        logger.info("Shutting down V1.4...")
        self._running = False
        
        if self.sm.has_position():
            logger.warning("Closing open position before shutdown")
            await self.exec_mgr.emergency_close_position()
        
        await self.ws.disconnect()
        await self.rest.close()
        await self.db.close()
        
        logger.info("Shutdown complete")
    
    def stop(self) -> None:
        """루프 중지 요청"""
        self._running = False

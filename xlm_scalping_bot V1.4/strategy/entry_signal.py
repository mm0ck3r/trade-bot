"""
진입 신호 생성 V1.3

V1.3 변경사항:
- RANGE 진입 비활성화 (TREND-ONLY)
- TREND 조건 강화: RSI 50-70, imbalance 0.55
- EMA 갭 조건 추가: EMA9 > EMA21 * 1.0005 (0.05%)
"""
from decimal import Decimal
from dataclasses import dataclass
from typing import Optional
import logging

from config.settings import ENTRY, MIN_ORDER_KRW, EXIT
from data.indicator_calc import Indicators
from data.orderbook_manager import OrderbookManager
from strategy.regime import RegimeType, RegimeResult
from utils.tick_utils import round_down_to_tick

logger = logging.getLogger("xlm_bot")


@dataclass
class EntrySignal:
    """진입 신호"""
    should_enter: bool = False
    regime: Optional[RegimeType] = None
    price: Optional[Decimal] = None  # 진입 가격 (best_bid)
    quantity: Optional[Decimal] = None  # 진입 수량
    tp_price: Optional[Decimal] = None  # 목표가
    sl_trigger: Optional[Decimal] = None  # 손절 트리거 가격
    risk_budget: Optional[Decimal] = None
    reason: str = ""


class EntrySignalGenerator:
    """
    진입 신호 생성기 V1.3
    
    TREND 진입 조건 (V1.3 강화):
    - EMA9 크로스업 (이전 종가 ≤ EMA9, 현재 종가 ≥ EMA9)
    - EMA 갭: EMA9 > EMA21 * 1.0005 (0.05% 이상)
    - RSI ∈ [50, 70]
    - 종가 ≥ VWAP
    - imbalance ≥ 0.55
    
    RANGE 진입: V1.3에서 비활성화
    """
    
    def __init__(self, orderbook_mgr: OrderbookManager):
        self.orderbook_mgr = orderbook_mgr
        
        # 진입 모드 활성화 여부
        self.enable_trend = ENTRY.ENABLE_TREND_ENTRY
        self.enable_range = ENTRY.ENABLE_RANGE_ENTRY
        
        # TREND 파라미터
        self.trend_rsi_min = ENTRY.TREND_RSI_MIN
        self.trend_rsi_max = ENTRY.TREND_RSI_MAX
        self.trend_imbalance_min = ENTRY.TREND_IMBALANCE_MIN
        self.ema_gap_pct_min = ENTRY.EMA_GAP_PCT_MIN
        
        # RANGE 파라미터
        self.range_rsi_min = ENTRY.RANGE_RSI_MIN
        self.range_rsi_max = ENTRY.RANGE_RSI_MAX
        
        # 포지션 사이징
        self.risk_budget_pct = ENTRY.RISK_BUDGET_PCT
        self.max_position_pct = ENTRY.MAX_POSITION_PCT
    
    def generate(
        self,
        indicators: Indicators,
        regime_result: RegimeResult,
        equity: Decimal,
        tick_size: Decimal
    ) -> EntrySignal:
        """
        진입 신호 생성
        
        Args:
            indicators: 계산된 지표
            regime_result: Regime 분류 결과
            equity: 현재 자산 (KRW)
            tick_size: 호가 단위
        
        Returns:
            EntrySignal 객체
        """
        signal = EntrySignal(regime=regime_result.regime)
        
        # NO_TRADE면 진입 안 함
        if regime_result.regime == RegimeType.NO_TRADE:
            signal.reason = "Regime is NO_TRADE"
            return signal
        
        # 지표 유효성 체크
        if any(v is None for v in [
            indicators.current_close, indicators.prev_close,
            indicators.rsi, indicators.atr
        ]):
            signal.reason = "Required indicators not available"
            return signal
        
        curr_close = indicators.current_close
        prev_close = indicators.prev_close
        rsi = indicators.rsi
        atr = indicators.atr
        
        # Regime에 따른 진입 조건 평가
        if regime_result.regime == RegimeType.TREND:
            if not self.enable_trend:
                signal.reason = "TREND entry disabled"
                return signal
            signal = self._check_trend_entry(indicators, signal)
        else:  # RANGE
            if not self.enable_range:
                signal.reason = "RANGE entry disabled (V1.3)"
                return signal
            signal = self._check_range_entry(indicators, signal)
        
        # 진입 조건 미충족
        if not signal.should_enter:
            return signal
        
        # 포지션 사이징
        best_bid = self.orderbook_mgr.best_bid
        if not best_bid:
            signal.should_enter = False
            signal.reason = "best_bid not available"
            return signal
        
        signal.price = round_down_to_tick(best_bid, tick_size)
        
        # 수량 계산
        signal = self._calculate_position_size(
            signal, equity, atr, tick_size
        )
        
        return signal
    
    def _check_trend_entry(
        self, 
        indicators: Indicators, 
        signal: EntrySignal
    ) -> EntrySignal:
        """TREND 진입 조건 체크 (V1.3 강화)"""
        curr_close = indicators.current_close
        prev_close = indicators.prev_close
        ema9 = indicators.ema9
        ema21 = indicators.ema21
        rsi = indicators.rsi
        vwap = indicators.vwap
        imbalance = self.orderbook_mgr.imbalance
        
        # EMA9 크로스업
        if not (prev_close <= ema9 and curr_close >= ema9):
            signal.reason = f"No EMA9 crossup (prev={prev_close:.2f}, curr={curr_close:.2f}, ema9={ema9:.2f})"
            return signal
        
        # V1.3: EMA 갭 조건 (EMA9가 EMA21보다 0.05% 이상 위)
        if ema21 is not None and ema21 > 0:
            ema_gap_pct = ((ema9 - ema21) / ema21) * 100
            if ema_gap_pct < self.ema_gap_pct_min:
                signal.reason = f"EMA gap {ema_gap_pct:.3f}% < {self.ema_gap_pct_min}%"
                return signal
        
        # RSI 범위 (V1.3: 50-70)
        if not (self.trend_rsi_min <= rsi <= self.trend_rsi_max):
            signal.reason = f"RSI {rsi:.1f} not in [{self.trend_rsi_min}, {self.trend_rsi_max}]"
            return signal
        
        # VWAP 위
        if curr_close < vwap:
            signal.reason = f"close {curr_close:.2f} < VWAP {vwap:.2f}"
            return signal
        
        # imbalance (V1.3: 0.55)
        if imbalance is None or imbalance < self.trend_imbalance_min:
            signal.reason = f"imbalance {imbalance} < {self.trend_imbalance_min}"
            return signal
        
        signal.should_enter = True
        signal.reason = (
            f"TREND entry: EMA9 crossup, EMA_gap={((ema9-ema21)/ema21*100):.3f}%, "
            f"RSI={rsi:.1f}, close({curr_close:.2f}) >= VWAP({vwap:.2f}), imbalance={imbalance:.3f}"
        )
        logger.info(signal.reason)
        
        return signal
    
    def _check_range_entry(
        self, 
        indicators: Indicators, 
        signal: EntrySignal
    ) -> EntrySignal:
        """RANGE 진입 조건 체크 (V1.3: 비활성화됨)"""
        curr_close = indicators.current_close
        prev_close = indicators.prev_close
        bb_lower = indicators.bb_lower
        rsi = indicators.rsi
        vwap = indicators.vwap
        
        if bb_lower is None:
            signal.reason = "BB lower not available"
            return signal
        
        # BB 하단 크로스업
        if not (prev_close <= bb_lower and curr_close > bb_lower):
            signal.reason = f"No BB_lower crossup (prev={prev_close:.2f}, curr={curr_close:.2f}, bb_lower={bb_lower:.2f})"
            return signal
        
        # RSI 범위
        if not (self.range_rsi_min <= rsi <= self.range_rsi_max):
            signal.reason = f"RSI {rsi:.1f} not in [{self.range_rsi_min}, {self.range_rsi_max}]"
            return signal
        
        # VWAP 아래
        if curr_close > vwap:
            signal.reason = f"close {curr_close:.2f} > VWAP {vwap:.2f}"
            return signal
        
        signal.should_enter = True
        signal.reason = (
            f"RANGE entry: BB_lower crossup, RSI={rsi:.1f}, "
            f"close({curr_close:.2f}) <= VWAP({vwap:.2f})"
        )
        logger.info(signal.reason)
        
        return signal
    
    def _calculate_position_size(
        self,
        signal: EntrySignal,
        equity: Decimal,
        atr: float,
        tick_size: Decimal
    ) -> EntrySignal:
        """
        포지션 사이징
        
        V1.3: RR 1.5:1
        risk_budget = equity * 0.3%
        stop_distance = max(2*tick, 1.0*ATR)
        raw_qty = risk_budget / stop_distance
        cap_qty = equity * 20% / entry_price
        qty = min(raw_qty, cap_qty)
        """
        entry_price = signal.price
        if not entry_price or entry_price == 0:
            signal.should_enter = False
            signal.reason = "Invalid entry price"
            return signal
        
        # ATR 기반 청산 레벨 계산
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
        
        # risk_budget
        risk_budget = equity * Decimal(str(self.risk_budget_pct))
        signal.risk_budget = risk_budget
        
        # raw_qty (리스크 기반)
        if sl_distance > 0:
            raw_qty = risk_budget / sl_distance
        else:
            signal.should_enter = False
            signal.reason = "Invalid SL distance"
            return signal
        
        # cap_qty (최대 포지션 비율)
        cap_qty = (equity * Decimal(str(self.max_position_pct))) / entry_price
        
        # 최종 수량
        quantity = min(raw_qty, cap_qty)
        
        # 최소 주문금액 체크
        order_value = quantity * entry_price
        if order_value < MIN_ORDER_KRW:
            signal.should_enter = False
            signal.reason = f"Order value {order_value:.0f} < min {MIN_ORDER_KRW}"
            return signal
        
        # 수량은 소수점 8자리까지 (XLM 기준)
        signal.quantity = quantity.quantize(Decimal('0.00000001'))
        
        # 청산 레벨 설정 (실제 체결가 기준으로 재계산하지만 예상값 저장)
        signal.tp_price = round_down_to_tick(entry_price + tp_distance, tick_size)
        signal.sl_trigger = round_down_to_tick(entry_price - sl_distance, tick_size)
        
        logger.info(
            f"Position sizing: qty={signal.quantity}, entry={entry_price}, "
            f"TP={signal.tp_price}, SL={signal.sl_trigger}, RR=1.5:1"
        )
        
        return signal

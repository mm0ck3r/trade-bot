"""
Regime 분류

시장 상태를 NO_TRADE / TREND / RANGE로 분류
"""
from enum import Enum, auto
from dataclasses import dataclass
from typing import Optional
import logging

from config.settings import REGIME
from data.indicator_calc import Indicators
from strategy.filters import FilterResult

logger = logging.getLogger("xlm_bot")


class RegimeType(Enum):
    """시장 상태"""
    NO_TRADE = auto()  # 필터 실패 또는 봇 상태 비정상
    TREND = auto()     # 추세장
    RANGE = auto()     # 횡보장


@dataclass
class RegimeResult:
    """Regime 분류 결과"""
    regime: RegimeType
    ema9: Optional[float] = None
    ema21: Optional[float] = None
    ema21_slope_pct: Optional[float] = None
    vwap: Optional[float] = None
    close: Optional[float] = None
    reason: str = ""


class RegimeClassifier:
    """
    Regime 분류기
    
    TREND 조건:
    - EMA9 > EMA21
    - close > VWAP
    - EMA21 기울기 ≥ 0.03%
    
    RANGE:
    - TREND가 아닌 경우
    
    NO_TRADE:
    - 필터 실패
    """
    
    def __init__(self):
        self.slope_threshold = REGIME.EMA21_SLOPE_PCT_THRESHOLD  # 0.03
    
    def classify(
        self, 
        indicators: Indicators, 
        filter_result: FilterResult
    ) -> RegimeResult:
        """
        Regime 분류
        
        Args:
            indicators: 계산된 지표
            filter_result: 필터 결과
        
        Returns:
            RegimeResult 객체
        """
        result = RegimeResult(
            regime=RegimeType.NO_TRADE,
            ema9=indicators.ema9,
            ema21=indicators.ema21,
            ema21_slope_pct=indicators.ema21_slope_pct,
            vwap=indicators.vwap,
            close=indicators.current_close
        )
        
        # 필터 실패 시 NO_TRADE
        if not filter_result.passed:
            result.reason = f"Filter failed: {filter_result.fail_reason}"
            return result
        
        # 지표 유효성 체크
        if any(v is None for v in [
            indicators.ema9, indicators.ema21, 
            indicators.ema21_slope_pct, indicators.vwap,
            indicators.current_close
        ]):
            result.reason = "Indicators not available"
            return result
        
        ema9 = indicators.ema9
        ema21 = indicators.ema21
        slope = indicators.ema21_slope_pct
        vwap = indicators.vwap
        close = indicators.current_close
        
        # TREND 조건 체크
        is_ema_bullish = ema9 > ema21
        is_above_vwap = close > vwap
        is_slope_positive = slope >= self.slope_threshold
        
        if is_ema_bullish and is_above_vwap and is_slope_positive:
            result.regime = RegimeType.TREND
            result.reason = (
                f"TREND: EMA9({ema9:.2f}) > EMA21({ema21:.2f}), "
                f"close({close:.2f}) > VWAP({vwap:.2f}), "
                f"slope({slope:.4f}%) >= {self.slope_threshold}%"
            )
            logger.debug(result.reason)
        else:
            result.regime = RegimeType.RANGE
            reasons = []
            if not is_ema_bullish:
                reasons.append(f"EMA9({ema9:.2f}) <= EMA21({ema21:.2f})")
            if not is_above_vwap:
                reasons.append(f"close({close:.2f}) <= VWAP({vwap:.2f})")
            if not is_slope_positive:
                reasons.append(f"slope({slope:.4f}%) < {self.slope_threshold}%")
            result.reason = f"RANGE: {', '.join(reasons)}"
            logger.debug(result.reason)
        
        return result

"""
진입 필터

모든 필터가 통과해야 진입 가능
한 개라도 실패하면 NO_TRADE
"""
from decimal import Decimal
from dataclasses import dataclass
from typing import Optional
import logging

from config.settings import FILTERS
from data.orderbook_manager import OrderbookManager
from data.candle_manager import CandleManager
from data.indicator_calc import Indicators

logger = logging.getLogger("xlm_bot")


@dataclass
class FilterResult:
    """필터 결과"""
    passed: bool
    spread_ticks: Optional[int] = None
    atr_pct: Optional[float] = None
    bb_bandwidth_pct: Optional[float] = None
    volume_1m_krw: Optional[float] = None
    orderbook_age_sec: Optional[float] = None
    candle_fresh: Optional[bool] = None
    fail_reason: Optional[str] = None


class Filters:
    """
    진입 필터
    
    필터 조건 (모두 통과해야 함):
    1. spread_ticks ≤ 1
    2. ATR% ∈ [0.15, 1.80]
    3. BB bandwidth% ≥ 0.20
    4. 1m 거래금액 ≥ 30,000,000 KRW
    5. 호가 업데이트 3초 이내
    6. 캔들 업데이트 90초 이내
    """
    
    def __init__(
        self,
        orderbook_mgr: OrderbookManager,
        candle_mgr: CandleManager
    ):
        self.orderbook_mgr = orderbook_mgr
        self.candle_mgr = candle_mgr
        
        # 파라미터 (설정에서 로드)
        self.spread_ticks_max = FILTERS.SPREAD_TICKS_MAX
        self.atr_pct_min = FILTERS.ATR_PCT_MIN
        self.atr_pct_max = FILTERS.ATR_PCT_MAX
        self.bb_bandwidth_min = FILTERS.BB_BANDWIDTH_PCT_MIN
        self.volume_1m_min = FILTERS.VOLUME_1M_KRW_MIN
        self.orderbook_stale_sec = FILTERS.ORDERBOOK_STALE_SEC
        self.candle_stale_sec = FILTERS.CANDLE_STALE_SEC
    
    def check(
        self, 
        indicators: Indicators, 
        tick_size: Decimal
    ) -> FilterResult:
        """
        모든 필터 체크
        
        Args:
            indicators: 계산된 지표
            tick_size: 호가 단위
        
        Returns:
            FilterResult 객체
        """
        result = FilterResult(passed=True)
        
        # 1. 스프레드 체크
        spread_ticks = self.orderbook_mgr.calculate_spread_ticks(tick_size)
        result.spread_ticks = spread_ticks
        
        if spread_ticks > self.spread_ticks_max:
            result.passed = False
            result.fail_reason = f"spread_ticks={spread_ticks} > {self.spread_ticks_max}"
            logger.debug(f"Filter FAIL: {result.fail_reason}")
            return result
        
        # 2. ATR% 체크
        atr_pct = indicators.atr_pct
        result.atr_pct = atr_pct
        
        if atr_pct is None:
            result.passed = False
            result.fail_reason = "ATR not available"
            return result
        
        if not (self.atr_pct_min <= atr_pct <= self.atr_pct_max):
            result.passed = False
            result.fail_reason = f"atr_pct={atr_pct:.4f} not in [{self.atr_pct_min}, {self.atr_pct_max}]"
            logger.debug(f"Filter FAIL: {result.fail_reason}")
            return result
        
        # 3. BB bandwidth% 체크
        bb_bandwidth = indicators.bb_bandwidth_pct
        result.bb_bandwidth_pct = bb_bandwidth
        
        if bb_bandwidth is None:
            result.passed = False
            result.fail_reason = "BB bandwidth not available"
            return result
        
        if bb_bandwidth < self.bb_bandwidth_min:
            result.passed = False
            result.fail_reason = f"bb_bandwidth={bb_bandwidth:.4f} < {self.bb_bandwidth_min}"
            logger.debug(f"Filter FAIL: {result.fail_reason}")
            return result
        
        # 4. 거래금액 체크
        volume_1m = self.candle_mgr.get_latest_1m_volume_krw()
        result.volume_1m_krw = volume_1m
        
        if volume_1m < float(self.volume_1m_min):
            result.passed = False
            result.fail_reason = f"volume_1m={volume_1m:,.0f} < {self.volume_1m_min:,}"
            logger.debug(f"Filter FAIL: {result.fail_reason}")
            return result
        
        # 5. 호가 신선도 체크
        orderbook_age = self.orderbook_mgr.get_age_seconds()
        result.orderbook_age_sec = orderbook_age
        
        if orderbook_age is None or orderbook_age > self.orderbook_stale_sec:
            result.passed = False
            result.fail_reason = f"orderbook_age={orderbook_age}s > {self.orderbook_stale_sec}s"
            logger.debug(f"Filter FAIL: {result.fail_reason}")
            return result
        
        # 6. 캔들 신선도 체크
        candle_fresh = self.candle_mgr.is_candle_fresh(self.candle_stale_sec)
        result.candle_fresh = candle_fresh
        
        if not candle_fresh:
            result.passed = False
            result.fail_reason = f"candle data stale (>{self.candle_stale_sec}s)"
            logger.debug(f"Filter FAIL: {result.fail_reason}")
            return result
        
        logger.debug(
            f"Filter PASS: spread={spread_ticks}, atr%={atr_pct:.3f}, "
            f"bb_bw%={bb_bandwidth:.3f}, vol={volume_1m:,.0f}"
        )
        
        return result

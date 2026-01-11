"""
기술적 지표 계산

모든 지표는 명세에 정의된 파라미터 사용 (절대 변경 금지)
- EMA(9), EMA(21)
- RSI(14, Wilder 방식)
- ATR(14, Wilder 방식)
- Bollinger Bands(20, 2.0)
- VWAP(60개 1m 캔들)
"""
from decimal import Decimal
from typing import List, Optional
from dataclasses import dataclass
import numpy as np
import logging

from config.settings import INDICATORS, REGIME

logger = logging.getLogger("xlm_bot")


@dataclass
class Indicators:
    """계산된 지표 값"""
    # EMA
    ema9: Optional[float] = None
    ema21: Optional[float] = None
    ema21_10min_ago: Optional[float] = None  # 10개 전 캔들의 EMA21
    ema21_slope_pct: Optional[float] = None  # (now - 10min_ago) / 10min_ago * 100
    
    # RSI (Wilder)
    rsi: Optional[float] = None
    
    # ATR (Wilder)
    atr: Optional[float] = None
    atr_pct: Optional[float] = None  # ATR / close * 100
    
    # Bollinger Bands
    bb_upper: Optional[float] = None
    bb_middle: Optional[float] = None  # SMA(20)
    bb_lower: Optional[float] = None
    bb_bandwidth_pct: Optional[float] = None  # (upper - lower) / middle * 100
    
    # VWAP
    vwap: Optional[float] = None
    
    # 추가 정보
    current_close: Optional[float] = None
    prev_close: Optional[float] = None


class IndicatorCalculator:
    """
    지표 계산기
    
    모든 계산은 1m 캔들 close 갱신 시점에 수행
    """
    
    def __init__(self):
        self.ema_short = INDICATORS.EMA_SHORT  # 9
        self.ema_long = INDICATORS.EMA_LONG    # 21
        self.rsi_period = INDICATORS.RSI_PERIOD  # 14
        self.atr_period = INDICATORS.ATR_PERIOD  # 14
        self.bb_period = INDICATORS.BB_PERIOD    # 20
        self.bb_std = INDICATORS.BB_STD          # 2.0
        self.vwap_window = INDICATORS.VWAP_WINDOW  # 60
        self.ema21_lookback = REGIME.EMA21_LOOKBACK_CANDLES  # 10
    
    def calculate(self, candles: List[dict]) -> Indicators:
        """
        모든 지표 계산
        
        Args:
            candles: 1분 캔들 리스트 (오래된 것부터 최신 순)
                     각 캔들은 {'open', 'high', 'low', 'close', 'volume', 'trade_price'} 포함
        
        Returns:
            계산된 지표 객체
        """
        result = Indicators()
        
        if len(candles) < max(self.ema_long, self.rsi_period, self.atr_period, self.bb_period):
            logger.warning(f"Not enough candles for indicator calculation: {len(candles)}")
            return result
        
        # numpy 배열로 변환
        closes = np.array([c['close'] for c in candles], dtype=float)
        highs = np.array([c['high'] for c in candles], dtype=float)
        lows = np.array([c['low'] for c in candles], dtype=float)
        volumes = np.array([c['volume'] for c in candles], dtype=float)
        
        # 현재/이전 종가
        result.current_close = closes[-1]
        result.prev_close = closes[-2] if len(closes) >= 2 else None
        
        # EMA 계산
        ema9_values = self._ema(closes, self.ema_short)
        ema21_values = self._ema(closes, self.ema_long)
        
        result.ema9 = ema9_values[-1]
        result.ema21 = ema21_values[-1]
        
        # EMA21 기울기 계산 (10개 전 캔들 기준)
        if len(ema21_values) > self.ema21_lookback:
            result.ema21_10min_ago = ema21_values[-(self.ema21_lookback + 1)]
            if result.ema21_10min_ago and result.ema21_10min_ago != 0:
                result.ema21_slope_pct = (
                    (result.ema21 - result.ema21_10min_ago) / result.ema21_10min_ago * 100
                )
        
        # RSI 계산 (Wilder 방식)
        result.rsi = self._wilder_rsi(closes, self.rsi_period)
        
        # ATR 계산 (Wilder 방식)
        result.atr = self._wilder_atr(highs, lows, closes, self.atr_period)
        if result.atr and result.current_close:
            result.atr_pct = result.atr / result.current_close * 100
        
        # Bollinger Bands 계산
        bb_upper, bb_middle, bb_lower = self._bollinger_bands(
            closes, self.bb_period, self.bb_std
        )
        result.bb_upper = bb_upper
        result.bb_middle = bb_middle
        result.bb_lower = bb_lower
        
        if bb_middle and bb_middle != 0:
            result.bb_bandwidth_pct = (bb_upper - bb_lower) / bb_middle * 100
        
        # VWAP 계산
        result.vwap = self._vwap(candles, self.vwap_window)
        
        return result
    
    def _ema(self, data: np.ndarray, period: int) -> np.ndarray:
        """
        EMA 계산
        
        EMA = price * k + EMA_prev * (1 - k)
        k = 2 / (period + 1)
        """
        if len(data) < period:
            return np.full(len(data), np.nan)
        
        ema = np.zeros(len(data))
        k = 2 / (period + 1)
        
        # 첫 EMA는 SMA로 초기화
        ema[period - 1] = np.mean(data[:period])
        
        # EMA 계산
        for i in range(period, len(data)):
            ema[i] = data[i] * k + ema[i - 1] * (1 - k)
        
        return ema
    
    def _wilder_rsi(self, closes: np.ndarray, period: int = 14) -> Optional[float]:
        """
        Wilder RSI 계산
        
        Wilder 방식: smoothing factor = 1/period
        """
        if len(closes) < period + 1:
            return None
        
        # 가격 변화
        deltas = np.diff(closes)
        
        gains = np.where(deltas > 0, deltas, 0)
        losses = np.where(deltas < 0, -deltas, 0)
        
        # 첫 번째 평균 (SMA)
        avg_gain = np.mean(gains[:period])
        avg_loss = np.mean(losses[:period])
        
        # Wilder smoothing
        for i in range(period, len(gains)):
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        
        if avg_loss == 0:
            return 100.0
        
        rs = avg_gain / avg_loss
        rsi = 100 - (100 / (1 + rs))
        
        return rsi
    
    def _wilder_atr(
        self, 
        highs: np.ndarray, 
        lows: np.ndarray, 
        closes: np.ndarray,
        period: int = 14
    ) -> Optional[float]:
        """
        Wilder ATR 계산
        
        True Range = max(H-L, |H-Pc|, |L-Pc|)
        ATR = Wilder smoothing of TR
        """
        if len(closes) < period + 1:
            return None
        
        # True Range 계산
        tr = np.zeros(len(closes))
        tr[0] = highs[0] - lows[0]
        
        for i in range(1, len(closes)):
            hl = highs[i] - lows[i]
            hpc = abs(highs[i] - closes[i - 1])
            lpc = abs(lows[i] - closes[i - 1])
            tr[i] = max(hl, hpc, lpc)
        
        # 첫 번째 ATR (SMA)
        atr = np.mean(tr[:period])
        
        # Wilder smoothing
        for i in range(period, len(tr)):
            atr = (atr * (period - 1) + tr[i]) / period
        
        return atr
    
    def _bollinger_bands(
        self, 
        closes: np.ndarray, 
        period: int = 20, 
        std_mult: float = 2.0
    ) -> tuple:
        """
        볼린저 밴드 계산
        
        Returns:
            (upper, middle, lower)
        """
        if len(closes) < period:
            return None, None, None
        
        # 중심선 (SMA)
        middle = np.mean(closes[-period:])
        
        # 표준편차
        std = np.std(closes[-period:], ddof=0)  # population std
        
        upper = middle + std_mult * std
        lower = middle - std_mult * std
        
        return upper, middle, lower
    
    def _vwap(self, candles: List[dict], window: int = 60) -> Optional[float]:
        """
        VWAP 계산
        
        VWAP = Σ(typical_price * volume) / Σ(volume)
        typical_price = (H + L + C) / 3
        window: 최근 N개 캔들
        """
        if len(candles) < window:
            window = len(candles)
        
        if window == 0:
            return None
        
        recent = candles[-window:]
        
        total_pv = 0.0  # price * volume 합계
        total_v = 0.0   # volume 합계
        
        for c in recent:
            typical_price = (c['high'] + c['low'] + c['close']) / 3
            volume = c['volume']
            total_pv += typical_price * volume
            total_v += volume
        
        if total_v == 0:
            return None
        
        return total_pv / total_v

"""
캔들 데이터 관리

1m/5m 캔들 버퍼 관리
- WebSocket에서 실시간 업데이트 수신
- REST API로 초기 데이터 및 폴백 로드
"""
from collections import deque
from datetime import datetime
from typing import Dict, List, Optional, Deque
from dataclasses import dataclass
import logging

from api.upbit_ws import CandleData
from utils.time_utils import now_utc, parse_upbit_datetime

logger = logging.getLogger("xlm_bot")


@dataclass
class Candle:
    """정규화된 캔들 데이터"""
    timestamp: datetime
    candle_datetime_utc: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    trade_price: float  # 누적 거래금액 (KRW)
    
    def to_dict(self) -> dict:
        return {
            'timestamp': self.timestamp,
            'candle_datetime_utc': self.candle_datetime_utc,
            'open': self.open,
            'high': self.high,
            'low': self.low,
            'close': self.close,
            'volume': self.volume,
            'trade_price': self.trade_price
        }


class CandleManager:
    """
    캔들 데이터 매니저
    
    - 1m, 5m 캔들 각각 버퍼링
    - WebSocket 업데이트 처리
    - REST API 데이터 로드
    """
    
    def __init__(self, buffer_size_1m: int = 200, buffer_size_5m: int = 50):
        self._buffer_1m: Deque[Candle] = deque(maxlen=buffer_size_1m)
        self._buffer_5m: Deque[Candle] = deque(maxlen=buffer_size_5m)
        
        # 캔들 datetime으로 중복 방지
        self._candle_keys_1m: Dict[str, int] = {}  # candle_datetime_utc -> index
        self._candle_keys_5m: Dict[str, int] = {}
        
        # 마지막 업데이트 시각
        self._last_update_1m: Optional[datetime] = None
        self._last_update_5m: Optional[datetime] = None
        
        # 새 캔들 도착 플래그 (신호 평가용)
        self._new_candle_1m: bool = False
        self._last_candle_datetime_1m: Optional[str] = None
    
    def update_from_ws(self, candle_data: CandleData) -> None:
        """
        WebSocket 캔들 데이터 업데이트
        
        같은 candle_date_time 데이터가 여러 번 전송될 수 있음.
        가장 마지막으로 수신한 데이터가 최신.
        """
        candle = Candle(
            timestamp=candle_data.timestamp,
            candle_datetime_utc=candle_data.candle_datetime_utc,
            open=candle_data.open,
            high=candle_data.high,
            low=candle_data.low,
            close=candle_data.close,
            volume=candle_data.volume,
            trade_price=candle_data.trade_price
        )
        
        candle_type = candle_data.candle_type
        candle_key = candle_data.candle_datetime_utc
        
        if candle_type == '1m':
            self._update_buffer(
                candle, candle_key, 
                self._buffer_1m, self._candle_keys_1m, '1m'
            )
            self._last_update_1m = now_utc()
            
            # 새 캔들 도착 체크
            if self._last_candle_datetime_1m != candle_key:
                self._new_candle_1m = True
                self._last_candle_datetime_1m = candle_key
                logger.debug(f"New 1m candle: {candle_key}")
        
        elif candle_type == '5m':
            self._update_buffer(
                candle, candle_key,
                self._buffer_5m, self._candle_keys_5m, '5m'
            )
            self._last_update_5m = now_utc()
    
    def _update_buffer(
        self, 
        candle: Candle, 
        candle_key: str,
        buffer: Deque[Candle],
        keys: Dict[str, int],
        candle_type: str
    ) -> None:
        """버퍼 업데이트 (기존 캔들 갱신 또는 새 캔들 추가)"""
        if candle_key in keys:
            # 기존 캔들 갱신 (같은 timestamp의 최신 데이터로 교체)
            idx = keys[candle_key]
            if 0 <= idx < len(buffer):
                buffer[idx] = candle
        else:
            # 새 캔들 추가
            buffer.append(candle)
            keys[candle_key] = len(buffer) - 1
            
            # keys 딕셔너리 정리 (오래된 키 제거)
            if len(keys) > len(buffer) * 2:
                self._cleanup_keys(buffer, keys)
    
    def _cleanup_keys(self, buffer: Deque[Candle], keys: Dict[str, int]) -> None:
        """키 딕셔너리 정리"""
        valid_keys = {c.candle_datetime_utc for c in buffer}
        keys_to_remove = [k for k in keys if k not in valid_keys]
        for k in keys_to_remove:
            del keys[k]
        
        # 인덱스 재구성
        keys.clear()
        for i, candle in enumerate(buffer):
            keys[candle.candle_datetime_utc] = i
    
    def load_from_rest(self, candles: List[Dict], candle_type: str) -> None:
        """
        REST API 캔들 데이터 로드
        
        Args:
            candles: REST API 응답 캔들 리스트 (최신 -> 오래된 순)
            candle_type: '1m' 또는 '5m'
        """
        if candle_type == '1m':
            buffer = self._buffer_1m
            keys = self._candle_keys_1m
        else:
            buffer = self._buffer_5m
            keys = self._candle_keys_5m
        
        # REST 응답은 최신순이므로 역순으로 처리
        for c in reversed(candles):
            candle_key = c.get('candle_date_time_utc', '')
            
            if candle_key in keys:
                continue  # 이미 있으면 스킵 (WebSocket 데이터가 더 최신)
            
            candle = Candle(
                timestamp=parse_upbit_datetime(candle_key) if candle_key else now_utc(),
                candle_datetime_utc=candle_key,
                open=float(c.get('opening_price', 0)),
                high=float(c.get('high_price', 0)),
                low=float(c.get('low_price', 0)),
                close=float(c.get('trade_price', 0)),
                volume=float(c.get('candle_acc_trade_volume', 0)),
                trade_price=float(c.get('candle_acc_trade_price', 0))
            )
            
            buffer.append(candle)
            keys[candle_key] = len(buffer) - 1
        
        # 시간순 정렬 (오래된 것부터)
        sorted_candles = sorted(buffer, key=lambda x: x.candle_datetime_utc)
        buffer.clear()
        keys.clear()
        for i, candle in enumerate(sorted_candles):
            buffer.append(candle)
            keys[candle.candle_datetime_utc] = i
        
        if candle_type == '1m':
            self._last_update_1m = now_utc()
            if buffer:
                self._last_candle_datetime_1m = buffer[-1].candle_datetime_utc
        else:
            self._last_update_5m = now_utc()
        
        logger.info(f"Loaded {len(buffer)} {candle_type} candles from REST")
    
    def get_candles_1m(self, count: Optional[int] = None) -> List[dict]:
        """
        1m 캔들 리스트 반환 (오래된 것부터)
        
        Args:
            count: 반환할 캔들 개수 (None이면 전체)
        
        Returns:
            캔들 딕셔너리 리스트
        """
        candles = list(self._buffer_1m)
        if count is not None:
            candles = candles[-count:]
        return [c.to_dict() for c in candles]
    
    def get_candles_5m(self, count: Optional[int] = None) -> List[dict]:
        """5m 캔들 리스트 반환"""
        candles = list(self._buffer_5m)
        if count is not None:
            candles = candles[-count:]
        return [c.to_dict() for c in candles]
    
    def has_new_candle_1m(self) -> bool:
        """새 1m 캔들 도착 여부 (읽으면 리셋됨)"""
        result = self._new_candle_1m
        self._new_candle_1m = False
        return result
    
    def peek_new_candle_1m(self) -> bool:
        """새 1m 캔들 도착 여부 (리셋 안 함)"""
        return self._new_candle_1m
    
    @property
    def last_update_1m(self) -> Optional[datetime]:
        """1m 캔들 마지막 업데이트 시각"""
        return self._last_update_1m
    
    @property
    def last_update_5m(self) -> Optional[datetime]:
        """5m 캔들 마지막 업데이트 시각"""
        return self._last_update_5m
    
    @property
    def candle_count_1m(self) -> int:
        """1m 캔들 버퍼 크기"""
        return len(self._buffer_1m)
    
    @property
    def candle_count_5m(self) -> int:
        """5m 캔들 버퍼 크기"""
        return len(self._buffer_5m)
    
    def get_latest_1m_volume_krw(self) -> float:
        """최신 1m 캔들의 거래금액 (KRW)"""
        if self._buffer_1m:
            return self._buffer_1m[-1].trade_price
        return 0.0
    
    def is_candle_fresh(self, max_age_sec: float = 90.0) -> bool:
        """
        캔들 데이터 신선도 체크
        
        Args:
            max_age_sec: 최대 허용 경과 시간 (초)
        
        Returns:
            마지막 업데이트가 max_age_sec 이내면 True
        """
        if not self._last_update_1m:
            return False
        
        age = (now_utc() - self._last_update_1m).total_seconds()
        return age <= max_age_sec

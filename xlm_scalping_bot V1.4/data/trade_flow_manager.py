"""
Trade Flow 관리자 V1.2

WebSocket trade 스트림을 받아서 rolling window 기반 분석
- 매수/매도 금액
- 비율 계산
- 초 단위 trigger 조건 지원
"""
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Deque, Optional, List
import logging

from api.upbit_ws import TradeData

logger = logging.getLogger("xlm_bot")


@dataclass
class TradeRecord:
    """개별 체결 레코드"""
    timestamp_mono: float      # time.monotonic() 기준
    timestamp_utc: datetime    # UTC 시각
    price: float
    volume: float
    value_krw: float           # price * volume
    is_buy: bool               # BID = 매수 체결
    sequential_id: int


@dataclass
class TradeFlowSnapshot:
    """Trade Flow 스냅샷 (분석 결과)"""
    window_sec: float          # window 크기
    trade_count: int           # 체결 건수
    buy_krw: float             # 매수 체결 금액
    sell_krw: float            # 매도 체결 금액
    total_krw: float           # 총 체결 금액
    buy_ratio: float           # 매수 비율 (0~1)
    net_krw: float             # 순매수 금액 (buy - sell)
    buy_count: int             # 매수 건수
    sell_count: int            # 매도 건수
    last_trade_age_sec: Optional[float] = None  # 마지막 체결 이후 경과 시간
    avg_trade_size_krw: float = 0  # 평균 체결 금액


class TradeFlowManager:
    """
    Trade Flow 관리자
    
    WebSocket trade 스트림을 받아 rolling window로 분석
    
    Features:
    - buy_krw, sell_krw, total_krw
    - buy_ratio = buy_krw / total_krw
    - net_krw = buy_krw - sell_krw
    - trade_count
    - last_trade_age_sec
    """
    
    def __init__(self, window_sec: float = 5.0, max_records: int = 1000):
        """
        Args:
            window_sec: rolling window 크기 (초)
            max_records: 최대 저장 레코드 수
        """
        self.window_sec = window_sec
        self._trades: Deque[TradeRecord] = deque(maxlen=max_records)
        self._last_sequential_id: Optional[int] = None
    
    def update(self, trade: TradeData) -> None:
        """
        새 체결 데이터 추가
        
        Args:
            trade: WebSocket에서 수신한 TradeData
        """
        # 중복 방지 (sequential_id 기준)
        if self._last_sequential_id and trade.sequential_id <= self._last_sequential_id:
            return
        
        self._last_sequential_id = trade.sequential_id
        
        record = TradeRecord(
            timestamp_mono=time.monotonic(),
            timestamp_utc=trade.timestamp,
            price=trade.trade_price,
            volume=trade.trade_volume,
            value_krw=trade.trade_value_krw,
            is_buy=trade.is_buy,
            sequential_id=trade.sequential_id
        )
        
        self._trades.append(record)
    
    def _prune_old_records(self) -> None:
        """window 밖의 오래된 레코드 제거"""
        now_mono = time.monotonic()
        cutoff = now_mono - self.window_sec
        
        while self._trades and self._trades[0].timestamp_mono < cutoff:
            self._trades.popleft()
    
    def _get_recent_trades(self) -> List[TradeRecord]:
        """window 내의 최근 체결만 반환"""
        self._prune_old_records()
        return list(self._trades)
    
    def get_snapshot(self) -> TradeFlowSnapshot:
        """
        현재 trade flow 스냅샷 반환
        
        Returns:
            TradeFlowSnapshot with all calculated metrics
        """
        trades = self._get_recent_trades()
        
        if not trades:
            return TradeFlowSnapshot(
                window_sec=self.window_sec,
                trade_count=0,
                buy_krw=0,
                sell_krw=0,
                total_krw=0,
                buy_ratio=0.5,  # 데이터 없으면 중립
                net_krw=0,
                buy_count=0,
                sell_count=0,
                last_trade_age_sec=None,
                avg_trade_size_krw=0
            )
        
        buy_krw = sum(t.value_krw for t in trades if t.is_buy)
        sell_krw = sum(t.value_krw for t in trades if not t.is_buy)
        total_krw = buy_krw + sell_krw
        
        buy_count = sum(1 for t in trades if t.is_buy)
        sell_count = len(trades) - buy_count
        
        buy_ratio = buy_krw / total_krw if total_krw > 0 else 0.5
        net_krw = buy_krw - sell_krw
        
        # 마지막 체결 경과 시간
        now_mono = time.monotonic()
        last_trade_age = now_mono - trades[-1].timestamp_mono
        
        avg_trade_size = total_krw / len(trades) if trades else 0
        
        return TradeFlowSnapshot(
            window_sec=self.window_sec,
            trade_count=len(trades),
            buy_krw=buy_krw,
            sell_krw=sell_krw,
            total_krw=total_krw,
            buy_ratio=buy_ratio,
            net_krw=net_krw,
            buy_count=buy_count,
            sell_count=sell_count,
            last_trade_age_sec=last_trade_age,
            avg_trade_size_krw=avg_trade_size
        )
    
    # 편의 프로퍼티들
    @property
    def buy_krw(self) -> float:
        """매수 체결 금액"""
        return self.get_snapshot().buy_krw
    
    @property
    def sell_krw(self) -> float:
        """매도 체결 금액"""
        return self.get_snapshot().sell_krw
    
    @property
    def total_krw(self) -> float:
        """총 체결 금액"""
        return self.get_snapshot().total_krw
    
    @property
    def buy_ratio(self) -> float:
        """매수 비율 (0~1)"""
        return self.get_snapshot().buy_ratio
    
    @property
    def net_krw(self) -> float:
        """순매수 금액"""
        return self.get_snapshot().net_krw
    
    @property
    def trade_count(self) -> int:
        """체결 건수"""
        return self.get_snapshot().trade_count
    
    @property
    def last_trade_age_sec(self) -> Optional[float]:
        """마지막 체결 경과 시간"""
        return self.get_snapshot().last_trade_age_sec
    
    def is_stale(self, max_age_sec: float = 3.0) -> bool:
        """
        체결 데이터가 stale인지 확인
        
        Args:
            max_age_sec: 최대 허용 경과 시간
        
        Returns:
            True if stale (마지막 체결이 오래됨)
        """
        age = self.last_trade_age_sec
        if age is None:
            return True  # 데이터 없음
        return age > max_age_sec
    
    def clear(self) -> None:
        """모든 레코드 삭제"""
        self._trades.clear()
        self._last_sequential_id = None

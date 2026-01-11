"""
호가 데이터 관리

WebSocket 실시간 호가 데이터 버퍼링
- best bid/ask 추적
- 스프레드 및 imbalance 계산 (top5 depth 기반 + 2초 median)
- 신선도(freshness) 체크
- REST fallback 지원
"""
from decimal import Decimal
from datetime import datetime
from typing import Optional, List, Tuple, Deque
from dataclasses import dataclass
from collections import deque
import time
import logging

from api.upbit_ws import OrderbookData
from utils.time_utils import now_utc, seconds_since

logger = logging.getLogger("xlm_bot")

# imbalance history window (seconds)
IMBALANCE_HISTORY_WINDOW_SEC = 2.0


@dataclass
class OrderbookSnapshot:
    """호가 스냅샷"""
    timestamp: datetime
    best_bid: Decimal
    best_ask: Decimal
    best_bid_size: Decimal
    best_ask_size: Decimal
    total_bid_size: Decimal
    total_ask_size: Decimal
    bids: List[Tuple[Decimal, Decimal]]  # [(price, size), ...]
    asks: List[Tuple[Decimal, Decimal]]  # [(price, size), ...]
    
    @property
    def spread(self) -> Decimal:
        """스프레드 (절대값)"""
        return self.best_ask - self.best_bid
    
    @property
    def spread_pct(self) -> float:
        """스프레드 (%)"""
        mid = (self.best_ask + self.best_bid) / 2
        if mid == 0:
            return 0.0
        return float(self.spread / mid * 100)
    
    @property
    def imbalance(self) -> float:
        """
        매수/매도 불균형 (top5 depth 기반)
        
        imbalance_raw = sum(top5 bid_size) / (sum(top5 bid_size) + sum(top5 ask_size))
        - 1에 가까울수록 매수세 강함
        - 0에 가까울수록 매도세 강함
        - 0.5면 균형
        """
        bid_depth = sum(s for _, s in self.bids[:5])
        ask_depth = sum(s for _, s in self.asks[:5])
        total = bid_depth + ask_depth
        if total == 0:
            return 0.5
        return float(bid_depth / total)


@dataclass
class ImbalanceRecord:
    """imbalance history 레코드"""
    timestamp_mono: float  # time.monotonic() 기준
    imbalance_raw: float


class OrderbookManager:
    """
    호가 데이터 매니저
    
    WebSocket에서 실시간 업데이트 수신
    신선도 필터(5초) 체크 제공
    imbalance는 top5 depth 기반 + 2초 median
    """
    
    def __init__(self):
        self._snapshot: Optional[OrderbookSnapshot] = None
        self._last_update: Optional[datetime] = None
        
        # imbalance history buffer (2초 window median용)
        self._imbalance_history: Deque[ImbalanceRecord] = deque(maxlen=200)
    
    def _calculate_imbalance_raw(self, bids: List[Tuple[Decimal, Decimal]], 
                                   asks: List[Tuple[Decimal, Decimal]]) -> float:
        """top5 depth 기반 imbalance_raw 계산"""
        bid_depth = sum(s for _, s in bids[:5])
        ask_depth = sum(s for _, s in asks[:5])
        total = bid_depth + ask_depth
        if total == 0:
            return 0.5
        return float(bid_depth / total)
    
    def _prune_imbalance_history(self) -> None:
        """2초보다 오래된 imbalance history 제거"""
        now_mono = time.monotonic()
        cutoff = now_mono - IMBALANCE_HISTORY_WINDOW_SEC
        
        while self._imbalance_history and self._imbalance_history[0].timestamp_mono < cutoff:
            self._imbalance_history.popleft()
    
    def _calculate_median_imbalance(self) -> Optional[float]:
        """
        최근 2초 window의 imbalance median 계산
        
        - N이 홀수: 정렬 후 중앙값
        - N이 짝수: 정렬 후 가운데 2개 평균
        """
        self._prune_imbalance_history()
        
        if not self._imbalance_history:
            return None
        
        values = sorted(r.imbalance_raw for r in self._imbalance_history)
        n = len(values)
        
        if n % 2 == 1:
            # 홀수: 중앙값
            return values[n // 2]
        else:
            # 짝수: 가운데 2개 평균
            mid = n // 2
            return (values[mid - 1] + values[mid]) / 2
    
    def update_from_ws(self, orderbook: OrderbookData) -> None:
        """
        WebSocket 호가 데이터 업데이트
        
        Args:
            orderbook: WebSocket에서 수신한 OrderbookData
        """
        if not orderbook.bids or not orderbook.asks:
            logger.warning("Empty orderbook received")
            return
        
        # Decimal 변환
        bids = [(Decimal(str(p)), Decimal(str(s))) for p, s in orderbook.bids]
        asks = [(Decimal(str(p)), Decimal(str(s))) for p, s in orderbook.asks]
        
        self._snapshot = OrderbookSnapshot(
            timestamp=orderbook.timestamp,
            best_bid=bids[0][0],
            best_ask=asks[0][0],
            best_bid_size=bids[0][1],
            best_ask_size=asks[0][1],
            total_bid_size=Decimal(str(orderbook.total_bid_size)),
            total_ask_size=Decimal(str(orderbook.total_ask_size)),
            bids=bids,
            asks=asks
        )
        
        self._last_update = now_utc()
        
        # imbalance_raw 계산 및 history에 추가
        imbalance_raw = self._calculate_imbalance_raw(bids, asks)
        self._imbalance_history.append(ImbalanceRecord(
            timestamp_mono=time.monotonic(),
            imbalance_raw=imbalance_raw
        ))
    
    def update_from_rest(self, payload: List[dict]) -> None:
        """
        REST API 호가 데이터로 업데이트 (WS fallback용)
        
        Args:
            payload: Upbit /v1/orderbook 응답 리스트
        """
        if not payload:
            logger.warning("Empty REST orderbook payload")
            return
        
        data = payload[0]
        units = data.get('orderbook_units', [])
        
        if not units:
            logger.warning("No orderbook_units in REST payload")
            return
        
        # 상위 5개 레벨만 사용
        top5_units = units[:5]
        
        bids = [(Decimal(str(u['bid_price'])), Decimal(str(u['bid_size']))) for u in top5_units]
        asks = [(Decimal(str(u['ask_price'])), Decimal(str(u['ask_size']))) for u in top5_units]
        
        if not bids or not asks:
            logger.warning("Empty bids or asks from REST payload")
            return
        
        # top5 합계
        total_bid = sum(s for _, s in bids)
        total_ask = sum(s for _, s in asks)
        
        self._snapshot = OrderbookSnapshot(
            timestamp=now_utc(),  # REST는 수신 시각 기준
            best_bid=bids[0][0],
            best_ask=asks[0][0],
            best_bid_size=bids[0][1],
            best_ask_size=asks[0][1],
            total_bid_size=total_bid,
            total_ask_size=total_ask,
            bids=bids,
            asks=asks
        )
        
        self._last_update = now_utc()
        
        # imbalance_raw 계산 및 history에 추가
        imbalance_raw = self._calculate_imbalance_raw(bids, asks)
        self._imbalance_history.append(ImbalanceRecord(
            timestamp_mono=time.monotonic(),
            imbalance_raw=imbalance_raw
        ))
        
        logger.debug(f"Orderbook updated from REST: bid={bids[0][0]}, ask={asks[0][0]}")
    
    def get_snapshot(self) -> Optional[OrderbookSnapshot]:
        """현재 호가 스냅샷"""
        return self._snapshot
    
    @property
    def best_bid(self) -> Optional[Decimal]:
        """최우선 매수호가"""
        return self._snapshot.best_bid if self._snapshot else None
    
    @property
    def best_ask(self) -> Optional[Decimal]:
        """최우선 매도호가"""
        return self._snapshot.best_ask if self._snapshot else None
    
    @property
    def best_bid_size(self) -> Optional[Decimal]:
        """최우선 매수호가 잔량"""
        return self._snapshot.best_bid_size if self._snapshot else None
    
    @property
    def best_ask_size(self) -> Optional[Decimal]:
        """최우선 매도호가 잔량"""
        return self._snapshot.best_ask_size if self._snapshot else None
    
    @property
    def spread(self) -> Optional[Decimal]:
        """스프레드"""
        return self._snapshot.spread if self._snapshot else None
    
    @property
    def imbalance(self) -> Optional[float]:
        """
        매수/매도 불균형 비율 (top5 depth 기반, 2초 median)
        
        history가 비어 있으면 최신 snapshot 기반 imbalance_raw 반환
        snapshot도 없으면 None
        """
        median = self._calculate_median_imbalance()
        if median is not None:
            return median
        
        # history 비어 있으면 snapshot에서 계산
        if self._snapshot:
            return self._snapshot.imbalance
        
        return None
    
    @property
    def last_update(self) -> Optional[datetime]:
        """마지막 업데이트 시각"""
        return self._last_update
    
    def is_fresh(self, max_age_sec: float = 5.0) -> bool:
        """
        호가 데이터 신선도 체크
        
        Args:
            max_age_sec: 최대 허용 경과 시간 (초)
        
        Returns:
            마지막 업데이트가 max_age_sec 이내면 True
        """
        if not self._last_update:
            return False
        
        age = seconds_since(self._last_update)
        return age <= max_age_sec
    
    def get_age_seconds(self) -> Optional[float]:
        """마지막 업데이트 이후 경과 시간 (초)"""
        if not self._last_update:
            return None
        return seconds_since(self._last_update)
    
    def calculate_spread_ticks(self, tick_size: Decimal) -> int:
        """
        스프레드를 tick 개수로 계산
        
        Args:
            tick_size: 호가 단위
        
        Returns:
            스프레드 tick 개수
        """
        if not self._snapshot or tick_size == 0:
            return 999  # 필터 실패용 큰 값
        
        spread = self._snapshot.spread
        return int(spread / tick_size)
    
    def get_bid_depth(self, levels: int = 5) -> Decimal:
        """
        매수호가 깊이 (상위 N개 레벨의 총 잔량)
        
        Args:
            levels: 레벨 수
        
        Returns:
            총 잔량
        """
        if not self._snapshot:
            return Decimal("0")
        
        total = Decimal("0")
        for i, (_, size) in enumerate(self._snapshot.bids):
            if i >= levels:
                break
            total += size
        return total
    
    def get_ask_depth(self, levels: int = 5) -> Decimal:
        """
        매도호가 깊이 (상위 N개 레벨의 총 잔량)
        """
        if not self._snapshot:
            return Decimal("0")
        
        total = Decimal("0")
        for i, (_, size) in enumerate(self._snapshot.asks):
            if i >= levels:
                break
            total += size
        return total

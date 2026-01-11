"""
Upbit WebSocket 클라이언트

WebSocket 엔드포인트: wss://api.upbit.com/websocket/v1
- 연결 유지: 120초 idle timeout, PING/PONG 필요
- 인증: 시세 정보는 인증 불필요
"""
import asyncio
import json
import uuid
from datetime import datetime
from typing import Callable, List, Optional, Any, Dict
from dataclasses import dataclass, field
import logging

import websockets
from websockets.exceptions import ConnectionClosed, WebSocketException

from config.settings import UPBIT_WS_URL, WS_PING_INTERVAL_SEC, MARKET
from utils.time_utils import timestamp_ms_to_datetime, now_utc

logger = logging.getLogger("xlm_bot")


@dataclass
class OrderbookData:
    """호가 데이터"""
    market: str
    timestamp: datetime
    asks: List[tuple]  # [(price, size), ...] 매도호가 (낮은 가격부터)
    bids: List[tuple]  # [(price, size), ...] 매수호가 (높은 가격부터)
    total_ask_size: float
    total_bid_size: float
    stream_type: str = ""  # 'SNAPSHOT' | 'REALTIME'
    
    @property
    def best_ask(self) -> float:
        """최우선 매도호가"""
        return self.asks[0][0] if self.asks else 0
    
    @property
    def best_bid(self) -> float:
        """최우선 매수호가"""
        return self.bids[0][0] if self.bids else 0
    
    @property
    def best_ask_size(self) -> float:
        """최우선 매도호가 잔량"""
        return self.asks[0][1] if self.asks else 0
    
    @property
    def best_bid_size(self) -> float:
        """최우선 매수호가 잔량"""
        return self.bids[0][1] if self.bids else 0


@dataclass
class CandleData:
    """캔들 데이터"""
    market: str
    candle_type: str  # '1s' | '1m' | '5m' 등
    timestamp: datetime
    candle_datetime_utc: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    trade_price: float  # 누적 거래금액
    stream_type: str = ""  # 'SNAPSHOT' | 'REALTIME'


@dataclass
class TradeData:
    """체결 데이터 (V1.2)"""
    market: str
    timestamp: datetime
    trade_price: float        # 체결가
    trade_volume: float       # 체결량
    ask_bid: str              # 'ASK' | 'BID' (매도/매수 체결)
    sequential_id: int        # 체결 고유 ID
    prev_closing_price: float = 0  # 전일 종가
    change: str = ""          # 'RISE' | 'EVEN' | 'FALL'
    change_price: float = 0   # 전일 대비 가격 변화
    trade_timestamp: int = 0  # 체결 타임스탬프 (ms)
    stream_type: str = ""     # 'SNAPSHOT' | 'REALTIME'
    
    @property
    def trade_value_krw(self) -> float:
        """체결 금액 (KRW)"""
        return self.trade_price * self.trade_volume
    
    @property
    def is_buy(self) -> bool:
        """매수 체결 여부"""
        return self.ask_bid == 'BID'
    
    @property
    def is_sell(self) -> bool:
        """매도 체결 여부"""
        return self.ask_bid == 'ASK'


class UpbitWebSocket:
    """
    Upbit WebSocket 클라이언트
    
    구독 타입:
    - orderbook: 호가 (codes에 ".N" 붙이면 N호가만 수신)
    - candle.1m: 1분 캔들
    - candle.5m: 5분 캔들
    """
    
    def __init__(self):
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._orderbook_callback: Optional[Callable[[OrderbookData], None]] = None
        self._candle_callback: Optional[Callable[[CandleData], None]] = None
        self._trade_callback: Optional[Callable[[TradeData], None]] = None  # V1.2
        self._running = False
        self._reconnect_count = 0
        self._max_reconnect = 5
        self._receive_task: Optional[asyncio.Task] = None
        self._ping_task: Optional[asyncio.Task] = None
        self._last_message_time: Optional[datetime] = None
    
    @property
    def is_connected(self) -> bool:
        """연결 상태"""
        return self._ws is not None and self._ws.open
    
    async def connect(self) -> bool:
        """
        WebSocket 연결
        
        Returns:
            연결 성공 여부
        """
        try:
            logger.info(f"Connecting to WebSocket: {UPBIT_WS_URL}")
            self._ws = await websockets.connect(
                UPBIT_WS_URL,
                ping_interval=None,  # 수동으로 ping 관리
                ping_timeout=None,
                close_timeout=10
            )
            self._running = True
            self._reconnect_count = 0
            logger.info("WebSocket connected")
            return True
            
        except Exception as e:
            logger.error(f"WebSocket connection failed: {e}")
            return False
    
    async def subscribe(
        self, 
        orderbook_codes: Optional[List[str]] = None,
        candle_types: Optional[List[str]] = None,
        candle_codes: Optional[List[str]] = None,
        trade_codes: Optional[List[str]] = None  # V1.2: trade 구독
    ) -> bool:
        """
        데이터 구독
        
        Args:
            orderbook_codes: 호가 구독할 마켓 코드 리스트 (e.g., ["KRW-XLM.5"])
            candle_types: 캔들 타입 리스트 (e.g., ["1m", "5m"])
            candle_codes: 캔들 구독할 마켓 코드 리스트
            trade_codes: 체결 구독할 마켓 코드 리스트 (V1.2)
        
        Returns:
            구독 성공 여부
        """
        if not self.is_connected:
            logger.error("Cannot subscribe: not connected")
            return False
        
        # 구독 메시지 구성
        ticket = {"ticket": str(uuid.uuid4())}
        format_obj = {"format": "DEFAULT"}
        
        message = [ticket]
        
        # 호가 구독
        if orderbook_codes:
            message.append({
                "type": "orderbook",
                "codes": orderbook_codes,
                "isOnlyRealtime": False  # 스냅샷 + 실시간
            })
        
        # 캔들 구독
        if candle_types and candle_codes:
            for candle_type in candle_types:
                message.append({
                    "type": f"candle.{candle_type}",
                    "codes": candle_codes,
                    "isOnlyRealtime": False
                })
        
        # V1.2: 체결 구독
        if trade_codes:
            message.append({
                "type": "trade",
                "codes": trade_codes,
                "isOnlyRealtime": False
            })
        
        message.append(format_obj)
        
        try:
            await self._ws.send(json.dumps(message))
            logger.info(f"Subscribed: {message}")
            return True
            
        except Exception as e:
            logger.error(f"Subscribe failed: {e}")
            return False
    
    def on_orderbook(self, callback: Callable[[OrderbookData], Any]) -> None:
        """호가 데이터 콜백 등록"""
        self._orderbook_callback = callback
    
    def on_candle(self, callback: Callable[[CandleData], Any]) -> None:
        """캔들 데이터 콜백 등록"""
        self._candle_callback = callback
    
    def on_trade(self, callback: Callable[[TradeData], Any]) -> None:
        """체결 데이터 콜백 등록 (V1.2)"""
        self._trade_callback = callback
    
    async def start_receiving(self) -> None:
        """데이터 수신 시작"""
        self._receive_task = asyncio.create_task(self._receive_loop())
        self._ping_task = asyncio.create_task(self._ping_loop())
    
    async def _receive_loop(self) -> None:
        """메시지 수신 루프"""
        while self._running and self.is_connected:
            try:
                message = await asyncio.wait_for(
                    self._ws.recv(),
                    timeout=WS_PING_INTERVAL_SEC + 30
                )
                
                self._last_message_time = now_utc()
                await self._handle_message(message)
                
            except asyncio.TimeoutError:
                logger.warning("WebSocket receive timeout")
                await self._try_reconnect()
                
            except ConnectionClosed as e:
                logger.warning(f"WebSocket connection closed: {e}")
                await self._try_reconnect()
                
            except Exception as e:
                logger.error(f"WebSocket receive error: {e}")
                await asyncio.sleep(1)
    
    async def _handle_message(self, message: bytes) -> None:
        """메시지 처리"""
        try:
            # 바이너리 메시지 디코딩
            if isinstance(message, bytes):
                message = message.decode('utf-8')
            
            data = json.loads(message)
            
            msg_type = data.get('type', '')
            
            if msg_type == 'orderbook':
                await self._handle_orderbook(data)
            elif msg_type.startswith('candle'):
                await self._handle_candle(data)
            elif msg_type == 'trade':
                await self._handle_trade(data)  # V1.2
            else:
                logger.debug(f"Unknown message type: {msg_type}")
                
        except json.JSONDecodeError as e:
            logger.error(f"Failed to decode message: {e}")
        except Exception as e:
            logger.error(f"Message handling error: {e}")
    
    async def _handle_orderbook(self, data: Dict) -> None:
        """호가 데이터 처리"""
        if not self._orderbook_callback:
            return
        
        try:
            units = data.get('orderbook_units', [])
            
            asks = [(u['ask_price'], u['ask_size']) for u in units]
            bids = [(u['bid_price'], u['bid_size']) for u in units]
            
            orderbook = OrderbookData(
                market=data['code'],
                timestamp=timestamp_ms_to_datetime(data['timestamp']),
                asks=asks,
                bids=bids,
                total_ask_size=data.get('total_ask_size', 0),
                total_bid_size=data.get('total_bid_size', 0),
                stream_type=data.get('stream_type', '')
            )
            
            # 콜백 호출 (sync 또는 async)
            result = self._orderbook_callback(orderbook)
            if asyncio.iscoroutine(result):
                await result
                
        except Exception as e:
            logger.error(f"Orderbook handling error: {e}")
    
    async def _handle_candle(self, data: Dict) -> None:
        """캔들 데이터 처리"""
        if not self._candle_callback:
            return
        
        try:
            candle = CandleData(
                market=data['code'],
                candle_type=data['type'].replace('candle.', ''),
                timestamp=timestamp_ms_to_datetime(data['timestamp']),
                candle_datetime_utc=data.get('candle_date_time_utc', ''),
                open=data['opening_price'],
                high=data['high_price'],
                low=data['low_price'],
                close=data['trade_price'],
                volume=data.get('candle_acc_trade_volume', 0),
                trade_price=data.get('candle_acc_trade_price', 0),
                stream_type=data.get('stream_type', '')
            )
            
            result = self._candle_callback(candle)
            if asyncio.iscoroutine(result):
                await result
                
        except Exception as e:
            logger.error(f"Candle handling error: {e}")
    
    async def _handle_trade(self, data: Dict) -> None:
        """체결 데이터 처리 (V1.2)"""
        if not self._trade_callback:
            return
        
        try:
            trade = TradeData(
                market=data['code'],
                timestamp=timestamp_ms_to_datetime(data['timestamp']),
                trade_price=data['trade_price'],
                trade_volume=data['trade_volume'],
                ask_bid=data.get('ask_bid', ''),  # 'ASK' or 'BID'
                sequential_id=data.get('sequential_id', 0),
                prev_closing_price=data.get('prev_closing_price', 0),
                change=data.get('change', ''),
                change_price=data.get('change_price', 0),
                trade_timestamp=data.get('trade_timestamp', 0),
                stream_type=data.get('stream_type', '')
            )
            
            result = self._trade_callback(trade)
            if asyncio.iscoroutine(result):
                await result
                
        except Exception as e:
            logger.error(f"Trade handling error: {e}")
    
    async def _ping_loop(self) -> None:
        """Ping 전송 루프 (연결 유지)"""
        while self._running and self.is_connected:
            try:
                await asyncio.sleep(WS_PING_INTERVAL_SEC)
                
                if self.is_connected:
                    await self._ws.ping()
                    logger.debug("WebSocket ping sent")
                    
            except Exception as e:
                logger.warning(f"Ping failed: {e}")
    
    async def _try_reconnect(self) -> None:
        """재연결 시도"""
        if not self._running:
            return
        
        self._reconnect_count += 1
        
        if self._reconnect_count > self._max_reconnect:
            logger.error(f"Max reconnect attempts ({self._max_reconnect}) exceeded")
            self._running = False
            return
        
        wait_time = 2 ** min(self._reconnect_count, 5)  # 지수 백오프, 최대 32초
        logger.info(f"Reconnecting in {wait_time}s (attempt {self._reconnect_count})")
        
        await asyncio.sleep(wait_time)
        
        if await self.connect():
            # 재구독
            await self.subscribe(
                orderbook_codes=[f"{MARKET}.5"],  # 5호가
                candle_types=["1m", "5m"],
                candle_codes=[MARKET],
                trade_codes=[MARKET]  # V1.2
            )
    
    async def disconnect(self) -> None:
        """연결 종료"""
        self._running = False
        
        if self._receive_task:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass
        
        if self._ping_task:
            self._ping_task.cancel()
            try:
                await self._ping_task
            except asyncio.CancelledError:
                pass
        
        if self._ws:
            await self._ws.close()
            self._ws = None
        
        logger.info("WebSocket disconnected")
    
    @property
    def last_message_age(self) -> Optional[float]:
        """마지막 메시지 이후 경과 시간 (초)"""
        if self._last_message_time:
            return (now_utc() - self._last_message_time).total_seconds()
        return None

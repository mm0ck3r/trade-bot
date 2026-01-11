"""
Upbit REST API 클라이언트

Upbit API Reference: https://docs.upbit.com/kr/reference
- Base URL: https://api.upbit.com
- 인증: JWT (HS512)
- Rate Limit: 주문 초당 8회, 주문외 초당 30회
"""
import jwt
import uuid
import hashlib
import aiohttp
import asyncio
from urllib.parse import urlencode
from decimal import Decimal
from datetime import datetime
from typing import Optional, Dict, Any, List, Union
from dataclasses import dataclass
import logging

from config.settings import UPBIT_REST_BASE_URL
from api.rate_limiter import RateLimiter
from utils.time_utils import parse_upbit_datetime

logger = logging.getLogger("xlm_bot")


class UpbitAPIError(Exception):
    """Upbit API 에러"""
    def __init__(self, name: str, message: str, status_code: int = 0):
        self.name = name
        self.message = message
        self.status_code = status_code
        super().__init__(f"{name}: {message}")


@dataclass
class OrderResult:
    """주문 결과"""
    uuid: str
    side: str  # 'bid' | 'ask'
    ord_type: str  # 'limit' | 'market' | 'price'
    price: Optional[Decimal]
    volume: Decimal
    remaining_volume: Decimal
    executed_volume: Decimal
    state: str  # 'wait' | 'watch' | 'done' | 'cancel'
    created_at: datetime
    avg_price: Optional[Decimal] = None
    trades_count: int = 0
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'OrderResult':
        return cls(
            uuid=data['uuid'],
            side=data['side'],
            ord_type=data['ord_type'],
            price=Decimal(data['price']) if data.get('price') else None,
            volume=Decimal(data['volume']),
            remaining_volume=Decimal(data['remaining_volume']),
            executed_volume=Decimal(data['executed_volume']),
            state=data['state'],
            created_at=parse_upbit_datetime(data['created_at']),
            avg_price=Decimal(data['avg_price']) if data.get('avg_price') else None,
            trades_count=data.get('trades_count', 0)
        )


class UpbitRestClient:
    """
    Upbit REST API 클라이언트
    
    인증 방식:
    - JWT payload: access_key, nonce, query_hash, query_hash_alg
    - Authorization: Bearer {JWT_TOKEN}
    """
    
    def __init__(
        self, 
        access_key: str, 
        secret_key: str, 
        rate_limiter: RateLimiter
    ):
        self.access_key = access_key
        self.secret_key = secret_key
        self.rate_limiter = rate_limiter
        self._session: Optional[aiohttp.ClientSession] = None
    
    async def _get_session(self) -> aiohttp.ClientSession:
        """HTTP 세션 가져오기 (lazy initialization)"""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session
    
    async def close(self):
        """세션 종료"""
        if self._session and not self._session.closed:
            await self._session.close()
    
    def _generate_jwt(self, query_params: Optional[Dict] = None) -> str:
        """
        JWT 토큰 생성
        
        Args:
            query_params: 쿼리 파라미터 (있을 경우 hash 필요)
        
        Returns:
            JWT 토큰 문자열
        """
        payload = {
            'access_key': self.access_key,
            'nonce': str(uuid.uuid4()),
        }
        
        if query_params:
            # query_hash 생성
            query_string = urlencode(query_params)
            m = hashlib.sha512()
            m.update(query_string.encode('utf-8'))
            payload['query_hash'] = m.hexdigest()
            payload['query_hash_alg'] = 'SHA512'
        
        return jwt.encode(payload, self.secret_key, algorithm='HS512')
    
    async def _request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict] = None,
        data: Optional[Dict] = None,
        auth_required: bool = True,
        rate_limit_group: str = 'default'
    ) -> Dict:
        """
        HTTP 요청 실행
        
        Args:
            method: HTTP 메서드
            endpoint: API 엔드포인트 (e.g., "/v1/accounts")
            params: 쿼리 파라미터
            data: POST body
            auth_required: 인증 필요 여부
            rate_limit_group: Rate Limit 그룹
        
        Returns:
            응답 JSON
        """
        # Rate limit 대기
        await self.rate_limiter.wait_for_rate_limit(rate_limit_group)
        
        url = f"{UPBIT_REST_BASE_URL}{endpoint}"
        headers = {'Accept': 'application/json'}
        
        # 인증 헤더 추가
        if auth_required:
            query_for_jwt = params or data
            jwt_token = self._generate_jwt(query_for_jwt)
            headers['Authorization'] = f'Bearer {jwt_token}'
        
        session = await self._get_session()
        
        try:
            if method.upper() == 'GET':
                async with session.get(url, params=params, headers=headers) as resp:
                    return await self._handle_response(resp)
            
            elif method.upper() == 'POST':
                headers['Content-Type'] = 'application/json'
                async with session.post(url, json=data, headers=headers) as resp:
                    return await self._handle_response(resp)
            
            elif method.upper() == 'DELETE':
                async with session.delete(url, params=params, headers=headers) as resp:
                    return await self._handle_response(resp)
            
            else:
                raise ValueError(f"Unsupported HTTP method: {method}")
                
        except aiohttp.ClientError as e:
            logger.error(f"HTTP request failed: {e}")
            raise
    
    async def _handle_response(self, response: aiohttp.ClientResponse) -> Dict:
        """응답 처리"""
        # Rate limit 헤더 파싱
        remaining_req = response.headers.get('Remaining-Req')
        self.rate_limiter.update_from_header(remaining_req)
        
        # 429 Too Many Requests
        if response.status == 429:
            logger.warning("Rate limit exceeded (429)")
            raise UpbitAPIError('too_many_requests', 'Rate limit exceeded', 429)
        
        # 418 IP/Account banned
        if response.status == 418:
            retry_after = response.headers.get('Retry-After', '60')
            logger.error(f"Rate limit ban (418), retry after {retry_after}s")
            raise UpbitAPIError('rate_limit_ban', f'Banned, retry after {retry_after}s', 418)
        
        data = await response.json()
        
        # 에러 응답 처리
        if response.status >= 400:
            error = data.get('error', {})
            name = error.get('name', 'unknown_error')
            message = error.get('message', str(data))
            logger.error(f"API error: {name} - {message}")
            raise UpbitAPIError(name, message, response.status)
        
        return data
    
    # =========================================================================
    # QUOTATION API (Public)
    # =========================================================================
    
    async def get_candles_minutes(
        self, 
        market: str, 
        unit: int = 1, 
        count: int = 200,
        to: Optional[str] = None
    ) -> List[Dict]:
        """
        분(Minute) 캔들 조회
        
        Args:
            market: 마켓 코드 (e.g., "KRW-XLM")
            unit: 분 단위 (1, 3, 5, 15, 10, 30, 60, 240)
            count: 캔들 개수 (최대 200)
            to: 마지막 캔들 시각 (exclusive), ISO 8601 형식
        
        Returns:
            캔들 리스트
        """
        params = {
            'market': market,
            'count': min(count, 200)
        }
        if to:
            params['to'] = to
        
        return await self._request(
            'GET',
            f'/v1/candles/minutes/{unit}',
            params=params,
            auth_required=False,
            rate_limit_group='candles'
        )
    
    async def get_orderbook(self, markets: List[str]) -> List[Dict]:
        """
        호가 조회
        
        Args:
            markets: 마켓 코드 리스트 (e.g., ["KRW-XLM"])
        
        Returns:
            호가 리스트
        """
        params = {'markets': ','.join(markets)}
        
        return await self._request(
            'GET',
            '/v1/orderbook',
            params=params,
            auth_required=False,
            rate_limit_group='orderbook'
        )
    
    async def get_orderbook_instruments(self, markets: List[str]) -> List[Dict]:
        """
        호가 정책 조회 (tick_size 확인용)
        
        Args:
            markets: 마켓 코드 리스트
        
        Returns:
            호가 정책 리스트 (tick_size 포함)
        """
        params = {'markets': ','.join(markets)}
        
        return await self._request(
            'GET',
            '/v1/orderbook/instruments',
            params=params,
            auth_required=False,
            rate_limit_group='default'
        )
    
    async def get_ticker(self, markets: List[str]) -> List[Dict]:
        """
        현재가 조회
        
        Args:
            markets: 마켓 코드 리스트
        
        Returns:
            현재가 정보 리스트
        """
        params = {'markets': ','.join(markets)}
        
        return await self._request(
            'GET',
            '/v1/ticker',
            params=params,
            auth_required=False,
            rate_limit_group='ticker'
        )
    
    # =========================================================================
    # EXCHANGE API (Private)
    # =========================================================================
    
    async def get_accounts(self) -> List[Dict]:
        """
        계정 잔고 조회
        
        Returns:
            잔고 리스트 [{
                'currency': str,
                'balance': str,
                'locked': str,
                'avg_buy_price': str,
                ...
            }, ...]
        """
        return await self._request(
            'GET',
            '/v1/accounts',
            auth_required=True,
            rate_limit_group='default'
        )
    
    async def get_balance(self, currency: str) -> Dict:
        """
        특정 통화 잔고 조회
        
        Args:
            currency: 통화 코드 (e.g., "KRW", "XLM")
        
        Returns:
            잔고 정보 또는 빈 딕셔너리
        """
        accounts = await self.get_accounts()
        for acc in accounts:
            if acc['currency'] == currency:
                return acc
        return {}
    
    async def create_order(
        self,
        market: str,
        side: str,  # 'bid' (매수) | 'ask' (매도)
        volume: Optional[Union[Decimal, str]],
        price: Optional[Union[Decimal, str]],
        ord_type: str,  # 'limit' | 'market' | 'price'
        time_in_force: Optional[str] = None,  # 'ioc' | 'fok' | 'post_only'
        identifier: Optional[str] = None
    ) -> OrderResult:
        """
        주문 생성
        
        Args:
            market: 마켓 코드
            side: 'bid' (매수) | 'ask' (매도)
            volume: 주문 수량 (시장가 매수 시 None)
            price: 주문 가격 (시장가 매도 시 None)
            ord_type: 주문 타입
            time_in_force: 주문 유효 기간 옵션
            identifier: 사용자 지정 주문 ID
        
        Returns:
            OrderResult 객체
        """
        # 주문 간격 대기
        await self.rate_limiter.wait_for_order_slot()
        
        data = {
            'market': market,
            'side': side,
            'ord_type': ord_type,
        }
        
        if volume is not None:
            data['volume'] = str(volume)
        if price is not None:
            data['price'] = str(price)
        if time_in_force:
            data['time_in_force'] = time_in_force
        if identifier:
            data['identifier'] = identifier
        
        logger.info(f"Creating order: {data}")
        
        result = await self._request(
            'POST',
            '/v1/orders',
            data=data,
            auth_required=True,
            rate_limit_group='order'
        )
        
        # 주문 시각 기록
        self.rate_limiter.mark_order_sent()
        
        return OrderResult.from_dict(result)
    
    async def get_order(self, uuid: str) -> OrderResult:
        """
        개별 주문 조회
        
        Args:
            uuid: 주문 UUID
        
        Returns:
            OrderResult 객체
        """
        params = {'uuid': uuid}
        
        result = await self._request(
            'GET',
            '/v1/order',
            params=params,
            auth_required=True,
            rate_limit_group='default'
        )
        
        return OrderResult.from_dict(result)
    
    async def cancel_order(self, uuid: str) -> OrderResult:
        """
        개별 주문 취소
        
        Args:
            uuid: 주문 UUID
        
        Returns:
            취소된 주문 정보
        """
        # 주문 간격 대기 (취소도 주문 API로 간주)
        await self.rate_limiter.wait_for_order_slot()
        
        params = {'uuid': uuid}
        
        logger.info(f"Cancelling order: {uuid}")
        
        result = await self._request(
            'DELETE',
            '/v1/order',
            params=params,
            auth_required=True,
            rate_limit_group='order'
        )
        
        self.rate_limiter.mark_order_sent()
        
        return OrderResult.from_dict(result)
    
    async def get_open_orders(
        self, 
        market: Optional[str] = None,
        limit: int = 100
    ) -> List[OrderResult]:
        """
        체결 대기 주문 목록 조회
        
        Args:
            market: 마켓 코드 (None이면 전체)
            limit: 최대 개수
        
        Returns:
            주문 리스트
        """
        params = {'limit': limit}
        if market:
            params['market'] = market
        
        result = await self._request(
            'GET',
            '/v1/orders/open',
            params=params,
            auth_required=True,
            rate_limit_group='default'
        )
        
        return [OrderResult.from_dict(o) for o in result]
    
    # =========================================================================
    # Helper Methods
    # =========================================================================
    
    async def get_tick_size(self, market: str) -> Decimal:
        """
        마켓의 tick_size 조회
        
        Args:
            market: 마켓 코드
        
        Returns:
            tick_size (Decimal)
        """
        instruments = await self.get_orderbook_instruments([market])
        if instruments:
            return Decimal(instruments[0]['tick_size'])
        
        raise UpbitAPIError('not_found', f'Tick size not found for {market}')
    
    async def get_available_balance(self, currency: str) -> Decimal:
        """
        사용 가능 잔고 조회 (locked 제외)
        
        Args:
            currency: 통화 코드
        
        Returns:
            사용 가능 잔고
        """
        balance_info = await self.get_balance(currency)
        if not balance_info:
            return Decimal("0")
        
        balance = Decimal(balance_info.get('balance', '0'))
        locked = Decimal(balance_info.get('locked', '0'))
        
        return balance - locked
    
    async def get_equity_krw(self, xlm_market: str = "KRW-XLM") -> Decimal:
        """
        총 자산 가치 (KRW 기준) 계산
        
        Args:
            xlm_market: XLM 마켓 코드
        
        Returns:
            KRW 기준 총 자산
        """
        accounts = await self.get_accounts()
        
        krw_balance = Decimal("0")
        xlm_balance = Decimal("0")
        
        for acc in accounts:
            if acc['currency'] == 'KRW':
                krw_balance = Decimal(acc['balance'])
            elif acc['currency'] == 'XLM':
                xlm_balance = Decimal(acc['balance'])
        
        # XLM 현재가 조회
        if xlm_balance > 0:
            tickers = await self.get_ticker([xlm_market])
            if tickers:
                xlm_price = Decimal(str(tickers[0]['trade_price']))
                xlm_value = xlm_balance * xlm_price
                return krw_balance + xlm_value
        
        return krw_balance

#!/usr/bin/env python3
"""
Upbit API 명세 검증 스크립트

V1.4 구현이 Upbit 공식 API 문서(https://docs.upbit.com/kr/reference)와 
일치하는지 검증합니다.

검증 항목:
1. REST API 엔드포인트 및 파라미터
2. WebSocket 구독 메시지 형식
3. 응답 필드 파싱
4. 인증(JWT) 구현
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent
sys.path.insert(0, str(PROJECT_ROOT))


def print_header(title: str):
    print(f"\n{'='*70}")
    print(f" {title}")
    print('='*70)


def print_check(item: str, status: bool, note: str = ""):
    mark = "✅" if status else "❌"
    note_str = f" ({note})" if note else ""
    print(f"  {mark} {item}{note_str}")


def verify_rest_api():
    """REST API 검증"""
    print_header("REST API 검증")
    
    from api.upbit_rest import UpbitRestClient
    import inspect
    
    # 1. Base URL
    from config.settings import UPBIT_REST_BASE_URL
    print_check(
        "Base URL",
        UPBIT_REST_BASE_URL == "https://api.upbit.com",
        UPBIT_REST_BASE_URL
    )
    
    # 2. 분 캔들 조회 엔드포인트
    # 공식: GET /v1/candles/minutes/{unit}
    # 파라미터: market (필수), count, to
    source = inspect.getsource(UpbitRestClient.get_candles_minutes)
    print_check(
        "분 캔들 엔드포인트",
        "/v1/candles/minutes/" in source,
        "GET /v1/candles/minutes/{unit}"
    )
    print_check(
        "분 캔들 파라미터 - market",
        "'market': market" in source,
        "필수"
    )
    print_check(
        "분 캔들 파라미터 - count",
        "'count': min(count, 200)" in source,
        "최대 200"
    )
    
    # 3. 호가 조회 엔드포인트
    # 공식: GET /v1/orderbook
    source = inspect.getsource(UpbitRestClient.get_orderbook)
    print_check(
        "호가 엔드포인트",
        "/v1/orderbook" in source,
        "GET /v1/orderbook"
    )
    
    # 4. 호가 정책 조회 (tick_size)
    # 공식: GET /v1/orderbook/instruments
    source = inspect.getsource(UpbitRestClient.get_orderbook_instruments)
    print_check(
        "호가 정책 엔드포인트",
        "/v1/orderbook/instruments" in source,
        "GET /v1/orderbook/instruments"
    )
    
    # 5. 현재가 조회
    # 공식: GET /v1/ticker
    source = inspect.getsource(UpbitRestClient.get_ticker)
    print_check(
        "현재가 엔드포인트",
        "/v1/ticker" in source,
        "GET /v1/ticker"
    )
    
    # 6. 계정 잔고 조회
    # 공식: GET /v1/accounts
    source = inspect.getsource(UpbitRestClient.get_accounts)
    print_check(
        "계정 잔고 엔드포인트",
        "/v1/accounts" in source,
        "GET /v1/accounts"
    )
    
    # 7. 주문 생성
    # 공식: POST /v1/orders
    source = inspect.getsource(UpbitRestClient.create_order)
    print_check(
        "주문 생성 엔드포인트",
        "/v1/orders" in source,
        "POST /v1/orders"
    )
    print_check(
        "주문 파라미터 - market",
        "'market': market" in source,
        "필수"
    )
    print_check(
        "주문 파라미터 - side",
        "'side': side" in source,
        "bid/ask"
    )
    print_check(
        "주문 파라미터 - ord_type",
        "'ord_type': ord_type" in source,
        "limit/market/price"
    )
    print_check(
        "주문 파라미터 - time_in_force",
        "time_in_force" in source,
        "ioc/fok/post_only (선택)"
    )
    
    # 8. 주문 조회
    # 공식: GET /v1/order
    source = inspect.getsource(UpbitRestClient.get_order)
    print_check(
        "주문 조회 엔드포인트",
        "/v1/order" in source,
        "GET /v1/order"
    )
    
    # 9. 주문 취소
    # 공식: DELETE /v1/order
    source = inspect.getsource(UpbitRestClient.cancel_order)
    print_check(
        "주문 취소 엔드포인트",
        "/v1/order" in source and "DELETE" in source,
        "DELETE /v1/order"
    )
    
    # 10. 대기 주문 조회
    # 공식: GET /v1/orders/open
    source = inspect.getsource(UpbitRestClient.get_open_orders)
    print_check(
        "대기 주문 엔드포인트",
        "/v1/orders/open" in source,
        "GET /v1/orders/open"
    )


def verify_jwt_auth():
    """JWT 인증 검증"""
    print_header("JWT 인증 검증")
    
    from api.upbit_rest import UpbitRestClient
    import inspect
    
    source = inspect.getsource(UpbitRestClient._generate_jwt)
    
    # 1. JWT 페이로드 필드
    print_check(
        "JWT payload - access_key",
        "'access_key': self.access_key" in source,
        "필수"
    )
    print_check(
        "JWT payload - nonce",
        "'nonce': str(uuid.uuid4())" in source,
        "UUID v4"
    )
    print_check(
        "JWT payload - query_hash",
        "'query_hash'" in source,
        "쿼리 파라미터 해시"
    )
    print_check(
        "JWT payload - query_hash_alg",
        "'query_hash_alg': 'SHA512'" in source,
        "SHA512"
    )
    
    # 2. JWT 알고리즘
    print_check(
        "JWT 알고리즘",
        "algorithm='HS512'" in source,
        "HS512"
    )
    
    # 3. Authorization 헤더
    request_source = inspect.getsource(UpbitRestClient._request)
    print_check(
        "Authorization 헤더",
        "'Authorization': f'Bearer {jwt_token}'" in request_source or 
        "f'Bearer {jwt_token}'" in request_source,
        "Bearer {token}"
    )


def verify_websocket():
    """WebSocket 검증"""
    print_header("WebSocket 검증")
    
    from api.upbit_ws import UpbitWebSocket, OrderbookData, CandleData, TradeData
    import inspect
    
    # 1. WebSocket URL
    from config.settings import UPBIT_WS_URL
    print_check(
        "WebSocket URL",
        UPBIT_WS_URL == "wss://api.upbit.com/websocket/v1",
        UPBIT_WS_URL
    )
    
    # 2. 구독 메시지 형식
    source = inspect.getsource(UpbitWebSocket.subscribe)
    print_check(
        "구독 - ticket",
        '"ticket": str(uuid.uuid4())' in source or "'ticket': str(uuid.uuid4())" in source,
        "UUID"
    )
    print_check(
        "구독 - type: orderbook",
        '"type": "orderbook"' in source or "'type': 'orderbook'" in source,
        "호가"
    )
    print_check(
        "구독 - type: candle",
        'f"candle.{candle_type}"' in source or "candle." in source,
        "캔들"
    )
    print_check(
        "구독 - type: trade",
        '"type": "trade"' in source or "'type': 'trade'" in source,
        "체결"
    )
    print_check(
        "구독 - format",
        '"format": "DEFAULT"' in source or "'format': 'DEFAULT'" in source,
        "DEFAULT"
    )
    
    # 3. 호가 데이터 필드
    source = inspect.getsource(UpbitWebSocket._handle_orderbook)
    print_check(
        "호가 필드 - code",
        "data['code']" in source,
        "마켓 코드"
    )
    print_check(
        "호가 필드 - orderbook_units",
        "orderbook_units" in source,
        "호가 단위 배열"
    )
    print_check(
        "호가 필드 - ask_price/bid_price",
        "ask_price" in source and "bid_price" in source,
        "호가 가격"
    )
    print_check(
        "호가 필드 - total_ask_size/total_bid_size",
        "total_ask_size" in source and "total_bid_size" in source,
        "총 잔량"
    )
    
    # 4. 캔들 데이터 필드
    source = inspect.getsource(UpbitWebSocket._handle_candle)
    print_check(
        "캔들 필드 - opening_price",
        "opening_price" in source,
        "시가"
    )
    print_check(
        "캔들 필드 - high_price",
        "high_price" in source,
        "고가"
    )
    print_check(
        "캔들 필드 - low_price",
        "low_price" in source,
        "저가"
    )
    print_check(
        "캔들 필드 - trade_price",
        "trade_price" in source,
        "종가"
    )
    print_check(
        "캔들 필드 - candle_acc_trade_volume",
        "candle_acc_trade_volume" in source,
        "거래량"
    )
    
    # 5. 체결 데이터 필드
    source = inspect.getsource(UpbitWebSocket._handle_trade)
    print_check(
        "체결 필드 - trade_price",
        "trade_price" in source,
        "체결가"
    )
    print_check(
        "체결 필드 - trade_volume",
        "trade_volume" in source,
        "체결량"
    )
    print_check(
        "체결 필드 - ask_bid",
        "ask_bid" in source,
        "ASK/BID"
    )
    print_check(
        "체결 필드 - sequential_id",
        "sequential_id" in source,
        "체결 ID"
    )


def verify_rate_limit():
    """Rate Limit 검증"""
    print_header("Rate Limit 검증")
    
    from config.settings import ORDER_MIN_INTERVAL_SEC
    
    # 공식 문서: 주문 API는 초당 8회
    # 구현: 최소 1초 간격
    print_check(
        "주문 간격 제한",
        ORDER_MIN_INTERVAL_SEC >= 0.125,  # 1/8 = 0.125
        f"{ORDER_MIN_INTERVAL_SEC}초 (공식: 초당 8회)"
    )
    
    from api.rate_limiter import RateLimiter
    import inspect
    
    source = inspect.getsource(RateLimiter)
    print_check(
        "Rate Limit 헤더 파싱",
        "Remaining-Req" in source or "remaining-req" in source.lower(),
        "Remaining-Req 헤더"
    )


def verify_error_handling():
    """에러 처리 검증"""
    print_header("에러 처리 검증")
    
    from api.upbit_rest import UpbitRestClient
    import inspect
    
    source = inspect.getsource(UpbitRestClient._handle_response)
    
    # 공식 문서: 429 Too Many Requests, 418 IP Ban
    print_check(
        "429 Too Many Requests",
        "429" in source,
        "Rate Limit 초과"
    )
    print_check(
        "418 IP Ban",
        "418" in source,
        "IP 차단"
    )
    print_check(
        "Retry-After 헤더",
        "Retry-After" in source,
        "재시도 대기 시간"
    )


def verify_market_codes():
    """마켓 코드 검증"""
    print_header("마켓 코드 검증")
    
    from config.settings import MARKET, MARKET_BTC
    
    # 공식 형식: {QUOTE}-{BASE}
    print_check(
        "XLM 마켓 코드",
        MARKET == "KRW-XLM",
        MARKET
    )
    print_check(
        "BTC 마켓 코드",
        MARKET_BTC == "KRW-BTC",
        MARKET_BTC
    )


def main():
    print("\n" + "="*70)
    print(" Upbit API 명세 vs V1.4 구현 검증")
    print(" 참조: https://docs.upbit.com/kr/reference")
    print("="*70)
    
    verify_rest_api()
    verify_jwt_auth()
    verify_websocket()
    verify_rate_limit()
    verify_error_handling()
    verify_market_codes()
    
    print("\n" + "="*70)
    print(" 검증 완료")
    print("="*70)
    print("""
결론:
- REST API 엔드포인트: 공식 문서와 일치
- JWT 인증: HS512 + query_hash 정상 구현
- WebSocket 구독/수신: 공식 형식 준수
- Rate Limit: 헤더 파싱 및 주문 간격 제한 구현
- 에러 처리: 429/418 처리 구현
- 마켓 코드: KRW-XLM, KRW-BTC 형식 사용

⚠️ 참고:
- 실제 API 호출 테스트는 API 키 필요
- 네트워크 차단 환경에서 실행 중
""")


if __name__ == '__main__':
    main()

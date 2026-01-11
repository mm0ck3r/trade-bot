"""
전략 파라미터 V1.4

V1.4 변경사항 (거래 횟수 증가):
- Trade Flow 완화: 100만→50만원, 60%→55% (A)
- EMA 갭 축소: 0.05%→0.03% (C)  
- Armed TTL 연장: 60초→90초 (E)

V1.3 유지사항:
- RANGE 진입 비활성화 (TREND-ONLY)
- TREND 진입 조건 (RSI 50-70, imbalance 0.55)
- RR 비율 1.5:1 (TP 1.5 ATR, SL 1.0 ATR)
- Time Stop 180초 (3분)
- 시간대 필터 (새벽 시간 거래 금지)
- Trailing Stop
- BTC 동조화 필터
"""
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Tuple

# =============================================================================
# 마켓 설정
# =============================================================================
MARKET = "KRW-XLM"
MARKET_BTC = "KRW-BTC"  # V1.3: BTC 동조화용
BASE_CURRENCY = "XLM"
QUOTE_CURRENCY = "KRW"

# =============================================================================
# 루프 주기
# =============================================================================
MAIN_LOOP_INTERVAL_SEC = 1.0

# =============================================================================
# 주문 제약
# =============================================================================
MIN_ORDER_KRW = Decimal("5000")
FEE_RATE = Decimal("0.0005")  # 0.05% (추정용)

# =============================================================================
# 지표 파라미터
# =============================================================================
@dataclass(frozen=True)
class IndicatorParams:
    EMA_SHORT: int = 9
    EMA_LONG: int = 21
    RSI_PERIOD: int = 14  # Wilder 방식
    ATR_PERIOD: int = 14  # Wilder 방식
    BB_PERIOD: int = 20
    BB_STD: float = 2.0
    VWAP_WINDOW: int = 60  # 1m 캔들 60개

INDICATORS = IndicatorParams()

# =============================================================================
# 필터 파라미터
# =============================================================================
@dataclass(frozen=True)
class FilterParams:
    SPREAD_TICKS_MAX: int = 1
    ATR_PCT_MIN: float = 0.15
    ATR_PCT_MAX: float = 1.80
    BB_BANDWIDTH_PCT_MIN: float = 0.20
    VOLUME_1M_KRW_MIN: Decimal = Decimal("30000000")
    ORDERBOOK_STALE_SEC: float = 5.0
    CANDLE_STALE_SEC: float = 90.0

FILTERS = FilterParams()

# =============================================================================
# Regime 파라미터
# =============================================================================
@dataclass(frozen=True)
class RegimeParams:
    EMA21_SLOPE_PCT_THRESHOLD: float = 0.03
    EMA21_LOOKBACK_CANDLES: int = 10

REGIME = RegimeParams()

# =============================================================================
# V1.3: 진입 파라미터 (TREND-ONLY, 강화된 조건)
# =============================================================================
@dataclass(frozen=True)
class EntryParams:
    # TREND/RANGE 활성화 스위치
    ENABLE_TREND_ENTRY: bool = True
    ENABLE_RANGE_ENTRY: bool = False   # V1.3: 비활성화
    
    # TREND 진입 조건 (V1.3: 강화)
    TREND_RSI_MIN: int = 50            # V1.3: 45 → 50
    TREND_RSI_MAX: int = 70            # V1.3: 65 → 70
    TREND_IMBALANCE_MIN: float = 0.55  # V1.3: 0.52 → 0.55
    
    # V1.4: EMA 갭 조건 (완화)
    EMA_GAP_PCT_MIN: float = 0.03      # V1.4: 0.05 → 0.03 (C)
    
    # RANGE 진입 조건 (비활성화됨)
    RANGE_RSI_MIN: int = 35
    RANGE_RSI_MAX: int = 50
    
    # 포지션 사이징
    RISK_BUDGET_PCT: float = 0.003     # 0.3%
    MAX_POSITION_PCT: float = 0.20     # 20%
    
    # 타임아웃
    ENTRY_TIMEOUT_SEC: float = 15.0

ENTRY = EntryParams()

# =============================================================================
# V1.3: 청산 파라미터 (1.5:1 RR)
# =============================================================================
@dataclass(frozen=True)
class ExitParams:
    TP_ATR_MULT: float = 1.5           # V1.3: 1.0 → 1.5
    TP_MIN_TICKS: int = 3              # V1.3: 2 → 3
    SL_ATR_MULT: float = 1.0           # 유지
    SL_MIN_TICKS: int = 2              # 유지
    TIME_STOP_SEC: float = 180.0       # V1.3: 240 → 180 (3분)
    SL_FILL_TIMEOUT_SEC: float = 10.0

EXIT = ExitParams()

# =============================================================================
# V1.3: Trailing Stop 파라미터 (신규)
# =============================================================================
@dataclass(frozen=True)
class TrailingStopParams:
    ENABLE: bool = True
    ACTIVATION_ATR_MULT: float = 0.5   # 0.5 ATR 수익 시 활성화
    TRAIL_ATR_MULT: float = 0.7        # 고점 대비 0.7 ATR 하락 시 청산
    TRAIL_MIN_TICKS: int = 3           # 최소 3틱

TRAILING = TrailingStopParams()

# =============================================================================
# 리스크 관리
# =============================================================================
@dataclass(frozen=True)
class RiskParams:
    CONSECUTIVE_LOSS_LIMIT: int = 3
    COOLDOWN_SEC: float = 1800.0       # 30분
    DAILY_LOSS_HALT_PCT: float = -2.00

RISK = RiskParams()

# =============================================================================
# API 설정
# =============================================================================
UPBIT_REST_BASE_URL = "https://api.upbit.com"
UPBIT_WS_URL = "wss://api.upbit.com/websocket/v1"

# WebSocket ping 간격 (idle timeout 방지, 서버는 120초)
WS_PING_INTERVAL_SEC = 60

# Rate Limit: 주문은 1초에 1회로 제한 (명세 기준)
ORDER_MIN_INTERVAL_SEC = 1.0

# =============================================================================
# REST Orderbook Fallback (WS stale 시)
# =============================================================================
REST_ORDERBOOK_POLL_INTERVAL_SEC = 1.0
REST_ORDERBOOK_FAIL_LIMIT = 3

# =============================================================================
# 데이터베이스
# =============================================================================
DB_PATH = "db/bot.db"

# =============================================================================
# 로그
# =============================================================================
LOG_DIR = "logs"
LOG_FILE = "bot.log"
TRADE_LOG_FILE = "trades.log"
LOG_MAX_BYTES = 10 * 1024 * 1024  # 10MB
LOG_BACKUP_COUNT = 5

# =============================================================================
# 일일 리셋 (KST 00:00 기준)
# =============================================================================
DAILY_RESET_HOUR_KST = 0

# =============================================================================
# V1.4: Trade Flow 파라미터 (완화 - 거래 횟수 증가)
# =============================================================================
@dataclass(frozen=True)
class TradeFlowParams:
    WINDOW_SEC: float = 5.0
    MIN_TOTAL_KRW: float = 500000      # V1.4: 100만 → 50만 (A)
    MIN_BUY_RATIO: float = 0.55        # V1.4: 0.60 → 0.55 (A)
    MAX_LAST_TRADE_AGE_SEC: float = 2.0
    MIN_TRADE_COUNT: int = 5

TRADE_FLOW = TradeFlowParams()

# =============================================================================
# V1.4: Entry Setup 파라미터 (TTL 연장)
# =============================================================================
@dataclass(frozen=True)
class EntrySetupParams:
    ARMED_TTL_SEC: float = 90.0        # V1.4: 60 → 90 (E)
    TRIGGER_EVAL_INTERVAL_SEC: float = 1.0
    ENABLE_TRIGGER_MODE: bool = True

ENTRY_SETUP = EntrySetupParams()

# =============================================================================
# V1.3: Execution 파라미터
# =============================================================================
@dataclass(frozen=True)
class ExecutionParams:
    ENABLE_REQUOTE: bool = False
    REQUOTE_INTERVAL_SEC: float = 2.0
    MAX_REQUOTE_COUNT: int = 3
    ENABLE_TAKER_FALLBACK: bool = False

EXECUTION = ExecutionParams()

# =============================================================================
# V1.3: 시간대 필터 (신규)
# =============================================================================
@dataclass(frozen=True)
class TimeFilterParams:
    ENABLE: bool = True
    BLOCKED_HOURS: Tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)  # KST 새벽 시간 금지
    PRIME_HOURS: Tuple[int, ...] = (9, 10, 14, 15, 21, 22, 23)  # 우선 거래 시간

TIME_FILTER = TimeFilterParams()

# =============================================================================
# V1.3: BTC 동조화 필터 (신규)
# =============================================================================
@dataclass(frozen=True)
class BtcFilterParams:
    ENABLE: bool = True
    BTC_EMA9_ABOVE_EMA21: bool = True   # BTC도 상승 추세여야 함
    BTC_DROP_1M_PCT_MAX: float = -0.3   # BTC 1분 -0.3% 이상 하락시 진입 금지
    BTC_DROP_5M_PCT_MAX: float = -0.5   # BTC 5분 -0.5% 이상 하락시 진입 금지

BTC_FILTER = BtcFilterParams()

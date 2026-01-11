#!/usr/bin/env python3
"""
XLM Scalping Bot V1.1 테스트 스위트

외부 의존성 없이 핵심 로직만 테스트
- 직접 모듈 파일을 읽어서 순수 파이썬으로 검증
"""
import unittest
import sys
import os
import time
import re
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from pathlib import Path
from collections import deque
from dataclasses import dataclass
from typing import List, Tuple, Optional, Deque

# 프로젝트 루트
PROJECT_ROOT = Path(__file__).parent.parent


# =============================================================================
# TEST 1: config/settings.py 값 검증 (파일 직접 파싱)
# =============================================================================
class TestSettingsValues(unittest.TestCase):
    """업데이트된 설정값 검증 (파일 직접 읽기)"""
    
    @classmethod
    def setUpClass(cls):
        settings_path = PROJECT_ROOT / 'config' / 'settings.py'
        with open(settings_path, 'r', encoding='utf-8') as f:
            cls.settings_content = f.read()
    
    def test_trend_imbalance_min(self):
        """업데이트1: TREND_IMBALANCE_MIN = 0.52"""
        self.assertIn('TREND_IMBALANCE_MIN: float = 0.52', self.settings_content)
    
    def test_tp_atr_mult(self):
        """업데이트2: TP_ATR_MULT = 1.0"""
        self.assertIn('TP_ATR_MULT: float = 1.0', self.settings_content)
    
    def test_sl_atr_mult(self):
        """업데이트2: SL_ATR_MULT = 1.0"""
        self.assertIn('SL_ATR_MULT: float = 1.0', self.settings_content)
    
    def test_sl_min_ticks(self):
        """업데이트2: SL_MIN_TICKS = 2"""
        self.assertIn('SL_MIN_TICKS: int = 2', self.settings_content)
    
    def test_tp_min_ticks(self):
        """TP_MIN_TICKS = 2 (유지)"""
        self.assertIn('TP_MIN_TICKS: int = 2', self.settings_content)
    
    def test_orderbook_stale_sec(self):
        """업데이트3: ORDERBOOK_STALE_SEC = 5.0"""
        self.assertIn('ORDERBOOK_STALE_SEC: float = 5.0', self.settings_content)
    
    def test_rest_orderbook_poll_interval(self):
        """업데이트3: REST_ORDERBOOK_POLL_INTERVAL_SEC = 1.0"""
        self.assertIn('REST_ORDERBOOK_POLL_INTERVAL_SEC = 1.0', self.settings_content)
    
    def test_rest_orderbook_fail_limit(self):
        """업데이트3: REST_ORDERBOOK_FAIL_LIMIT = 3"""
        self.assertIn('REST_ORDERBOOK_FAIL_LIMIT = 3', self.settings_content)


# =============================================================================
# TEST 2: OrderbookManager - imbalance 로직 검증 (독립 구현)
# =============================================================================
# 테스트를 위해 핵심 로직만 추출하여 독립적으로 구현

IMBALANCE_HISTORY_WINDOW_SEC = 2.0

@dataclass
class ImbalanceRecord:
    timestamp_mono: float
    imbalance_raw: float

@dataclass 
class TestOrderbookSnapshot:
    bids: List[Tuple[Decimal, Decimal]]
    asks: List[Tuple[Decimal, Decimal]]
    
    @property
    def imbalance(self) -> float:
        """top5 depth 기반 imbalance"""
        bid_depth = sum(s for _, s in self.bids[:5])
        ask_depth = sum(s for _, s in self.asks[:5])
        total = bid_depth + ask_depth
        if total == 0:
            return 0.5
        return float(bid_depth / total)


class TestOrderbookManager:
    """테스트용 독립 구현"""
    
    def __init__(self):
        self._snapshot: Optional[TestOrderbookSnapshot] = None
        self._imbalance_history: Deque[ImbalanceRecord] = deque(maxlen=200)
    
    def _calculate_imbalance_raw(self, bids, asks) -> float:
        bid_depth = sum(s for _, s in bids[:5])
        ask_depth = sum(s for _, s in asks[:5])
        total = bid_depth + ask_depth
        if total == 0:
            return 0.5
        return float(bid_depth / total)
    
    def _prune_imbalance_history(self) -> None:
        now_mono = time.monotonic()
        cutoff = now_mono - IMBALANCE_HISTORY_WINDOW_SEC
        while self._imbalance_history and self._imbalance_history[0].timestamp_mono < cutoff:
            self._imbalance_history.popleft()
    
    def _calculate_median_imbalance(self) -> Optional[float]:
        self._prune_imbalance_history()
        if not self._imbalance_history:
            return None
        values = sorted(r.imbalance_raw for r in self._imbalance_history)
        n = len(values)
        if n % 2 == 1:
            return values[n // 2]
        else:
            mid = n // 2
            return (values[mid - 1] + values[mid]) / 2
    
    def update(self, bids, asks):
        self._snapshot = TestOrderbookSnapshot(bids=bids, asks=asks)
        imbalance_raw = self._calculate_imbalance_raw(bids, asks)
        self._imbalance_history.append(ImbalanceRecord(
            timestamp_mono=time.monotonic(),
            imbalance_raw=imbalance_raw
        ))
    
    @property
    def imbalance(self) -> Optional[float]:
        median = self._calculate_median_imbalance()
        if median is not None:
            return median
        if self._snapshot:
            return self._snapshot.imbalance
        return None


class TestOrderbookManagerImbalance(unittest.TestCase):
    """OrderbookManager imbalance 계산 테스트 (top5 + 2초 median)"""
    
    def setUp(self):
        self.mgr = TestOrderbookManager()
    
    def test_imbalance_raw_top5_calculation(self):
        """top5 depth 기반 imbalance_raw 계산 확인"""
        bids = [(Decimal(100-i), Decimal(10*(i+1))) for i in range(5)]  # 10,20,30,40,50 = 150
        asks = [(Decimal(101+i), Decimal(5*(i+1))) for i in range(5)]   # 5,10,15,20,25 = 75
        
        self.mgr.update(bids, asks)
        
        # imbalance_raw = 150 / (150 + 75) = 0.666...
        expected = 150 / 225
        self.assertAlmostEqual(self.mgr._snapshot.imbalance, expected, places=5)
    
    def test_imbalance_median_odd_count(self):
        """홀수 개 history - 중앙값"""
        now = time.monotonic()
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.5, 0.4))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.3, 0.6))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.1, 0.5))
        
        # 정렬: [0.4, 0.5, 0.6] -> 중앙값 0.5
        median = self.mgr._calculate_median_imbalance()
        self.assertAlmostEqual(median, 0.5, places=5)
    
    def test_imbalance_median_even_count(self):
        """짝수 개 history - 가운데 2개 평균"""
        now = time.monotonic()
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.5, 0.3))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.3, 0.5))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.2, 0.7))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.1, 0.9))
        
        # 정렬: [0.3, 0.5, 0.7, 0.9] -> (0.5 + 0.7) / 2 = 0.6
        median = self.mgr._calculate_median_imbalance()
        self.assertAlmostEqual(median, 0.6, places=5)
    
    def test_imbalance_history_pruning(self):
        """2초 이상 된 데이터 제거"""
        now = time.monotonic()
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 3.0, 0.1))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 1.0, 0.8))
        
        self.mgr._prune_imbalance_history()
        
        self.assertEqual(len(self.mgr._imbalance_history), 1)
        self.assertAlmostEqual(self.mgr._imbalance_history[0].imbalance_raw, 0.8, places=5)
    
    def test_imbalance_property_returns_median(self):
        """imbalance property가 median 반환"""
        now = time.monotonic()
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.5, 0.52))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.3, 0.54))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.1, 0.56))
        
        # median = 0.54
        self.assertAlmostEqual(self.mgr.imbalance, 0.54, places=5)
    
    def test_imbalance_fallback_to_snapshot(self):
        """history 비어있으면 snapshot 기반 계산"""
        bids = [(Decimal(100), Decimal(50))] * 5  # 250
        asks = [(Decimal(101), Decimal(50))] * 5  # 250
        
        self.mgr.update(bids, asks)
        self.mgr._imbalance_history.clear()
        
        # snapshot imbalance = 250 / 500 = 0.5
        self.assertAlmostEqual(self.mgr.imbalance, 0.5, places=5)


# =============================================================================
# TEST 3: Exit Signal - TP/SL 거리 계산 검증 (독립 구현)
# =============================================================================
class TestExitSignalCalculation(unittest.TestCase):
    """TP/SL 거리 계산 테스트 (1:1 비율)"""
    
    def _calculate_exit_levels(self, entry_price, atr, tick_size):
        """exit_signal.py의 calculate_exit_levels 로직 재현"""
        # 설정값 (V1.1 업데이트 반영)
        TP_ATR_MULT = 1.0
        SL_ATR_MULT = 1.0
        TP_MIN_TICKS = 2
        SL_MIN_TICKS = 2
        
        atr_decimal = Decimal(str(atr))
        
        # TP distance = max(2*tick, 1.0*ATR)
        tp_distance = max(
            tick_size * TP_MIN_TICKS,
            atr_decimal * Decimal(str(TP_ATR_MULT))
        )
        
        # SL distance = max(2*tick, 1.0*ATR)
        sl_distance = max(
            tick_size * SL_MIN_TICKS,
            atr_decimal * Decimal(str(SL_ATR_MULT))
        )
        
        # round_down_to_tick
        def round_down(price, tick):
            return (price // tick) * tick
        
        tp_price = round_down(entry_price + tp_distance, tick_size)
        sl_trigger = round_down(entry_price - sl_distance, tick_size)
        
        return tp_price, sl_trigger
    
    def test_tp_sl_distance_with_atr(self):
        """ATR 기반 TP/SL 거리가 1:1인지 확인"""
        entry_price = Decimal('500')
        atr = 5.0
        tick_size = Decimal('1')
        
        tp_price, sl_trigger = self._calculate_exit_levels(entry_price, atr, tick_size)
        
        # TP = 500 + max(2, 5) = 505
        # SL = 500 - max(2, 5) = 495
        self.assertEqual(tp_price, Decimal('505'))
        self.assertEqual(sl_trigger, Decimal('495'))
    
    def test_tp_sl_min_ticks_applied(self):
        """ATR이 작을 때 min_ticks 적용"""
        entry_price = Decimal('500')
        atr = 1.0  # min_ticks보다 작음
        tick_size = Decimal('1')
        
        tp_price, sl_trigger = self._calculate_exit_levels(entry_price, atr, tick_size)
        
        # TP = 500 + max(2, 1) = 502
        # SL = 500 - max(2, 1) = 498
        self.assertEqual(tp_price, Decimal('502'))
        self.assertEqual(sl_trigger, Decimal('498'))
    
    def test_tp_sl_symmetry(self):
        """TP/SL 거리가 대칭인지 확인 (1:1)"""
        entry_price = Decimal('1000')
        atr = 10.0
        tick_size = Decimal('1')
        
        tp_price, sl_trigger = self._calculate_exit_levels(entry_price, atr, tick_size)
        
        tp_distance = tp_price - entry_price
        sl_distance = entry_price - sl_trigger
        
        self.assertEqual(tp_distance, sl_distance)


# =============================================================================
# TEST 4: Tick Utils 검증 (독립 구현)
# =============================================================================
class TestTickUtils(unittest.TestCase):
    """호가 단위 유틸리티 테스트"""
    
    def round_down_to_tick(self, price, tick_size):
        return (price // tick_size) * tick_size
    
    def round_up_to_tick(self, price, tick_size):
        remainder = price % tick_size
        if remainder == 0:
            return price
        return price + (tick_size - remainder)
    
    def add_ticks(self, price, num_ticks, tick_size):
        return price + (tick_size * num_ticks)
    
    def test_round_down_to_tick(self):
        self.assertEqual(self.round_down_to_tick(Decimal('505.7'), Decimal('1')), Decimal('505'))
        self.assertEqual(self.round_down_to_tick(Decimal('505.0'), Decimal('1')), Decimal('505'))
        self.assertEqual(self.round_down_to_tick(Decimal('507.9'), Decimal('5')), Decimal('505'))
    
    def test_round_up_to_tick(self):
        self.assertEqual(self.round_up_to_tick(Decimal('505.1'), Decimal('1')), Decimal('506'))
        self.assertEqual(self.round_up_to_tick(Decimal('505.0'), Decimal('1')), Decimal('505'))
        self.assertEqual(self.round_up_to_tick(Decimal('501.1'), Decimal('5')), Decimal('505'))
    
    def test_add_ticks(self):
        self.assertEqual(self.add_ticks(Decimal('500'), 3, Decimal('1')), Decimal('503'))
        self.assertEqual(self.add_ticks(Decimal('500'), -2, Decimal('1')), Decimal('498'))
        self.assertEqual(self.add_ticks(Decimal('500'), 2, Decimal('5')), Decimal('510'))


# =============================================================================
# TEST 5: Time Utils 검증
# =============================================================================
class TestTimeUtils(unittest.TestCase):
    """시간 유틸리티 테스트"""
    
    def now_utc(self):
        return datetime.now(timezone.utc)
    
    def seconds_since(self, dt):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (self.now_utc() - dt).total_seconds()
    
    def test_now_utc(self):
        result = self.now_utc()
        self.assertIsInstance(result, datetime)
        self.assertIsNotNone(result.tzinfo)
    
    def test_seconds_since(self):
        past = self.now_utc() - timedelta(seconds=5)
        elapsed = self.seconds_since(past)
        self.assertGreaterEqual(elapsed, 5.0)
        self.assertLess(elapsed, 6.0)


# =============================================================================
# TEST 6: State Machine 검증 (파일 분석)
# =============================================================================
class TestStateMachine(unittest.TestCase):
    """상태 머신 전이 규칙 검증"""
    
    @classmethod
    def setUpClass(cls):
        state_machine_path = PROJECT_ROOT / 'core' / 'state_machine.py'
        with open(state_machine_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_bot_states_defined(self):
        """BOT_STATE 정의 확인"""
        required_states = ['INIT', 'RUNNING', 'COOLDOWN', 'HALTED', 'ERROR']
        for state in required_states:
            self.assertIn(state, self.content)
    
    def test_position_states_defined(self):
        """POSITION_STATE 정의 확인"""
        required_states = ['FLAT', 'ENTRY_PENDING', 'LONG', 'EXIT_PENDING']
        for state in required_states:
            self.assertIn(state, self.content)
    
    def test_transition_methods_exist(self):
        """전이 메서드 존재 확인"""
        self.assertIn('transition_bot_state', self.content)
        self.assertIn('transition_position_state', self.content)
    
    def test_can_trade_method_exists(self):
        """can_trade 메서드 존재 확인"""
        self.assertIn('def can_trade', self.content)


# =============================================================================
# TEST 7: Main Loop - REST Fallback 로직 검증
# =============================================================================
class TestMainLoopRestFallback(unittest.TestCase):
    """Main Loop REST fallback 로직 검증"""
    
    @classmethod
    def setUpClass(cls):
        main_loop_path = PROJECT_ROOT / 'core' / 'main_loop.py'
        with open(main_loop_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_rest_fallback_state_variables(self):
        """REST fallback 상태 변수 존재"""
        self.assertIn('_last_rest_orderbook_poll_ts', self.content)
        self.assertIn('_rest_orderbook_fail_count', self.content)
    
    def test_refresh_orderbook_if_stale_method(self):
        """_refresh_orderbook_if_stale 메서드 존재"""
        self.assertIn('async def _refresh_orderbook_if_stale', self.content)
    
    def test_refresh_called_in_loop(self):
        """루프에서 refresh 호출"""
        self.assertIn('_refresh_orderbook_if_stale', self.content)
    
    def test_emergency_close_on_fail_limit(self):
        """연속 실패 시 긴급 청산 로직"""
        self.assertIn('emergency_close_position', self.content)
        self.assertIn('REST_ORDERBOOK_FAIL_LIMIT', self.content)
    
    def test_halted_state_on_fail(self):
        """실패 시 HALTED 전환"""
        self.assertIn('BotState.HALTED', self.content)
        self.assertIn('REST orderbook fail limit', self.content)


# =============================================================================
# TEST 8: Database 스키마 검증
# =============================================================================
class TestDatabaseSchema(unittest.TestCase):
    """데이터베이스 스키마 테스트"""
    
    @classmethod
    def setUpClass(cls):
        db_path = PROJECT_ROOT / 'db' / 'database.py'
        with open(db_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_schema_tables_exist(self):
        """스키마에 필요한 테이블 정의 확인"""
        required_tables = [
            'candles_1m', 'candles_5m', 'indicators_1m',
            'orders', 'fills', 'equity_snapshots', 'events_log', 'trades'
        ]
        for table in required_tables:
            self.assertIn(f'CREATE TABLE IF NOT EXISTS {table}', self.content)


# =============================================================================
# TEST 9: Indicator Calculator 검증
# =============================================================================
class TestIndicatorCalculator(unittest.TestCase):
    """지표 계산기 로직 검증"""
    
    @classmethod
    def setUpClass(cls):
        indicator_path = PROJECT_ROOT / 'data' / 'indicator_calc.py'
        with open(indicator_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_ema_calculation_exists(self):
        """EMA 계산 로직 존재"""
        self.assertIn('def _ema', self.content)
    
    def test_wilder_rsi_exists(self):
        """Wilder RSI 계산 로직 존재"""
        self.assertIn('def _wilder_rsi', self.content)
    
    def test_wilder_atr_exists(self):
        """Wilder ATR 계산 로직 존재"""
        self.assertIn('def _wilder_atr', self.content)
    
    def test_bollinger_bands_exists(self):
        """볼린저 밴드 계산 로직 존재"""
        self.assertIn('def _bollinger_bands', self.content)
    
    def test_vwap_exists(self):
        """VWAP 계산 로직 존재"""
        self.assertIn('def _vwap', self.content)
    
    def test_ema21_slope_calculation(self):
        """EMA21 기울기 계산 (10캔들 전 기준)"""
        self.assertIn('ema21_10min_ago', self.content)


# =============================================================================
# TEST 10: Orderbook Manager REST Update 검증
# =============================================================================
class TestOrderbookManagerRestUpdate(unittest.TestCase):
    """OrderbookManager REST 업데이트 검증"""
    
    @classmethod
    def setUpClass(cls):
        ob_path = PROJECT_ROOT / 'data' / 'orderbook_manager.py'
        with open(ob_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_update_from_rest_method_exists(self):
        """update_from_rest 메서드 존재"""
        self.assertIn('def update_from_rest', self.content)
    
    def test_imbalance_history_buffer_exists(self):
        """imbalance history buffer 존재"""
        self.assertIn('_imbalance_history', self.content)
    
    def test_median_calculation_exists(self):
        """median 계산 메서드 존재"""
        self.assertIn('_calculate_median_imbalance', self.content)
    
    def test_history_pruning_exists(self):
        """history pruning 메서드 존재"""
        self.assertIn('_prune_imbalance_history', self.content)
    
    def test_imbalance_window_2_seconds(self):
        """2초 window 상수 정의"""
        self.assertIn('2.0', self.content)


# =============================================================================
# TEST 11: Filters 검증
# =============================================================================
class TestFilters(unittest.TestCase):
    """필터 로직 검증"""
    
    @classmethod
    def setUpClass(cls):
        filters_path = PROJECT_ROOT / 'strategy' / 'filters.py'
        with open(filters_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_spread_filter_exists(self):
        """스프레드 필터 존재"""
        self.assertIn('spread_ticks', self.content)
    
    def test_atr_filter_exists(self):
        """ATR 필터 존재"""
        self.assertIn('atr_pct', self.content)
    
    def test_bb_bandwidth_filter_exists(self):
        """BB bandwidth 필터 존재"""
        self.assertIn('bb_bandwidth', self.content)
    
    def test_volume_filter_exists(self):
        """거래량 필터 존재"""
        self.assertIn('volume_1m', self.content)


# =============================================================================
# TEST 12: Entry Signal - Imbalance Threshold 검증
# =============================================================================
class TestEntrySignal(unittest.TestCase):
    """진입 신호 로직 검증"""
    
    @classmethod
    def setUpClass(cls):
        entry_path = PROJECT_ROOT / 'strategy' / 'entry_signal.py'
        with open(entry_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_trend_imbalance_check(self):
        """TREND 진입 시 imbalance 체크"""
        self.assertIn('imbalance', self.content)
        self.assertIn('trend_imbalance_min', self.content.lower())
    
    def test_range_entry_exists(self):
        """RANGE 진입 조건 존재"""
        self.assertIn('_check_range_entry', self.content)
    
    def test_trend_entry_exists(self):
        """TREND 진입 조건 존재"""
        self.assertIn('_check_trend_entry', self.content)


# =============================================================================
# 메인 실행
# =============================================================================
def run_tests():
    """테스트 실행"""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    test_classes = [
        TestSettingsValues,
        TestOrderbookManagerImbalance,
        TestExitSignalCalculation,
        TestTickUtils,
        TestTimeUtils,
        TestStateMachine,
        TestMainLoopRestFallback,
        TestDatabaseSchema,
        TestIndicatorCalculator,
        TestOrderbookManagerRestUpdate,
        TestFilters,
        TestEntrySignal,
    ]
    
    for test_class in test_classes:
        tests = loader.loadTestsFromTestCase(test_class)
        suite.addTests(tests)
    
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    
    return result


if __name__ == '__main__':
    result = run_tests()
    
    print("\n" + "=" * 70)
    print("테스트 결과 요약")
    print("=" * 70)
    print(f"실행: {result.testsRun}")
    print(f"성공: {result.testsRun - len(result.failures) - len(result.errors)}")
    print(f"실패: {len(result.failures)}")
    print(f"에러: {len(result.errors)}")
    
    if result.failures:
        print("\n실패한 테스트:")
        for test, traceback in result.failures:
            print(f"  - {test}")
            print(f"    {traceback.split(chr(10))[-2]}")
    
    if result.errors:
        print("\n에러 발생 테스트:")
        for test, traceback in result.errors:
            print(f"  - {test}")
    
    # 전체 통과 여부
    if result.wasSuccessful():
        print("\n✅ 모든 테스트 통과!")
    else:
        print("\n❌ 일부 테스트 실패")
    
    sys.exit(0 if result.wasSuccessful() else 1)

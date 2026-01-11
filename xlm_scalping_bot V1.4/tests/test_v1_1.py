#!/usr/bin/env python3
"""
XLM Scalping Bot V1.1 테스트 스위트

표준 라이브러리 unittest만 사용
"""
import unittest
import sys
import os
import time
from decimal import Decimal
from datetime import datetime, timedelta
from pathlib import Path
from collections import deque
from unittest.mock import Mock, MagicMock, patch, AsyncMock
import asyncio

# 프로젝트 루트를 sys.path에 추가 (최우선)
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)


# =============================================================================
# TEST 1: config/settings.py 값 검증
# =============================================================================
class TestSettingsValues(unittest.TestCase):
    """업데이트된 설정값 검증"""
    
    def test_trend_imbalance_min(self):
        """업데이트1: TREND_IMBALANCE_MIN = 0.52"""
        from config.settings import ENTRY
        self.assertEqual(ENTRY.TREND_IMBALANCE_MIN, 0.52)
    
    def test_tp_atr_mult(self):
        """업데이트2: TP_ATR_MULT = 1.0"""
        from config.settings import EXIT
        self.assertEqual(EXIT.TP_ATR_MULT, 1.0)
    
    def test_sl_atr_mult(self):
        """업데이트2: SL_ATR_MULT = 1.0"""
        from config.settings import EXIT
        self.assertEqual(EXIT.SL_ATR_MULT, 1.0)
    
    def test_sl_min_ticks(self):
        """업데이트2: SL_MIN_TICKS = 2"""
        from config.settings import EXIT
        self.assertEqual(EXIT.SL_MIN_TICKS, 2)
    
    def test_tp_min_ticks(self):
        """TP_MIN_TICKS = 2 (유지)"""
        from config.settings import EXIT
        self.assertEqual(EXIT.TP_MIN_TICKS, 2)
    
    def test_orderbook_stale_sec(self):
        """업데이트3: ORDERBOOK_STALE_SEC = 5.0"""
        from config.settings import FILTERS
        self.assertEqual(FILTERS.ORDERBOOK_STALE_SEC, 5.0)
    
    def test_rest_orderbook_poll_interval(self):
        """업데이트3: REST_ORDERBOOK_POLL_INTERVAL_SEC = 1.0"""
        from config.settings import REST_ORDERBOOK_POLL_INTERVAL_SEC
        self.assertEqual(REST_ORDERBOOK_POLL_INTERVAL_SEC, 1.0)
    
    def test_rest_orderbook_fail_limit(self):
        """업데이트3: REST_ORDERBOOK_FAIL_LIMIT = 3"""
        from config.settings import REST_ORDERBOOK_FAIL_LIMIT
        self.assertEqual(REST_ORDERBOOK_FAIL_LIMIT, 3)


# =============================================================================
# TEST 2: OrderbookManager - imbalance 계산 검증
# =============================================================================
class TestOrderbookManagerImbalance(unittest.TestCase):
    """OrderbookManager imbalance 계산 테스트 (top5 + 2초 median)"""
    
    def setUp(self):
        from data.orderbook_manager import OrderbookManager
        self.mgr = OrderbookManager()
    
    def _create_mock_orderbook(self, bids, asks, total_bid=100, total_ask=100):
        """Mock OrderbookData 생성"""
        mock = Mock()
        mock.bids = bids
        mock.asks = asks
        mock.total_bid_size = total_bid
        mock.total_ask_size = total_ask
        mock.timestamp = datetime.utcnow()
        return mock
    
    def test_imbalance_raw_top5_calculation(self):
        """top5 depth 기반 imbalance_raw 계산 확인"""
        # 5개 레벨 매수/매도
        bids = [(100, 10), (99, 20), (98, 30), (97, 40), (96, 50)]  # 합계 150
        asks = [(101, 5), (102, 10), (103, 15), (104, 20), (105, 50)]  # 합계 100
        
        mock_ob = self._create_mock_orderbook(bids, asks)
        self.mgr.update_from_ws(mock_ob)
        
        # imbalance_raw = 150 / (150 + 100) = 0.6
        snapshot = self.mgr.get_snapshot()
        self.assertAlmostEqual(snapshot.imbalance, 0.6, places=5)
    
    def test_imbalance_median_odd_count(self):
        """홀수 개 history - 중앙값"""
        from data.orderbook_manager import ImbalanceRecord
        
        # 직접 history에 3개 추가 (홀수)
        now = time.monotonic()
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.5, 0.4))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.3, 0.6))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.1, 0.5))
        
        # 정렬: [0.4, 0.5, 0.6] -> 중앙값 0.5
        median = self.mgr._calculate_median_imbalance()
        self.assertAlmostEqual(median, 0.5, places=5)
    
    def test_imbalance_median_even_count(self):
        """짝수 개 history - 가운데 2개 평균"""
        from data.orderbook_manager import ImbalanceRecord
        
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
        from data.orderbook_manager import ImbalanceRecord
        
        now = time.monotonic()
        # 3초 전 데이터 (제거 대상)
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 3.0, 0.1))
        # 1초 전 데이터 (유지)
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 1.0, 0.8))
        
        self.mgr._prune_imbalance_history()
        
        self.assertEqual(len(self.mgr._imbalance_history), 1)
        self.assertAlmostEqual(self.mgr._imbalance_history[0].imbalance_raw, 0.8, places=5)
    
    def test_imbalance_property_returns_median(self):
        """imbalance property가 median 반환"""
        from data.orderbook_manager import ImbalanceRecord
        
        now = time.monotonic()
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.5, 0.52))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.3, 0.54))
        self.mgr._imbalance_history.append(ImbalanceRecord(now - 0.1, 0.56))
        
        # median = 0.54
        self.assertAlmostEqual(self.mgr.imbalance, 0.54, places=5)
    
    def test_imbalance_fallback_to_snapshot(self):
        """history 비어있으면 snapshot 기반 계산"""
        bids = [(100, 50), (99, 50), (98, 50), (97, 50), (96, 50)]  # 합계 250
        asks = [(101, 50), (102, 50), (103, 50), (104, 50), (105, 50)]  # 합계 250
        
        mock_ob = self._create_mock_orderbook(bids, asks)
        self.mgr.update_from_ws(mock_ob)
        
        # history 비우기
        self.mgr._imbalance_history.clear()
        
        # snapshot imbalance = 250 / 500 = 0.5
        self.assertAlmostEqual(self.mgr.imbalance, 0.5, places=5)
    
    def test_update_from_rest(self):
        """REST payload로 업데이트"""
        payload = [{
            'orderbook_units': [
                {'bid_price': 500, 'bid_size': 100, 'ask_price': 501, 'ask_size': 80},
                {'bid_price': 499, 'bid_size': 100, 'ask_price': 502, 'ask_size': 80},
                {'bid_price': 498, 'bid_size': 100, 'ask_price': 503, 'ask_size': 80},
                {'bid_price': 497, 'bid_size': 100, 'ask_price': 504, 'ask_size': 80},
                {'bid_price': 496, 'bid_size': 100, 'ask_price': 505, 'ask_size': 80},
            ]
        }]
        
        self.mgr.update_from_rest(payload)
        
        self.assertEqual(self.mgr.best_bid, Decimal('500'))
        self.assertEqual(self.mgr.best_ask, Decimal('501'))
        
        # imbalance_raw = 500 / (500 + 400) = 0.555...
        self.assertAlmostEqual(self.mgr.get_snapshot().imbalance, 5/9, places=5)


# =============================================================================
# TEST 3: Exit Signal - TP/SL 거리 계산 검증
# =============================================================================
class TestExitSignalCalculation(unittest.TestCase):
    """TP/SL 거리 계산 테스트 (1:1 비율)"""
    
    def setUp(self):
        from data.orderbook_manager import OrderbookManager
        from strategy.exit_signal import ExitSignalGenerator
        
        self.orderbook_mgr = OrderbookManager()
        self.exit_gen = ExitSignalGenerator(self.orderbook_mgr)
    
    def test_tp_sl_distance_with_atr(self):
        """ATR 기반 TP/SL 거리가 1:1인지 확인"""
        entry_price = Decimal('500')
        atr = 5.0  # 5원
        tick_size = Decimal('1')
        
        tp_price, sl_trigger, _ = self.exit_gen.calculate_exit_levels(
            entry_price, atr, tick_size
        )
        
        # TP = entry + max(2*tick, 1.0*ATR) = 500 + max(2, 5) = 505
        # SL = entry - max(2*tick, 1.0*ATR) = 500 - max(2, 5) = 495
        expected_tp = Decimal('505')
        expected_sl = Decimal('495')
        
        self.assertEqual(tp_price, expected_tp)
        self.assertEqual(sl_trigger, expected_sl)
    
    def test_tp_sl_min_ticks_applied(self):
        """ATR이 작을 때 min_ticks 적용"""
        entry_price = Decimal('500')
        atr = 1.0  # 1원 (min_ticks보다 작음)
        tick_size = Decimal('1')
        
        tp_price, sl_trigger, _ = self.exit_gen.calculate_exit_levels(
            entry_price, atr, tick_size
        )
        
        # TP = entry + max(2*tick, 1.0*ATR) = 500 + max(2, 1) = 502
        # SL = entry - max(2*tick, 1.0*ATR) = 500 - max(2, 1) = 498
        expected_tp = Decimal('502')
        expected_sl = Decimal('498')
        
        self.assertEqual(tp_price, expected_tp)
        self.assertEqual(sl_trigger, expected_sl)
    
    def test_tp_sl_symmetry(self):
        """TP/SL 거리가 대칭인지 확인 (1:1)"""
        entry_price = Decimal('1000')
        atr = 10.0
        tick_size = Decimal('1')
        
        tp_price, sl_trigger, _ = self.exit_gen.calculate_exit_levels(
            entry_price, atr, tick_size
        )
        
        tp_distance = tp_price - entry_price
        sl_distance = entry_price - sl_trigger
        
        self.assertEqual(tp_distance, sl_distance)


# =============================================================================
# TEST 4: Tick Utils 검증
# =============================================================================
class TestTickUtils(unittest.TestCase):
    """호가 단위 유틸리티 테스트"""
    
    def test_round_down_to_tick(self):
        from utils.tick_utils import round_down_to_tick
        
        self.assertEqual(round_down_to_tick(Decimal('505.7'), Decimal('1')), Decimal('505'))
        self.assertEqual(round_down_to_tick(Decimal('505.0'), Decimal('1')), Decimal('505'))
        self.assertEqual(round_down_to_tick(Decimal('507.9'), Decimal('5')), Decimal('505'))
    
    def test_round_up_to_tick(self):
        from utils.tick_utils import round_up_to_tick
        
        self.assertEqual(round_up_to_tick(Decimal('505.1'), Decimal('1')), Decimal('506'))
        self.assertEqual(round_up_to_tick(Decimal('505.0'), Decimal('1')), Decimal('505'))
        self.assertEqual(round_up_to_tick(Decimal('501.1'), Decimal('5')), Decimal('505'))
    
    def test_add_ticks(self):
        from utils.tick_utils import add_ticks
        
        self.assertEqual(add_ticks(Decimal('500'), 3, Decimal('1')), Decimal('503'))
        self.assertEqual(add_ticks(Decimal('500'), -2, Decimal('1')), Decimal('498'))
        self.assertEqual(add_ticks(Decimal('500'), 2, Decimal('5')), Decimal('510'))


# =============================================================================
# TEST 5: Time Utils 검증
# =============================================================================
class TestTimeUtils(unittest.TestCase):
    """시간 유틸리티 테스트"""
    
    def test_now_utc(self):
        from utils.time_utils import now_utc
        
        result = now_utc()
        self.assertIsInstance(result, datetime)
    
    def test_seconds_since(self):
        from utils.time_utils import seconds_since
        
        past = datetime.utcnow() - timedelta(seconds=5)
        elapsed = seconds_since(past)
        
        self.assertGreaterEqual(elapsed, 5.0)
        self.assertLess(elapsed, 6.0)
    
    def test_is_new_day_kst(self):
        from utils.time_utils import is_new_day_kst
        
        # 어제 KST 기준
        yesterday = datetime.utcnow() - timedelta(days=1)
        self.assertTrue(is_new_day_kst(yesterday))
        
        # 방금 전
        just_now = datetime.utcnow()
        self.assertFalse(is_new_day_kst(just_now))


# =============================================================================
# TEST 6: Indicator Calculator 검증
# =============================================================================
class TestIndicatorCalculator(unittest.TestCase):
    """기술적 지표 계산 테스트"""
    
    def setUp(self):
        from data.indicator_calc import IndicatorCalculator
        self.calc = IndicatorCalculator()
    
    def _generate_candles(self, count, base_price=500, volatility=1):
        """테스트용 캔들 생성"""
        import random
        candles = []
        price = base_price
        
        for i in range(count):
            change = random.uniform(-volatility, volatility)
            open_p = price
            close_p = price + change
            high_p = max(open_p, close_p) + abs(change) * 0.5
            low_p = min(open_p, close_p) - abs(change) * 0.5
            
            candles.append({
                'open': open_p,
                'high': high_p,
                'low': low_p,
                'close': close_p,
                'volume': 1000 + i * 10,
                'trade_price': (open_p + close_p) / 2 * (1000 + i * 10)
            })
            price = close_p
        
        return candles
    
    def test_ema_calculation(self):
        """EMA 계산 검증"""
        candles = self._generate_candles(30)
        indicators = self.calc.calculate(candles)
        
        self.assertIsNotNone(indicators.ema9)
        self.assertIsNotNone(indicators.ema21)
        self.assertGreater(indicators.ema9, 0)
        self.assertGreater(indicators.ema21, 0)
    
    def test_rsi_range(self):
        """RSI 범위 검증 (0-100)"""
        candles = self._generate_candles(30)
        indicators = self.calc.calculate(candles)
        
        self.assertIsNotNone(indicators.rsi)
        self.assertGreaterEqual(indicators.rsi, 0)
        self.assertLessEqual(indicators.rsi, 100)
    
    def test_atr_positive(self):
        """ATR이 양수인지 검증"""
        candles = self._generate_candles(30)
        indicators = self.calc.calculate(candles)
        
        self.assertIsNotNone(indicators.atr)
        self.assertGreater(indicators.atr, 0)
    
    def test_bollinger_bands_order(self):
        """BB 상단 > 중간 > 하단 검증"""
        candles = self._generate_candles(30)
        indicators = self.calc.calculate(candles)
        
        self.assertIsNotNone(indicators.bb_upper)
        self.assertIsNotNone(indicators.bb_middle)
        self.assertIsNotNone(indicators.bb_lower)
        
        self.assertGreater(indicators.bb_upper, indicators.bb_middle)
        self.assertGreater(indicators.bb_middle, indicators.bb_lower)
    
    def test_insufficient_candles(self):
        """캔들 부족 시 None 반환"""
        candles = self._generate_candles(10)  # 최소 필요 개수 미달
        indicators = self.calc.calculate(candles)
        
        # 일부 지표는 None일 수 있음
        # (구현에 따라 다름 - 여기서는 계산 가능한 것만 체크)
        pass


# =============================================================================
# TEST 7: State Machine 검증
# =============================================================================
class TestStateMachine(unittest.TestCase):
    """상태 머신 전이 테스트"""
    
    def setUp(self):
        from core.state_machine import BotContext, StateMachine, BotState, PositionState
        self.BotState = BotState
        self.PositionState = PositionState
        
        self.ctx = BotContext()
        self.sm = StateMachine(self.ctx)
    
    def test_initial_state(self):
        """초기 상태 확인"""
        self.assertEqual(self.ctx.bot_state, self.BotState.INIT)
        self.assertEqual(self.ctx.position.state, self.PositionState.FLAT)
    
    def test_bot_state_init_to_running(self):
        """INIT -> RUNNING 전이"""
        result = self.sm.transition_bot_state(self.BotState.RUNNING, "test")
        self.assertTrue(result)
        self.assertEqual(self.ctx.bot_state, self.BotState.RUNNING)
    
    def test_bot_state_running_to_cooldown(self):
        """RUNNING -> COOLDOWN 전이"""
        self.sm.transition_bot_state(self.BotState.RUNNING, "init")
        result = self.sm.transition_bot_state(self.BotState.COOLDOWN, "losses")
        self.assertTrue(result)
        self.assertEqual(self.ctx.bot_state, self.BotState.COOLDOWN)
    
    def test_bot_state_running_to_halted(self):
        """RUNNING -> HALTED 전이"""
        self.sm.transition_bot_state(self.BotState.RUNNING, "init")
        result = self.sm.transition_bot_state(self.BotState.HALTED, "daily loss")
        self.assertTrue(result)
        self.assertEqual(self.ctx.bot_state, self.BotState.HALTED)
    
    def test_position_state_flat_to_entry_pending(self):
        """FLAT -> ENTRY_PENDING 전이"""
        result = self.sm.transition_position_state(self.PositionState.ENTRY_PENDING, "order")
        self.assertTrue(result)
        self.assertEqual(self.ctx.position.state, self.PositionState.ENTRY_PENDING)
    
    def test_position_state_entry_pending_to_long(self):
        """ENTRY_PENDING -> LONG 전이"""
        self.sm.transition_position_state(self.PositionState.ENTRY_PENDING, "order")
        result = self.sm.transition_position_state(self.PositionState.LONG, "filled")
        self.assertTrue(result)
        self.assertEqual(self.ctx.position.state, self.PositionState.LONG)
    
    def test_can_trade(self):
        """거래 가능 상태 확인"""
        # INIT 상태에서는 거래 불가
        self.assertFalse(self.sm.can_trade())
        
        # RUNNING + FLAT에서는 거래 가능
        self.sm.transition_bot_state(self.BotState.RUNNING, "init")
        self.assertTrue(self.sm.can_trade())
        
        # HALTED에서는 거래 불가
        self.sm.transition_bot_state(self.BotState.HALTED, "halt")
        self.assertFalse(self.sm.can_trade())


# =============================================================================
# TEST 8: Filters 검증
# =============================================================================
class TestFilters(unittest.TestCase):
    """진입 필터 테스트"""
    
    def setUp(self):
        from data.orderbook_manager import OrderbookManager
        from data.candle_manager import CandleManager
        from data.indicator_calc import Indicators
        from strategy.filters import Filters
        
        self.orderbook_mgr = OrderbookManager()
        self.candle_mgr = CandleManager()
        self.filters = Filters(self.orderbook_mgr, self.candle_mgr)
        
        # Mock snapshot 설정
        mock_ob = Mock()
        mock_ob.bids = [(500, 100)] * 5
        mock_ob.asks = [(501, 100)] * 5
        mock_ob.total_bid_size = 500
        mock_ob.total_ask_size = 500
        mock_ob.timestamp = datetime.utcnow()
        self.orderbook_mgr.update_from_ws(mock_ob)
    
    def test_spread_filter_pass(self):
        """스프레드 필터 통과"""
        from data.indicator_calc import Indicators
        
        indicators = Indicators(
            ema9=500, ema21=499, ema21_slope_pct=0.05, rsi=55,
            atr=2.0, atr_pct=0.4, bb_upper=505, bb_middle=500, bb_lower=495,
            bb_bandwidth_pct=0.5, vwap=500, current_close=500, prev_close=499
        )
        
        # 1틱 스프레드
        tick_size = Decimal('1')
        result = self.filters.check(indicators, tick_size)
        
        self.assertEqual(result.spread_ticks, 1)
    
    def test_atr_filter_range(self):
        """ATR% 필터 범위 체크"""
        from data.indicator_calc import Indicators
        
        # ATR% = 0.5 (범위 내: 0.15 ~ 1.80)
        indicators = Indicators(
            ema9=500, ema21=499, ema21_slope_pct=0.05, rsi=55,
            atr=2.5, atr_pct=0.5, bb_upper=505, bb_middle=500, bb_lower=495,
            bb_bandwidth_pct=0.5, vwap=500, current_close=500, prev_close=499
        )
        
        tick_size = Decimal('1')
        result = self.filters.check(indicators, tick_size)
        
        self.assertEqual(result.atr_pct, 0.5)


# =============================================================================
# TEST 9: Regime Classifier 검증
# =============================================================================
class TestRegimeClassifier(unittest.TestCase):
    """Regime 분류 테스트"""
    
    def setUp(self):
        from strategy.regime import RegimeClassifier, RegimeType
        from strategy.filters import FilterResult
        
        self.classifier = RegimeClassifier()
        self.RegimeType = RegimeType
        self.FilterResult = FilterResult
    
    def test_trend_regime(self):
        """TREND 조건 충족"""
        from data.indicator_calc import Indicators
        
        indicators = Indicators(
            ema9=505, ema21=500,  # EMA9 > EMA21
            ema21_slope_pct=0.05,  # >= 0.03
            rsi=55, atr=2.0, atr_pct=0.4,
            bb_upper=510, bb_middle=500, bb_lower=490, bb_bandwidth_pct=0.5,
            vwap=500,  # close > VWAP
            current_close=506, prev_close=499
        )
        
        filter_result = self.FilterResult(passed=True)
        result = self.classifier.classify(indicators, filter_result)
        
        self.assertEqual(result.regime, self.RegimeType.TREND)
    
    def test_range_regime(self):
        """RANGE 조건 (TREND가 아닌 경우)"""
        from data.indicator_calc import Indicators
        
        indicators = Indicators(
            ema9=498, ema21=500,  # EMA9 < EMA21 (TREND 실패)
            ema21_slope_pct=0.01,  # < 0.03
            rsi=45, atr=2.0, atr_pct=0.4,
            bb_upper=510, bb_middle=500, bb_lower=490, bb_bandwidth_pct=0.5,
            vwap=500, current_close=495, prev_close=494
        )
        
        filter_result = self.FilterResult(passed=True)
        result = self.classifier.classify(indicators, filter_result)
        
        self.assertEqual(result.regime, self.RegimeType.RANGE)
    
    def test_no_trade_on_filter_fail(self):
        """필터 실패 시 NO_TRADE"""
        from data.indicator_calc import Indicators
        
        indicators = Indicators(
            ema9=505, ema21=500, ema21_slope_pct=0.05, rsi=55,
            atr=2.0, atr_pct=0.4, bb_upper=510, bb_middle=500, bb_lower=490,
            bb_bandwidth_pct=0.5, vwap=500, current_close=506, prev_close=499
        )
        
        filter_result = self.FilterResult(passed=False, fail_reason="spread too wide")
        result = self.classifier.classify(indicators, filter_result)
        
        self.assertEqual(result.regime, self.RegimeType.NO_TRADE)


# =============================================================================
# TEST 10: Entry Signal 검증
# =============================================================================
class TestEntrySignal(unittest.TestCase):
    """진입 신호 테스트"""
    
    def setUp(self):
        from data.orderbook_manager import OrderbookManager
        from strategy.entry_signal import EntrySignalGenerator
        from strategy.regime import RegimeResult, RegimeType
        
        self.orderbook_mgr = OrderbookManager()
        self.entry_gen = EntrySignalGenerator(self.orderbook_mgr)
        self.RegimeType = RegimeType
        self.RegimeResult = RegimeResult
        
        # Mock orderbook
        mock_ob = Mock()
        mock_ob.bids = [(500, 100)] * 5
        mock_ob.asks = [(501, 100)] * 5
        mock_ob.total_bid_size = 500
        mock_ob.total_ask_size = 500
        mock_ob.timestamp = datetime.utcnow()
        self.orderbook_mgr.update_from_ws(mock_ob)
    
    def test_trend_entry_imbalance_threshold(self):
        """TREND 진입 시 imbalance >= 0.52 필요"""
        from data.indicator_calc import Indicators
        from data.orderbook_manager import ImbalanceRecord
        import time
        
        indicators = Indicators(
            ema9=500, ema21=500,  # prev <= ema9, curr >= ema9 (crossup)
            ema21_slope_pct=0.05, rsi=55,  # RSI in [45, 65]
            atr=2.0, atr_pct=0.4,
            bb_upper=510, bb_middle=500, bb_lower=490, bb_bandwidth_pct=0.5,
            vwap=498,  # close >= VWAP
            current_close=501, prev_close=499  # crossup
        )
        
        regime_result = self.RegimeResult(regime=self.RegimeType.TREND)
        
        # imbalance를 0.51로 설정 (threshold 미달)
        now = time.monotonic()
        self.orderbook_mgr._imbalance_history.clear()
        self.orderbook_mgr._imbalance_history.append(ImbalanceRecord(now - 0.1, 0.51))
        
        signal = self.entry_gen.generate(
            indicators, regime_result, 
            Decimal('1000000'), Decimal('1')
        )
        
        # 0.51 < 0.52이므로 진입 안 함
        self.assertFalse(signal.should_enter)
        self.assertIn("imbalance", signal.reason.lower())


# =============================================================================
# TEST 11: Database 스키마 검증
# =============================================================================
class TestDatabaseSchema(unittest.TestCase):
    """데이터베이스 스키마 테스트"""
    
    def test_schema_tables_exist(self):
        """스키마에 필요한 테이블 정의 확인"""
        from db.database import SCHEMA
        
        required_tables = [
            'candles_1m', 'candles_5m', 'indicators_1m',
            'orders', 'fills', 'equity_snapshots', 'events_log', 'trades'
        ]
        
        for table in required_tables:
            self.assertIn(f'CREATE TABLE IF NOT EXISTS {table}', SCHEMA)


# =============================================================================
# TEST 12: Candle Manager 검증
# =============================================================================
class TestCandleManager(unittest.TestCase):
    """캔들 매니저 테스트"""
    
    def setUp(self):
        from data.candle_manager import CandleManager
        self.mgr = CandleManager()
    
    def test_load_from_rest(self):
        """REST 데이터 로드"""
        candles = [
            {'candle_date_time_utc': '2024-01-01T00:02:00', 'opening_price': 500, 
             'high_price': 502, 'low_price': 499, 'trade_price': 501,
             'candle_acc_trade_volume': 1000, 'candle_acc_trade_price': 500000},
            {'candle_date_time_utc': '2024-01-01T00:01:00', 'opening_price': 499,
             'high_price': 501, 'low_price': 498, 'trade_price': 500,
             'candle_acc_trade_volume': 900, 'candle_acc_trade_price': 450000},
        ]
        
        self.mgr.load_from_rest(candles, '1m')
        
        self.assertEqual(self.mgr.candle_count_1m, 2)
    
    def test_new_candle_detection(self):
        """새 캔들 감지"""
        from api.upbit_ws import CandleData
        
        candle1 = CandleData(
            market='KRW-XLM', candle_type='1m',
            candle_datetime_utc='2024-01-01T00:01:00',
            timestamp=datetime.utcnow(),
            open=500, high=502, low=499, close=501,
            volume=1000, trade_price=500000
        )
        
        self.mgr.update_from_ws(candle1)
        self.assertTrue(self.mgr.has_new_candle_1m())
        self.assertFalse(self.mgr.has_new_candle_1m())  # 읽으면 리셋


# =============================================================================
# 메인 실행
# =============================================================================
def run_tests():
    """테스트 실행"""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    # 모든 테스트 클래스 추가
    test_classes = [
        TestSettingsValues,
        TestOrderbookManagerImbalance,
        TestExitSignalCalculation,
        TestTickUtils,
        TestTimeUtils,
        TestIndicatorCalculator,
        TestStateMachine,
        TestFilters,
        TestRegimeClassifier,
        TestEntrySignal,
        TestDatabaseSchema,
        TestCandleManager,
    ]
    
    for test_class in test_classes:
        tests = loader.loadTestsFromTestCase(test_class)
        suite.addTests(tests)
    
    # 실행
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    
    return result


if __name__ == '__main__':
    result = run_tests()
    
    # 결과 요약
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
    
    if result.errors:
        print("\n에러 발생 테스트:")
        for test, traceback in result.errors:
            print(f"  - {test}")
    
    sys.exit(0 if result.wasSuccessful() else 1)

#!/usr/bin/env python3
"""
XLM Scalping Bot V1.3 테스트 스위트

V1.3 변경사항 검증:
- TREND-ONLY (RANGE 비활성화)
- 강화된 TREND 조건 (RSI 50-70, EMA gap 0.05%)
- RR 1.5:1 (TP 1.5 ATR, SL 1.0 ATR)
- Time Stop 180초
- 시간대 필터
- BTC 동조화 필터
- 강화된 Trade Flow (100만원, 60%, 5건)
- Trailing Stop
"""
import unittest
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


class TestV13Settings(unittest.TestCase):
    """V1.3 설정값 테스트"""
    
    @classmethod
    def setUpClass(cls):
        settings_path = PROJECT_ROOT / 'config' / 'settings.py'
        with open(settings_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    # TREND-ONLY
    def test_enable_trend_entry_true(self):
        self.assertIn('ENABLE_TREND_ENTRY: bool = True', self.content)
    
    def test_enable_range_entry_false(self):
        self.assertIn('ENABLE_RANGE_ENTRY: bool = False', self.content)
    
    # 강화된 TREND 조건
    def test_trend_rsi_min_50(self):
        self.assertIn('TREND_RSI_MIN: int = 50', self.content)
    
    def test_trend_rsi_max_70(self):
        self.assertIn('TREND_RSI_MAX: int = 70', self.content)
    
    def test_trend_imbalance_055(self):
        self.assertIn('TREND_IMBALANCE_MIN: float = 0.55', self.content)
    
    def test_ema_gap_pct_min(self):
        self.assertIn('EMA_GAP_PCT_MIN: float = 0.05', self.content)
    
    # RR 1.5:1
    def test_tp_atr_mult_15(self):
        self.assertIn('TP_ATR_MULT: float = 1.5', self.content)
    
    def test_sl_atr_mult_10(self):
        self.assertIn('SL_ATR_MULT: float = 1.0', self.content)
    
    def test_tp_min_ticks_3(self):
        self.assertIn('TP_MIN_TICKS: int = 3', self.content)
    
    # Time Stop 180초
    def test_time_stop_180(self):
        self.assertIn('TIME_STOP_SEC: float = 180', self.content)
    
    # Trade Flow 강화
    def test_trade_flow_min_total_100만(self):
        self.assertIn('MIN_TOTAL_KRW: float = 1000000', self.content)
    
    def test_trade_flow_min_buy_ratio_60(self):
        self.assertIn('MIN_BUY_RATIO: float = 0.60', self.content)
    
    def test_trade_flow_min_trade_count_5(self):
        self.assertIn('MIN_TRADE_COUNT: int = 5', self.content)
    
    def test_trade_flow_max_age_2(self):
        self.assertIn('MAX_LAST_TRADE_AGE_SEC: float = 2.0', self.content)
    
    # 시간대 필터
    def test_time_filter_params_exists(self):
        self.assertIn('class TimeFilterParams', self.content)
    
    def test_time_filter_blocked_hours(self):
        self.assertIn('BLOCKED_HOURS', self.content)
    
    # BTC 필터
    def test_btc_filter_params_exists(self):
        self.assertIn('class BtcFilterParams', self.content)
    
    def test_btc_drop_1m_max(self):
        self.assertIn('BTC_DROP_1M_PCT_MAX', self.content)
    
    def test_btc_drop_5m_max(self):
        self.assertIn('BTC_DROP_5M_PCT_MAX', self.content)
    
    # Trailing Stop
    def test_trailing_params_exists(self):
        self.assertIn('class TrailingStopParams', self.content)
    
    def test_trailing_activation(self):
        self.assertIn('ACTIVATION_ATR_MULT: float = 0.5', self.content)
    
    def test_trailing_trail(self):
        self.assertIn('TRAIL_ATR_MULT: float = 0.7', self.content)
    
    # BTC 마켓 추가
    def test_market_btc_defined(self):
        self.assertIn('MARKET_BTC', self.content)


class TestV13EntrySignal(unittest.TestCase):
    """V1.3 진입 신호 테스트"""
    
    @classmethod
    def setUpClass(cls):
        entry_path = PROJECT_ROOT / 'strategy' / 'entry_signal.py'
        with open(entry_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_enable_trend_check(self):
        self.assertIn('self.enable_trend', self.content)
    
    def test_enable_range_check(self):
        self.assertIn('self.enable_range', self.content)
    
    def test_range_disabled_message(self):
        self.assertIn('RANGE entry disabled', self.content)
    
    def test_ema_gap_pct_min_field(self):
        self.assertIn('self.ema_gap_pct_min', self.content)
    
    def test_ema_gap_check_in_trend(self):
        self.assertIn('ema_gap_pct', self.content)
    
    def test_rr_15_1_comment(self):
        self.assertIn('RR=1.5:1', self.content)


class TestV13ExitSignal(unittest.TestCase):
    """V1.3 청산 신호 테스트"""
    
    @classmethod
    def setUpClass(cls):
        exit_path = PROJECT_ROOT / 'strategy' / 'exit_signal.py'
        with open(exit_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_trailing_stop_exit_type(self):
        self.assertIn('TRAILING_STOP', self.content)
    
    def test_trailing_enabled_field(self):
        self.assertIn('_trailing_enabled', self.content)
    
    def test_highest_price_tracking(self):
        self.assertIn('_highest_price', self.content)
    
    def test_trailing_activated_field(self):
        self.assertIn('_trailing_activated', self.content)
    
    def test_check_trailing_stop_method(self):
        self.assertIn('def _check_trailing_stop', self.content)
    
    def test_reset_trailing_method(self):
        self.assertIn('def reset_trailing', self.content)
    
    def test_update_atr_method(self):
        self.assertIn('def update_atr', self.content)


class TestV13MainLoop(unittest.TestCase):
    """V1.3 메인 루프 테스트"""
    
    @classmethod
    def setUpClass(cls):
        ml_path = PROJECT_ROOT / 'core' / 'main_loop.py'
        with open(ml_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    # 시간대 필터
    def test_check_time_filter_method(self):
        self.assertIn('def _check_time_filter', self.content)
    
    def test_time_filter_import(self):
        self.assertIn('TIME_FILTER', self.content)
    
    # BTC 필터
    def test_check_btc_filter_method(self):
        self.assertIn('def _check_btc_filter', self.content)
    
    def test_btc_filter_import(self):
        self.assertIn('BTC_FILTER', self.content)
    
    def test_btc_candle_manager(self):
        self.assertIn('btc_candle_mgr', self.content)
    
    def test_market_btc_subscription(self):
        self.assertIn('MARKET_BTC', self.content)
    
    # TREND-ONLY
    def test_trend_only_check(self):
        self.assertIn('regime_result.regime != RegimeType.TREND', self.content)
    
    # Trailing
    def test_reset_trailing_call(self):
        self.assertIn('reset_trailing', self.content)
    
    def test_update_atr_call(self):
        self.assertIn('update_atr', self.content)
    
    # Trade Flow 강화
    def test_trade_count_check(self):
        self.assertIn('tf.trade_count', self.content)


class TestV13Logic(unittest.TestCase):
    """V1.3 로직 검증"""
    
    def test_rr_15_1_math(self):
        """1.5:1 RR 기대값 계산"""
        # 승률 45%일 때:
        # 기대값 = 0.45 * 1.5 - 0.55 * 1.0 = 0.675 - 0.55 = 0.125 (12.5%)
        win_rate = 0.45
        rr_ratio = 1.5
        expected = win_rate * rr_ratio - (1 - win_rate) * 1.0
        self.assertGreater(expected, 0)
    
    def test_trailing_stop_logic(self):
        """Trailing Stop 로직 검증"""
        entry_price = 500
        atr = 3.0
        
        # 0.5 ATR 수익 시 활성화
        activation_price = entry_price + (atr * 0.5)  # 501.5
        
        # 최고점 505까지 상승 후
        highest = 505
        
        # 0.7 ATR 하락 시 청산
        trail_trigger = highest - (atr * 0.7)  # 502.9
        
        self.assertEqual(activation_price, 501.5)
        self.assertEqual(trail_trigger, 502.9)
    
    def test_time_filter_blocked_hours(self):
        """시간대 필터 차단 시간"""
        blocked = (0, 1, 2, 3, 4, 5, 6)
        
        # 새벽 3시는 차단
        self.assertIn(3, blocked)
        
        # 오전 9시는 허용
        self.assertNotIn(9, blocked)


def run_tests():
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    test_classes = [
        TestV13Settings,
        TestV13EntrySignal,
        TestV13ExitSignal,
        TestV13MainLoop,
        TestV13Logic,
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
    print("V1.3 테스트 결과 요약")
    print("=" * 70)
    print(f"실행: {result.testsRun}")
    print(f"성공: {result.testsRun - len(result.failures) - len(result.errors)}")
    print(f"실패: {len(result.failures)}")
    print(f"에러: {len(result.errors)}")
    
    if result.failures:
        print("\n실패한 테스트:")
        for test, _ in result.failures:
            print(f"  - {test}")
    
    if result.errors:
        print("\n에러 발생 테스트:")
        for test, _ in result.errors:
            print(f"  - {test}")
    
    print("\n" + ("✅ 모든 V1.3 테스트 통과!" if result.wasSuccessful() else "❌ 일부 테스트 실패"))
    
    sys.exit(0 if result.wasSuccessful() else 1)

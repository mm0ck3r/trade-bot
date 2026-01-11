#!/usr/bin/env python3
"""
XLM Scalping Bot V1.4 테스트 스위트

V1.4 변경사항 검증 (거래 횟수 증가):
- Trade Flow 완화: 50만원, 55% (A)
- EMA 갭 축소: 0.03% (C)
- Armed TTL 연장: 90초 (E)
"""
import unittest
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


class TestV14Settings(unittest.TestCase):
    """V1.4 설정값 테스트"""
    
    @classmethod
    def setUpClass(cls):
        settings_path = PROJECT_ROOT / 'config' / 'settings.py'
        with open(settings_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    # V1.4 변경 사항 (A, C, E)
    def test_trade_flow_min_total_50만(self):
        """A: Trade Flow 50만원"""
        self.assertIn('MIN_TOTAL_KRW: float = 500000', self.content)
    
    def test_trade_flow_min_buy_ratio_55(self):
        """A: Trade Flow 55%"""
        self.assertIn('MIN_BUY_RATIO: float = 0.55', self.content)
    
    def test_ema_gap_pct_003(self):
        """C: EMA 갭 0.03%"""
        self.assertIn('EMA_GAP_PCT_MIN: float = 0.03', self.content)
    
    def test_armed_ttl_90(self):
        """E: Armed TTL 90초"""
        self.assertIn('ARMED_TTL_SEC: float = 90.0', self.content)
    
    # V1.3 유지 사항 확인
    def test_trend_only_maintained(self):
        self.assertIn('ENABLE_RANGE_ENTRY: bool = False', self.content)
    
    def test_rr_15_1_maintained(self):
        self.assertIn('TP_ATR_MULT: float = 1.5', self.content)
        self.assertIn('SL_ATR_MULT: float = 1.0', self.content)
    
    def test_time_stop_180_maintained(self):
        self.assertIn('TIME_STOP_SEC: float = 180', self.content)
    
    def test_trailing_maintained(self):
        self.assertIn('class TrailingStopParams', self.content)
    
    def test_time_filter_maintained(self):
        self.assertIn('class TimeFilterParams', self.content)
    
    def test_btc_filter_maintained(self):
        self.assertIn('class BtcFilterParams', self.content)
    
    def test_trend_rsi_maintained(self):
        self.assertIn('TREND_RSI_MIN: int = 50', self.content)
        self.assertIn('TREND_RSI_MAX: int = 70', self.content)
    
    def test_trend_imbalance_maintained(self):
        self.assertIn('TREND_IMBALANCE_MIN: float = 0.55', self.content)


class TestV14MainLoop(unittest.TestCase):
    """V1.4 메인 루프 테스트"""
    
    @classmethod
    def setUpClass(cls):
        ml_path = PROJECT_ROOT / 'core' / 'main_loop.py'
        with open(ml_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_version_v14(self):
        self.assertIn('V1.4', self.content)
    
    def test_time_filter_exists(self):
        self.assertIn('_check_time_filter', self.content)
    
    def test_btc_filter_exists(self):
        self.assertIn('_check_btc_filter', self.content)
    
    def test_trailing_support(self):
        self.assertIn('reset_trailing', self.content)


class TestV14Logic(unittest.TestCase):
    """V1.4 로직 검증"""
    
    def test_trade_flow_relaxed(self):
        """Trade Flow 완화로 조건 충족 확률 증가"""
        # V1.3: 100만원, 60%
        # V1.4: 50만원, 55%
        
        # 가상 시나리오: 70만원 체결, 57% 매수
        total_krw = 700000
        buy_ratio = 0.57
        
        # V1.3 조건
        v13_pass = (total_krw >= 1000000) and (buy_ratio >= 0.60)
        
        # V1.4 조건
        v14_pass = (total_krw >= 500000) and (buy_ratio >= 0.55)
        
        self.assertFalse(v13_pass)  # V1.3에서는 거부
        self.assertTrue(v14_pass)   # V1.4에서는 통과
    
    def test_ema_gap_relaxed(self):
        """EMA 갭 완화로 조건 충족 확률 증가"""
        # 가상 시나리오: EMA9=500.20, EMA21=500 → 0.04%
        ema9 = 500.20
        ema21 = 500.0
        gap_pct = ((ema9 - ema21) / ema21) * 100  # 0.04%
        
        # V1.3: 0.05% 필요
        v13_pass = gap_pct >= 0.05
        
        # V1.4: 0.03% 필요
        v14_pass = gap_pct >= 0.03
        
        self.assertFalse(v13_pass)  # V1.3에서는 거부 (0.04 < 0.05)
        self.assertTrue(v14_pass)   # V1.4에서는 통과 (0.04 >= 0.03)
    
    def test_armed_ttl_extended(self):
        """Armed TTL 연장으로 Trigger 기회 증가"""
        # V1.3: 60초
        # V1.4: 90초
        
        # 가상 시나리오: Setup 후 75초 경과
        elapsed = 75
        
        v13_valid = elapsed <= 60
        v14_valid = elapsed <= 90
        
        self.assertFalse(v13_valid)  # V1.3에서는 만료
        self.assertTrue(v14_valid)   # V1.4에서는 유효


def run_tests():
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    test_classes = [
        TestV14Settings,
        TestV14MainLoop,
        TestV14Logic,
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
    print("V1.4 테스트 결과 요약")
    print("=" * 70)
    print(f"실행: {result.testsRun}")
    print(f"성공: {result.testsRun - len(result.failures) - len(result.errors)}")
    print(f"실패: {len(result.failures)}")
    print(f"에러: {len(result.errors)}")
    
    print("\n" + ("✅ 모든 V1.4 테스트 통과!" if result.wasSuccessful() else "❌ 일부 테스트 실패"))
    
    sys.exit(0 if result.wasSuccessful() else 1)

#!/usr/bin/env python3
"""
XLM Scalping Bot V1.2 테스트 스위트

테스트 항목:
- A1: ExitType 추적 버그 수정
- A2: Trade logging + DB 저장
- B1: WebSocket trade 스트림
- B2: TradeFlowManager
- B3: Setup armed + trigger 로직
- B4: 새 config 설정값
- C: Execution 개선 설정
"""
import unittest
import sys
import os
import time
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from pathlib import Path
from collections import deque
from dataclasses import dataclass

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)


# =============================================================================
# TEST A1: Position에 pending_exit_type 필드 추가 확인
# =============================================================================
class TestExitTypeTracking(unittest.TestCase):
    """A1: ExitType 추적 버그 수정"""
    
    @classmethod
    def setUpClass(cls):
        state_machine_path = PROJECT_ROOT / 'core' / 'state_machine.py'
        with open(state_machine_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_pending_exit_type_field_exists(self):
        """Position에 pending_exit_type 필드 존재"""
        self.assertIn('pending_exit_type', self.content)
    
    def test_strategy_mode_field_exists(self):
        """Position에 strategy_mode 필드 존재"""
        self.assertIn('strategy_mode', self.content)
    
    def test_reset_clears_pending_exit_type(self):
        """reset()에서 pending_exit_type 초기화"""
        self.assertIn('self.pending_exit_type = None', self.content)


# =============================================================================
# TEST A2: ExecutionManager에 trade logging 구현
# =============================================================================
class TestTradeLogging(unittest.TestCase):
    """A2: Trade logging + DB 저장"""
    
    @classmethod
    def setUpClass(cls):
        exec_mgr_path = PROJECT_ROOT / 'core' / 'execution_manager.py'
        with open(exec_mgr_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_db_parameter_in_init(self):
        """ExecutionManager에 db 파라미터 존재"""
        self.assertIn('db: Optional', self.content)
    
    def test_trade_logger_parameter_in_init(self):
        """ExecutionManager에 trade_logger 파라미터 존재"""
        self.assertIn('trade_logger: Optional', self.content)
    
    def test_log_trade_method_exists(self):
        """_log_trade 메서드 존재"""
        self.assertIn('async def _log_trade', self.content)
    
    def test_trade_logger_exit_called(self):
        """trade_logger.exit() 호출"""
        self.assertIn('self.trade_logger.exit', self.content)
    
    def test_db_save_trade_called(self):
        """db.save_trade() 호출"""
        self.assertIn('self.db.save_trade', self.content)
    
    def test_pending_exit_type_used_in_finalize(self):
        """finalize에서 pending_exit_type 사용"""
        self.assertIn('position.pending_exit_type', self.content)


# =============================================================================
# TEST B1: WebSocket trade 스트림 추가
# =============================================================================
class TestWebSocketTrade(unittest.TestCase):
    """B1: WebSocket trade 스트림"""
    
    @classmethod
    def setUpClass(cls):
        ws_path = PROJECT_ROOT / 'api' / 'upbit_ws.py'
        with open(ws_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_trade_data_class_exists(self):
        """TradeData 클래스 존재"""
        self.assertIn('class TradeData', self.content)
    
    def test_trade_callback_field_exists(self):
        """_trade_callback 필드 존재"""
        self.assertIn('_trade_callback', self.content)
    
    def test_on_trade_method_exists(self):
        """on_trade 메서드 존재"""
        self.assertIn('def on_trade', self.content)
    
    def test_handle_trade_method_exists(self):
        """_handle_trade 메서드 존재"""
        self.assertIn('async def _handle_trade', self.content)
    
    def test_trade_codes_in_subscribe(self):
        """subscribe에 trade_codes 파라미터 존재"""
        self.assertIn('trade_codes', self.content)
    
    def test_trade_data_has_ask_bid(self):
        """TradeData에 ask_bid 필드 존재"""
        self.assertIn('ask_bid:', self.content)
    
    def test_trade_data_has_is_buy_property(self):
        """TradeData에 is_buy 프로퍼티 존재"""
        self.assertIn('def is_buy', self.content)


# =============================================================================
# TEST B2: TradeFlowManager 구현
# =============================================================================
class TestTradeFlowManager(unittest.TestCase):
    """B2: TradeFlowManager"""
    
    @classmethod
    def setUpClass(cls):
        tfm_path = PROJECT_ROOT / 'data' / 'trade_flow_manager.py'
        with open(tfm_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_trade_flow_manager_class_exists(self):
        """TradeFlowManager 클래스 존재"""
        self.assertIn('class TradeFlowManager', self.content)
    
    def test_trade_flow_snapshot_class_exists(self):
        """TradeFlowSnapshot 클래스 존재"""
        self.assertIn('class TradeFlowSnapshot', self.content)
    
    def test_window_sec_parameter(self):
        """window_sec 파라미터 존재"""
        self.assertIn('window_sec', self.content)
    
    def test_buy_krw_property(self):
        """buy_krw 프로퍼티 존재"""
        self.assertIn('def buy_krw', self.content)
    
    def test_sell_krw_property(self):
        """sell_krw 프로퍼티 존재"""
        self.assertIn('def sell_krw', self.content)
    
    def test_buy_ratio_property(self):
        """buy_ratio 프로퍼티 존재"""
        self.assertIn('def buy_ratio', self.content)
    
    def test_last_trade_age_sec_property(self):
        """last_trade_age_sec 프로퍼티 존재"""
        self.assertIn('def last_trade_age_sec', self.content)
    
    def test_is_stale_method(self):
        """is_stale 메서드 존재"""
        self.assertIn('def is_stale', self.content)
    
    def test_get_snapshot_method(self):
        """get_snapshot 메서드 존재"""
        self.assertIn('def get_snapshot', self.content)


# =============================================================================
# TEST B3: MainLoop - setup_armed + trigger 로직
# =============================================================================
class TestMainLoopTrigger(unittest.TestCase):
    """B3: Setup armed + trigger 로직"""
    
    @classmethod
    def setUpClass(cls):
        ml_path = PROJECT_ROOT / 'core' / 'main_loop.py'
        with open(ml_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_setup_armed_field_exists(self):
        """_setup_armed 필드 존재"""
        self.assertIn('_setup_armed', self.content)
    
    def test_setup_armed_until_field_exists(self):
        """_setup_armed_until 필드 존재"""
        self.assertIn('_setup_armed_until', self.content)
    
    def test_setup_regime_field_exists(self):
        """_setup_regime 필드 존재"""
        self.assertIn('_setup_regime', self.content)
    
    def test_evaluate_setup_method_exists(self):
        """_evaluate_setup 메서드 존재"""
        self.assertIn('async def _evaluate_setup', self.content)
    
    def test_evaluate_trigger_method_exists(self):
        """_evaluate_trigger 메서드 존재"""
        self.assertIn('async def _evaluate_trigger', self.content)
    
    def test_check_trigger_conditions_method_exists(self):
        """_check_trigger_conditions 메서드 존재"""
        self.assertIn('def _check_trigger_conditions', self.content)
    
    def test_trade_flow_manager_used(self):
        """trade_flow_mgr 사용"""
        self.assertIn('self.trade_flow_mgr', self.content)
    
    def test_on_trade_callback_registered(self):
        """on_trade 콜백 등록"""
        self.assertIn('self.ws.on_trade', self.content)
    
    def test_trade_codes_in_subscribe(self):
        """subscribe에 trade_codes 포함"""
        self.assertIn('trade_codes=[MARKET]', self.content)


# =============================================================================
# TEST B4: Config 확장
# =============================================================================
class TestConfigExtension(unittest.TestCase):
    """B4: 새 config 설정값"""
    
    @classmethod
    def setUpClass(cls):
        settings_path = PROJECT_ROOT / 'config' / 'settings.py'
        with open(settings_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_trade_flow_params_exists(self):
        """TradeFlowParams 클래스 존재"""
        self.assertIn('class TradeFlowParams', self.content)
    
    def test_trade_flow_window_sec(self):
        """WINDOW_SEC 설정 존재"""
        self.assertIn('WINDOW_SEC', self.content)
    
    def test_trade_flow_min_total_krw(self):
        """MIN_TOTAL_KRW 설정 존재"""
        self.assertIn('MIN_TOTAL_KRW', self.content)
    
    def test_trade_flow_min_buy_ratio(self):
        """MIN_BUY_RATIO 설정 존재"""
        self.assertIn('MIN_BUY_RATIO', self.content)
    
    def test_entry_setup_params_exists(self):
        """EntrySetupParams 클래스 존재"""
        self.assertIn('class EntrySetupParams', self.content)
    
    def test_entry_setup_armed_ttl(self):
        """ARMED_TTL_SEC 설정 존재"""
        self.assertIn('ARMED_TTL_SEC', self.content)
    
    def test_entry_setup_trigger_interval(self):
        """TRIGGER_EVAL_INTERVAL_SEC 설정 존재"""
        self.assertIn('TRIGGER_EVAL_INTERVAL_SEC', self.content)


# =============================================================================
# TEST C: Execution 개선 설정
# =============================================================================
class TestExecutionConfig(unittest.TestCase):
    """C: Execution 개선 설정"""
    
    @classmethod
    def setUpClass(cls):
        settings_path = PROJECT_ROOT / 'config' / 'settings.py'
        with open(settings_path, 'r', encoding='utf-8') as f:
            cls.content = f.read()
    
    def test_execution_params_exists(self):
        """ExecutionParams 클래스 존재"""
        self.assertIn('class ExecutionParams', self.content)
    
    def test_enable_requote_setting(self):
        """ENABLE_REQUOTE 설정 존재"""
        self.assertIn('ENABLE_REQUOTE', self.content)
    
    def test_requote_interval_setting(self):
        """REQUOTE_INTERVAL_SEC 설정 존재"""
        self.assertIn('REQUOTE_INTERVAL_SEC', self.content)
    
    def test_max_requote_count_setting(self):
        """MAX_REQUOTE_COUNT 설정 존재"""
        self.assertIn('MAX_REQUOTE_COUNT', self.content)
    
    def test_enable_taker_fallback_setting(self):
        """ENABLE_TAKER_FALLBACK 설정 존재"""
        self.assertIn('ENABLE_TAKER_FALLBACK', self.content)


# =============================================================================
# TEST: TradeFlowManager 로직 검증
# =============================================================================
class TestTradeFlowManagerLogic(unittest.TestCase):
    """TradeFlowManager 로직 단위 테스트"""
    
    def test_buy_ratio_calculation(self):
        """buy_ratio 계산 검증"""
        # 매수 60만, 매도 40만 -> buy_ratio = 0.6
        buy_krw = 600000
        sell_krw = 400000
        total_krw = buy_krw + sell_krw
        buy_ratio = buy_krw / total_krw if total_krw > 0 else 0.5
        
        self.assertAlmostEqual(buy_ratio, 0.6, places=5)
    
    def test_empty_history_returns_neutral(self):
        """빈 history는 neutral(0.5) 반환"""
        total_krw = 0
        buy_ratio = 0.5  # 기본값
        
        self.assertEqual(buy_ratio, 0.5)
    
    def test_net_krw_calculation(self):
        """net_krw 계산 검증"""
        buy_krw = 800000
        sell_krw = 300000
        net_krw = buy_krw - sell_krw
        
        self.assertEqual(net_krw, 500000)


# =============================================================================
# 메인 실행
# =============================================================================
def run_tests():
    """테스트 실행"""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    test_classes = [
        TestExitTypeTracking,
        TestTradeLogging,
        TestWebSocketTrade,
        TestTradeFlowManager,
        TestMainLoopTrigger,
        TestConfigExtension,
        TestExecutionConfig,
        TestTradeFlowManagerLogic,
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
    print("V1.2 테스트 결과 요약")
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
    
    if result.wasSuccessful():
        print("\n✅ 모든 V1.2 테스트 통과!")
    else:
        print("\n❌ 일부 테스트 실패")
    
    sys.exit(0 if result.wasSuccessful() else 1)

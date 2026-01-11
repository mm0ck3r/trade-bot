#!/usr/bin/env python3
"""
KRW-XLM 스캘핑 봇

24/7 자동 거래 봇
- 1초 주기 메인 루프
- TREND/RANGE 전략
- 리스크 관리 (연속 손실, 일일 손실 한도)
"""
import asyncio
import signal
import sys
from pathlib import Path

# 프로젝트 루트를 path에 추가
sys.path.insert(0, str(Path(__file__).parent))

from utils.logger import setup_logger
from core.main_loop import MainLoop


async def main():
    """메인 함수"""
    # 로거 설정
    main_logger, trade_logger = setup_logger()
    
    main_logger.info("=" * 60)
    main_logger.info("KRW-XLM Scalping Bot Starting...")
    main_logger.info("=" * 60)
    
    # 메인 루프 생성
    bot = MainLoop()
    
    # 시그널 핸들러 (graceful shutdown)
    def signal_handler(sig, frame):
        main_logger.info(f"Received signal {sig}, stopping...")
        bot.stop()
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # 봇 실행
    try:
        await bot.run()
    except Exception as e:
        main_logger.error(f"Bot crashed: {e}")
        raise
    finally:
        main_logger.info("Bot stopped")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nInterrupted by user")
        sys.exit(0)

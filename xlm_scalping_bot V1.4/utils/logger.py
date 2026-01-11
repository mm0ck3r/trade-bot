"""
로깅 유틸리티

콘솔 + 파일 듀얼 로거 설정
- bot.log: 전체 로그
- trades.log: 수익률 전용 로그
"""
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime
from typing import Optional

from config.settings import (
    LOG_DIR, LOG_FILE, TRADE_LOG_FILE,
    LOG_MAX_BYTES, LOG_BACKUP_COUNT
)


class TradeLogger:
    """수익률 전용 로거"""
    
    def __init__(self, logger: logging.Logger):
        self._logger = logger
    
    def entry(
        self, 
        price: str, 
        qty: str, 
        equity: str,
        side: str = "BUY"
    ):
        self._logger.info(
            f"ENTRY | side={side} | price={price} | qty={qty} | equity={equity}"
        )
    
    def exit(
        self,
        exit_type: str,
        entry_price: str,
        exit_price: str,
        qty: str,
        pnl_krw: str,
        pnl_pct: str,
        cum_pnl: str
    ):
        self._logger.info(
            f"EXIT_{exit_type.upper()} | entry={entry_price} | exit={exit_price} | "
            f"qty={qty} | pnl={pnl_krw} KRW ({pnl_pct}%) | cum_pnl={cum_pnl}"
        )
    
    def daily_summary(
        self,
        total_trades: int,
        wins: int,
        losses: int,
        daily_pnl_krw: str,
        daily_pnl_pct: str
    ):
        self._logger.info(
            f"DAILY_SUMMARY | trades={total_trades} | wins={wins} | losses={losses} | "
            f"pnl={daily_pnl_krw} KRW ({daily_pnl_pct}%)"
        )


def setup_logger() -> tuple[logging.Logger, TradeLogger]:
    """
    듀얼 로거 설정
    
    Returns:
        (main_logger, trade_logger) 튜플
    """
    log_dir = Path(LOG_DIR)
    log_dir.mkdir(parents=True, exist_ok=True)
    
    # === 메인 로거 ===
    main_logger = logging.getLogger("xlm_bot")
    main_logger.setLevel(logging.DEBUG)
    main_logger.handlers.clear()  # 기존 핸들러 제거
    
    # 콘솔 핸들러
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_format = logging.Formatter(
        '%(asctime)s [%(levelname)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    console_handler.setFormatter(console_format)
    main_logger.addHandler(console_handler)
    
    # 파일 핸들러 (전체 로그)
    file_handler = RotatingFileHandler(
        log_dir / LOG_FILE,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding='utf-8'
    )
    file_handler.setLevel(logging.DEBUG)
    file_format = logging.Formatter(
        '%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(file_format)
    main_logger.addHandler(file_handler)
    
    # === 수익률 전용 로거 ===
    _trade_logger = logging.getLogger("trades")
    _trade_logger.setLevel(logging.INFO)
    _trade_logger.handlers.clear()
    _trade_logger.propagate = False  # 메인 로거로 전파 방지
    
    trade_handler = RotatingFileHandler(
        log_dir / TRADE_LOG_FILE,
        maxBytes=LOG_MAX_BYTES // 2,
        backupCount=LOG_BACKUP_COUNT * 2,
        encoding='utf-8'
    )
    trade_format = logging.Formatter(
        '%(asctime)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    trade_handler.setFormatter(trade_format)
    _trade_logger.addHandler(trade_handler)
    
    trade_logger = TradeLogger(_trade_logger)
    
    return main_logger, trade_logger


# 모듈 레벨에서 사용할 수 있는 기본 로거
_main_logger: Optional[logging.Logger] = None
_trade_logger: Optional[TradeLogger] = None


def get_logger() -> logging.Logger:
    """메인 로거 가져오기"""
    global _main_logger
    if _main_logger is None:
        _main_logger, _ = setup_logger()
    return _main_logger


def get_trade_logger() -> TradeLogger:
    """수익률 로거 가져오기"""
    global _trade_logger
    if _trade_logger is None:
        _, _trade_logger = setup_logger()
    return _trade_logger

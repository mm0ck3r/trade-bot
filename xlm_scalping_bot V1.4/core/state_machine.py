"""
상태 머신 정의

BOT_STATE: INIT, RUNNING, COOLDOWN, HALTED, ERROR
POSITION_STATE: FLAT, ENTRY_PENDING, LONG, EXIT_PENDING
"""
from enum import Enum, auto
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Optional
import logging

from utils.time_utils import now_utc

logger = logging.getLogger("xlm_bot")


class BotState(Enum):
    """봇 상태"""
    INIT = auto()
    RUNNING = auto()
    COOLDOWN = auto()
    HALTED = auto()
    ERROR = auto()


class PositionState(Enum):
    """포지션 상태"""
    FLAT = auto()
    ENTRY_PENDING = auto()
    LONG = auto()
    EXIT_PENDING = auto()


@dataclass
class Position:
    """포지션 정보"""
    state: PositionState = PositionState.FLAT
    
    # 진입 주문 정보
    entry_order_uuid: Optional[str] = None
    entry_order_time: Optional[datetime] = None
    entry_price: Optional[Decimal] = None  # 주문 가격
    entry_qty: Optional[Decimal] = None    # 주문 수량
    
    # 진입 체결 정보
    entry_fill_price: Optional[Decimal] = None
    entry_fill_qty: Optional[Decimal] = None
    entry_fill_time: Optional[datetime] = None
    
    # 청산 레벨
    tp_price: Optional[Decimal] = None
    sl_trigger: Optional[Decimal] = None
    time_stop_deadline: Optional[datetime] = None
    
    # TP 주문 정보
    tp_order_uuid: Optional[str] = None
    
    # 청산 주문 정보
    exit_order_uuid: Optional[str] = None
    exit_order_time: Optional[datetime] = None
    
    # V1.2: 청산 유형 추적 (버그 수정)
    pending_exit_type: Optional[str] = None  # 'TP' | 'SL' | 'TIME_STOP' | 'EMERGENCY'
    
    # V1.2: 진입 전략 모드 추적
    strategy_mode: Optional[str] = None  # 'TREND' | 'RANGE'
    
    def reset(self):
        """포지션 초기화 (FLAT 상태로)"""
        self.state = PositionState.FLAT
        self.entry_order_uuid = None
        self.entry_order_time = None
        self.entry_price = None
        self.entry_qty = None
        self.entry_fill_price = None
        self.entry_fill_qty = None
        self.entry_fill_time = None
        self.tp_price = None
        self.sl_trigger = None
        self.time_stop_deadline = None
        self.tp_order_uuid = None
        self.exit_order_uuid = None
        self.exit_order_time = None
        self.pending_exit_type = None
        self.strategy_mode = None


@dataclass
class BotContext:
    """봇 전역 상태"""
    bot_state: BotState = BotState.INIT
    position: Position = field(default_factory=Position)
    
    # 리스크 관리
    consecutive_losses: int = 0
    cooldown_until: Optional[datetime] = None
    daily_realized_pnl_pct: Decimal = Decimal("0")
    daily_start_equity: Optional[Decimal] = None
    
    # 일일 통계
    daily_trades: int = 0
    daily_wins: int = 0
    daily_losses: int = 0
    daily_pnl_krw: Decimal = Decimal("0")
    
    # 마지막 주문 시각 (rate limit 용)
    last_order_time: Optional[datetime] = None
    
    # 마지막 일일 리셋 시각
    last_daily_reset: Optional[datetime] = None
    
    # tick_size (동적으로 조회)
    tick_size: Optional[Decimal] = None
    
    def reset_daily(self, new_equity: Decimal):
        """일일 리셋"""
        self.daily_realized_pnl_pct = Decimal("0")
        self.daily_start_equity = new_equity
        self.daily_trades = 0
        self.daily_wins = 0
        self.daily_losses = 0
        self.daily_pnl_krw = Decimal("0")
        self.consecutive_losses = 0
        self.last_daily_reset = now_utc()


class StateMachine:
    """
    상태 전이 관리
    
    상태 전이 규칙은 설계 문서의 전이 표 참조
    """
    
    # BOT_STATE 전이 허용 맵
    BOT_TRANSITIONS = {
        BotState.INIT: {BotState.RUNNING, BotState.ERROR},
        BotState.RUNNING: {BotState.COOLDOWN, BotState.HALTED, BotState.ERROR},
        BotState.COOLDOWN: {BotState.RUNNING, BotState.HALTED, BotState.ERROR},
        BotState.HALTED: {BotState.RUNNING},  # 새로운 날에만
        BotState.ERROR: {BotState.HALTED},
    }
    
    # POSITION_STATE 전이 허용 맵
    POSITION_TRANSITIONS = {
        PositionState.FLAT: {PositionState.ENTRY_PENDING},
        PositionState.ENTRY_PENDING: {PositionState.LONG, PositionState.FLAT},
        PositionState.LONG: {PositionState.EXIT_PENDING, PositionState.FLAT},
        PositionState.EXIT_PENDING: {PositionState.FLAT},
    }
    
    def __init__(self, context: BotContext):
        self.ctx = context
    
    def transition_bot_state(self, new_state: BotState, reason: str = "") -> bool:
        """
        봇 상태 전이
        
        Args:
            new_state: 새로운 상태
            reason: 전이 사유
        
        Returns:
            전이 성공 여부
        """
        current = self.ctx.bot_state
        allowed = self.BOT_TRANSITIONS.get(current, set())
        
        if new_state not in allowed:
            logger.warning(
                f"Invalid bot state transition: {current.name} -> {new_state.name}"
            )
            return False
        
        old_state = current
        self.ctx.bot_state = new_state
        
        logger.info(
            f"Bot state: {old_state.name} -> {new_state.name}"
            f"{' (' + reason + ')' if reason else ''}"
        )
        
        return True
    
    def transition_position_state(self, new_state: PositionState, reason: str = "") -> bool:
        """
        포지션 상태 전이
        
        Args:
            new_state: 새로운 상태
            reason: 전이 사유
        
        Returns:
            전이 성공 여부
        """
        current = self.ctx.position.state
        allowed = self.POSITION_TRANSITIONS.get(current, set())
        
        if new_state not in allowed:
            logger.warning(
                f"Invalid position state transition: {current.name} -> {new_state.name}"
            )
            return False
        
        old_state = current
        self.ctx.position.state = new_state
        
        logger.info(
            f"Position state: {old_state.name} -> {new_state.name}"
            f"{' (' + reason + ')' if reason else ''}"
        )
        
        return True
    
    def can_trade(self) -> bool:
        """신규 진입 가능 여부"""
        return (
            self.ctx.bot_state == BotState.RUNNING and
            self.ctx.position.state == PositionState.FLAT
        )
    
    def is_running(self) -> bool:
        """봇이 RUNNING 상태인지"""
        return self.ctx.bot_state == BotState.RUNNING
    
    def has_position(self) -> bool:
        """포지션 보유 중인지"""
        return self.ctx.position.state != PositionState.FLAT
    
    def force_halt(self, reason: str = ""):
        """강제 HALTED 상태로 전환"""
        if self.ctx.bot_state != BotState.HALTED:
            self.ctx.bot_state = BotState.HALTED
            logger.warning(f"Force HALTED: {reason}")
    
    def force_error(self, reason: str = ""):
        """강제 ERROR 상태로 전환"""
        if self.ctx.bot_state != BotState.ERROR:
            self.ctx.bot_state = BotState.ERROR
            logger.error(f"Force ERROR: {reason}")

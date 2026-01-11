"""
SQLite 데이터베이스 스키마 및 Repository

테이블:
- candles_1m, candles_5m: 캔들 데이터
- indicators_1m: 지표 데이터
- orders: 주문 기록
- fills: 체결 기록
- equity_snapshots: 자산 스냅샷
- events_log: 이벤트 로그
- trades: 거래 기록 (진입-청산 쌍)
"""
import aiosqlite
import json
from datetime import datetime
from decimal import Decimal
from typing import Optional, List, Dict, Any
from pathlib import Path
import logging

from config.settings import DB_PATH
from utils.time_utils import format_iso8601, parse_upbit_datetime

logger = logging.getLogger("xlm_bot")


# 스키마 정의
SCHEMA = """
-- 1분 캔들
CREATE TABLE IF NOT EXISTS candles_1m (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market TEXT NOT NULL,
    candle_datetime_utc TEXT NOT NULL UNIQUE,
    open_price REAL NOT NULL,
    high_price REAL NOT NULL,
    low_price REAL NOT NULL,
    close_price REAL NOT NULL,
    volume REAL NOT NULL,
    trade_price REAL NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_candles_1m_datetime ON candles_1m(candle_datetime_utc);

-- 5분 캔들
CREATE TABLE IF NOT EXISTS candles_5m (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market TEXT NOT NULL,
    candle_datetime_utc TEXT NOT NULL UNIQUE,
    open_price REAL NOT NULL,
    high_price REAL NOT NULL,
    low_price REAL NOT NULL,
    close_price REAL NOT NULL,
    volume REAL NOT NULL,
    trade_price REAL NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_candles_5m_datetime ON candles_5m(candle_datetime_utc);

-- 1분 지표
CREATE TABLE IF NOT EXISTS indicators_1m (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candle_datetime_utc TEXT NOT NULL UNIQUE,
    ema9 REAL,
    ema21 REAL,
    ema21_slope_pct REAL,
    rsi REAL,
    atr REAL,
    atr_pct REAL,
    bb_upper REAL,
    bb_middle REAL,
    bb_lower REAL,
    bb_bandwidth_pct REAL,
    vwap REAL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_indicators_1m_datetime ON indicators_1m(candle_datetime_utc);

-- 주문
CREATE TABLE IF NOT EXISTS orders (
    uuid TEXT PRIMARY KEY,
    market TEXT NOT NULL,
    side TEXT NOT NULL,
    ord_type TEXT NOT NULL,
    price TEXT,
    volume TEXT NOT NULL,
    time_in_force TEXT,
    state TEXT NOT NULL,
    executed_volume TEXT,
    remaining_volume TEXT,
    order_type TEXT,  -- 'ENTRY' | 'TP' | 'SL' | 'MARKET_SELL'
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at);

-- 체결
CREATE TABLE IF NOT EXISTS fills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_uuid TEXT NOT NULL,
    price TEXT NOT NULL,
    volume TEXT NOT NULL,
    fee TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_uuid) REFERENCES orders(uuid)
);
CREATE INDEX IF NOT EXISTS idx_fills_order ON fills(order_uuid);

-- 자산 스냅샷
CREATE TABLE IF NOT EXISTS equity_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    equity_krw TEXT NOT NULL,
    krw_balance TEXT,
    xlm_balance TEXT,
    xlm_price TEXT,
    daily_pnl_pct TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_equity_timestamp ON equity_snapshots(timestamp);

-- 이벤트 로그
CREATE TABLE IF NOT EXISTS events_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    event_type TEXT NOT NULL,
    bot_state TEXT,
    position_state TEXT,
    details TEXT,  -- JSON
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events_log(timestamp);
CREATE INDEX IF NOT EXISTS idx_events_type ON events_log(event_type);

-- 거래 (진입-청산 쌍)
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_order_uuid TEXT,
    exit_order_uuid TEXT,
    market TEXT NOT NULL,
    side TEXT NOT NULL DEFAULT 'BUY',
    entry_price TEXT,
    exit_price TEXT,
    quantity TEXT,
    entry_time TEXT,
    exit_time TEXT,
    exit_type TEXT,  -- 'TP' | 'SL' | 'TIME_STOP' | 'EMERGENCY'
    pnl_krw TEXT,
    pnl_pct TEXT,
    fee_total TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_trades_entry_time ON trades(entry_time);
CREATE INDEX IF NOT EXISTS idx_trades_exit_type ON trades(exit_type);
"""


class Database:
    """비동기 SQLite 데이터베이스"""
    
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = Path(db_path)
        self._conn: Optional[aiosqlite.Connection] = None
    
    async def connect(self) -> None:
        """데이터베이스 연결"""
        # 디렉토리 생성
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        
        self._conn = await aiosqlite.connect(str(self.db_path))
        self._conn.row_factory = aiosqlite.Row
        
        # 스키마 생성
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()
        
        logger.info(f"Database connected: {self.db_path}")
    
    async def close(self) -> None:
        """연결 종료"""
        if self._conn:
            await self._conn.close()
            self._conn = None
            logger.info("Database closed")
    
    async def execute(self, sql: str, params: tuple = ()) -> None:
        """SQL 실행"""
        async with self._conn.execute(sql, params):
            await self._conn.commit()
    
    async def fetch_one(self, sql: str, params: tuple = ()) -> Optional[Dict]:
        """단일 행 조회"""
        async with self._conn.execute(sql, params) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None
    
    async def fetch_all(self, sql: str, params: tuple = ()) -> List[Dict]:
        """여러 행 조회"""
        async with self._conn.execute(sql, params) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]
    
    # =========================================================================
    # 캔들 Repository
    # =========================================================================
    
    async def save_candle_1m(
        self,
        market: str,
        candle_datetime_utc: str,
        open_price: float,
        high_price: float,
        low_price: float,
        close_price: float,
        volume: float,
        trade_price: float
    ) -> None:
        """1분 캔들 저장 (upsert)"""
        sql = """
            INSERT INTO candles_1m 
            (market, candle_datetime_utc, open_price, high_price, low_price, 
             close_price, volume, trade_price)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(candle_datetime_utc) DO UPDATE SET
                high_price = excluded.high_price,
                low_price = excluded.low_price,
                close_price = excluded.close_price,
                volume = excluded.volume,
                trade_price = excluded.trade_price
        """
        await self.execute(sql, (
            market, candle_datetime_utc, open_price, high_price, 
            low_price, close_price, volume, trade_price
        ))
    
    # =========================================================================
    # 지표 Repository
    # =========================================================================
    
    async def save_indicators_1m(
        self,
        candle_datetime_utc: str,
        ema9: float,
        ema21: float,
        ema21_slope_pct: float,
        rsi: float,
        atr: float,
        atr_pct: float,
        bb_upper: float,
        bb_middle: float,
        bb_lower: float,
        bb_bandwidth_pct: float,
        vwap: float
    ) -> None:
        """1분 지표 저장 (upsert)"""
        sql = """
            INSERT INTO indicators_1m 
            (candle_datetime_utc, ema9, ema21, ema21_slope_pct, rsi, atr, atr_pct,
             bb_upper, bb_middle, bb_lower, bb_bandwidth_pct, vwap)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(candle_datetime_utc) DO UPDATE SET
                ema9 = excluded.ema9,
                ema21 = excluded.ema21,
                ema21_slope_pct = excluded.ema21_slope_pct,
                rsi = excluded.rsi,
                atr = excluded.atr,
                atr_pct = excluded.atr_pct,
                bb_upper = excluded.bb_upper,
                bb_middle = excluded.bb_middle,
                bb_lower = excluded.bb_lower,
                bb_bandwidth_pct = excluded.bb_bandwidth_pct,
                vwap = excluded.vwap
        """
        await self.execute(sql, (
            candle_datetime_utc, ema9, ema21, ema21_slope_pct, rsi, atr, atr_pct,
            bb_upper, bb_middle, bb_lower, bb_bandwidth_pct, vwap
        ))
    
    # =========================================================================
    # 주문 Repository
    # =========================================================================
    
    async def save_order(
        self,
        uuid: str,
        market: str,
        side: str,
        ord_type: str,
        price: Optional[str],
        volume: str,
        time_in_force: Optional[str],
        state: str,
        executed_volume: Optional[str] = None,
        remaining_volume: Optional[str] = None,
        order_type: Optional[str] = None
    ) -> None:
        """주문 저장/업데이트"""
        sql = """
            INSERT INTO orders 
            (uuid, market, side, ord_type, price, volume, time_in_force, state,
             executed_volume, remaining_volume, order_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(uuid) DO UPDATE SET
                state = excluded.state,
                executed_volume = excluded.executed_volume,
                remaining_volume = excluded.remaining_volume,
                updated_at = CURRENT_TIMESTAMP
        """
        await self.execute(sql, (
            uuid, market, side, ord_type, price, volume, time_in_force, state,
            executed_volume, remaining_volume, order_type
        ))
    
    # =========================================================================
    # 이벤트 로그 Repository
    # =========================================================================
    
    async def log_event(
        self,
        event_type: str,
        bot_state: Optional[str] = None,
        position_state: Optional[str] = None,
        details: Optional[Dict] = None
    ) -> None:
        """이벤트 로그 저장"""
        sql = """
            INSERT INTO events_log (timestamp, event_type, bot_state, position_state, details)
            VALUES (?, ?, ?, ?, ?)
        """
        await self.execute(sql, (
            format_iso8601(datetime.utcnow()),
            event_type,
            bot_state,
            position_state,
            json.dumps(details) if details else None
        ))
    
    # =========================================================================
    # 거래 Repository
    # =========================================================================
    
    async def save_trade(
        self,
        entry_order_uuid: str,
        exit_order_uuid: Optional[str],
        market: str,
        entry_price: str,
        exit_price: Optional[str],
        quantity: str,
        entry_time: str,
        exit_time: Optional[str],
        exit_type: Optional[str],
        pnl_krw: Optional[str],
        pnl_pct: Optional[str],
        fee_total: Optional[str]
    ) -> int:
        """거래 저장"""
        sql = """
            INSERT INTO trades 
            (entry_order_uuid, exit_order_uuid, market, entry_price, exit_price,
             quantity, entry_time, exit_time, exit_type, pnl_krw, pnl_pct, fee_total)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        async with self._conn.execute(sql, (
            entry_order_uuid, exit_order_uuid, market, entry_price, exit_price,
            quantity, entry_time, exit_time, exit_type, pnl_krw, pnl_pct, fee_total
        )) as cursor:
            await self._conn.commit()
            return cursor.lastrowid
    
    async def get_daily_stats(self, date_kst: str) -> Dict:
        """일일 통계 조회"""
        sql = """
            SELECT 
                COUNT(*) as total_trades,
                SUM(CASE WHEN CAST(pnl_krw AS REAL) > 0 THEN 1 ELSE 0 END) as wins,
                SUM(CASE WHEN CAST(pnl_krw AS REAL) < 0 THEN 1 ELSE 0 END) as losses,
                SUM(CAST(pnl_krw AS REAL)) as total_pnl_krw
            FROM trades
            WHERE DATE(entry_time) = ?
        """
        result = await self.fetch_one(sql, (date_kst,))
        return result or {
            'total_trades': 0, 'wins': 0, 'losses': 0, 'total_pnl_krw': 0
        }
    
    # =========================================================================
    # 자산 스냅샷 Repository
    # =========================================================================
    
    async def save_equity_snapshot(
        self,
        equity_krw: str,
        krw_balance: Optional[str] = None,
        xlm_balance: Optional[str] = None,
        xlm_price: Optional[str] = None,
        daily_pnl_pct: Optional[str] = None
    ) -> None:
        """자산 스냅샷 저장"""
        sql = """
            INSERT INTO equity_snapshots 
            (timestamp, equity_krw, krw_balance, xlm_balance, xlm_price, daily_pnl_pct)
            VALUES (?, ?, ?, ?, ?, ?)
        """
        await self.execute(sql, (
            format_iso8601(datetime.utcnow()),
            equity_krw, krw_balance, xlm_balance, xlm_price, daily_pnl_pct
        ))

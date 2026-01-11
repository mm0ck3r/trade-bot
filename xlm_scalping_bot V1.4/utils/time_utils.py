"""
시간 유틸리티

KST/UTC 변환, 일일 리셋 체크 등
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

# 한국 시간대 (UTC+9)
KST = timezone(timedelta(hours=9))
UTC = timezone.utc


def now_utc() -> datetime:
    """현재 UTC 시각"""
    return datetime.now(UTC)


def now_kst() -> datetime:
    """현재 KST 시각"""
    return datetime.now(KST)


def utc_to_kst(dt: datetime) -> datetime:
    """UTC -> KST 변환"""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(KST)


def kst_to_utc(dt: datetime) -> datetime:
    """KST -> UTC 변환"""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(UTC)


def timestamp_ms_to_datetime(ts_ms: int) -> datetime:
    """밀리초 타임스탬프 -> datetime (UTC)"""
    return datetime.fromtimestamp(ts_ms / 1000, tz=UTC)


def datetime_to_timestamp_ms(dt: datetime) -> int:
    """datetime -> 밀리초 타임스탬프"""
    return int(dt.timestamp() * 1000)


def is_new_day_kst(last_check: Optional[datetime], current: Optional[datetime] = None) -> bool:
    """
    KST 기준 새로운 날인지 확인
    
    Args:
        last_check: 마지막 체크 시각 (KST)
        current: 현재 시각 (None이면 now_kst() 사용)
    
    Returns:
        새로운 날이면 True
    """
    if last_check is None:
        return True
    
    if current is None:
        current = now_kst()
    
    # KST 기준 날짜 비교
    last_kst = utc_to_kst(last_check) if last_check.tzinfo == UTC else last_check
    curr_kst = utc_to_kst(current) if current.tzinfo == UTC else current
    
    return last_kst.date() < curr_kst.date()


def get_kst_midnight(dt: Optional[datetime] = None) -> datetime:
    """
    주어진 날짜의 KST 자정 시각 반환
    
    Args:
        dt: 기준 datetime (None이면 오늘)
    
    Returns:
        해당 날짜의 KST 00:00:00
    """
    if dt is None:
        dt = now_kst()
    
    kst_dt = utc_to_kst(dt) if dt.tzinfo == UTC else dt
    return kst_dt.replace(hour=0, minute=0, second=0, microsecond=0)


def seconds_since(dt: datetime) -> float:
    """주어진 시각으로부터 경과한 초"""
    return (now_utc() - dt).total_seconds()


def parse_upbit_datetime(dt_str: str) -> datetime:
    """
    Upbit API 날짜 문자열 파싱
    
    형식: "2025-01-04T12:30:45" 또는 "2025-01-04T12:30:45+09:00"
    """
    # +09:00 형식이 있으면 그대로 파싱
    if '+' in dt_str or 'Z' in dt_str:
        return datetime.fromisoformat(dt_str.replace('Z', '+00:00'))
    
    # 없으면 UTC로 가정
    return datetime.fromisoformat(dt_str).replace(tzinfo=UTC)


def format_iso8601(dt: datetime) -> str:
    """datetime을 ISO 8601 형식 문자열로 변환"""
    return dt.strftime('%Y-%m-%dT%H:%M:%S')

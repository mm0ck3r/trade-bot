"""
Tick 유틸리티

호가 단위(tick_size) 기반 가격 반올림/내림 함수
"""
from decimal import Decimal, ROUND_DOWN, ROUND_UP
from typing import Union


def round_down_to_tick(price: Union[Decimal, float, str], tick_size: Union[Decimal, float, str]) -> Decimal:
    """
    가격을 tick 단위로 내림
    
    Args:
        price: 원래 가격
        tick_size: 호가 단위
    
    Returns:
        tick 단위로 내림된 가격
        
    Example:
        >>> round_down_to_tick(485.7, 0.1)
        Decimal('485.7')
        >>> round_down_to_tick(485.75, 0.1)
        Decimal('485.7')
    """
    price = Decimal(str(price))
    tick_size = Decimal(str(tick_size))
    
    return (price // tick_size) * tick_size


def round_up_to_tick(price: Union[Decimal, float, str], tick_size: Union[Decimal, float, str]) -> Decimal:
    """
    가격을 tick 단위로 올림
    
    Args:
        price: 원래 가격
        tick_size: 호가 단위
    
    Returns:
        tick 단위로 올림된 가격
    """
    price = Decimal(str(price))
    tick_size = Decimal(str(tick_size))
    
    remainder = price % tick_size
    if remainder == 0:
        return price
    return price + (tick_size - remainder)


def calculate_spread_ticks(
    best_ask: Union[Decimal, float, str],
    best_bid: Union[Decimal, float, str],
    tick_size: Union[Decimal, float, str]
) -> int:
    """
    스프레드를 tick 개수로 계산
    
    Args:
        best_ask: 최우선 매도호가
        best_bid: 최우선 매수호가
        tick_size: 호가 단위
    
    Returns:
        스프레드 tick 개수
    """
    best_ask = Decimal(str(best_ask))
    best_bid = Decimal(str(best_bid))
    tick_size = Decimal(str(tick_size))
    
    spread = best_ask - best_bid
    return int(spread / tick_size)


def add_ticks(price: Union[Decimal, float, str], ticks: int, tick_size: Union[Decimal, float, str]) -> Decimal:
    """
    가격에 tick 개수만큼 더하기
    
    Args:
        price: 원래 가격
        ticks: 더할 tick 개수 (음수면 빼기)
        tick_size: 호가 단위
    
    Returns:
        조정된 가격
    """
    price = Decimal(str(price))
    tick_size = Decimal(str(tick_size))
    
    return price + (tick_size * ticks)


def validate_price(price: Union[Decimal, float, str], tick_size: Union[Decimal, float, str]) -> bool:
    """
    가격이 tick 단위에 맞는지 검증
    
    Args:
        price: 검증할 가격
        tick_size: 호가 단위
    
    Returns:
        유효 여부
    """
    price = Decimal(str(price))
    tick_size = Decimal(str(tick_size))
    
    return (price % tick_size) == 0

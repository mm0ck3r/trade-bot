"""
Rate Limit 관리

Upbit Rate Limit 정책:
- 주문 API: 초당 8회 (계정 단위) - 명세 기준 1초에 1회로 제한
- 주문 외 API: 초당 30회 (IP 단위)
- Remaining-Req 헤더로 잔여 요청 수 확인
"""
import time
import asyncio
import re
from threading import Lock
from dataclasses import dataclass, field
from typing import Dict, Optional
import logging

from config.settings import ORDER_MIN_INTERVAL_SEC

logger = logging.getLogger("xlm_bot")


@dataclass
class RateLimitGroup:
    """Rate Limit 그룹별 상태"""
    group: str
    remaining_sec: int = 30
    last_update: float = field(default_factory=time.time)


class RateLimiter:
    """
    Rate Limit 관리자
    
    주요 기능:
    - Remaining-Req 헤더 파싱 및 추적
    - 주문 API는 1초에 1회로 강제 제한 (명세 요구사항)
    - 요청 전 대기 처리
    """
    
    # 응답 헤더 파싱 정규식
    # 형식: "group=default; min=1800; sec=29"
    HEADER_PATTERN = re.compile(
        r'group=(\w+);\s*min=(\d+);\s*sec=(\d+)'
    )
    
    def __init__(self):
        self._groups: Dict[str, RateLimitGroup] = {}
        self._last_order_time: float = 0
        self._lock = Lock()
    
    def update_from_header(self, header: Optional[str]) -> None:
        """
        Remaining-Req 헤더 파싱 및 상태 업데이트
        
        Args:
            header: "group=default; min=1800; sec=29" 형식
        """
        if not header:
            return
        
        match = self.HEADER_PATTERN.search(header)
        if not match:
            logger.debug(f"Could not parse Remaining-Req header: {header}")
            return
        
        group = match.group(1)
        # min은 deprecated, sec만 사용
        sec = int(match.group(3))
        
        with self._lock:
            self._groups[group] = RateLimitGroup(
                group=group,
                remaining_sec=sec,
                last_update=time.time()
            )
        
        if sec <= 5:
            logger.warning(f"Rate limit low for group '{group}': {sec} remaining")
    
    def can_request(self, group: str = 'default') -> bool:
        """
        현재 요청 가능 여부
        
        Args:
            group: Rate Limit 그룹
        
        Returns:
            요청 가능하면 True
        """
        with self._lock:
            if group not in self._groups:
                return True
            
            rl = self._groups[group]
            
            # 마지막 업데이트 후 1초 이상 지났으면 리셋된 것으로 간주
            if time.time() - rl.last_update > 1.0:
                return True
            
            return rl.remaining_sec > 0
    
    def wait_if_needed(self, group: str = 'default') -> float:
        """
        필요시 대기 시간 반환
        
        Returns:
            대기할 시간 (초). 대기 불필요시 0
        """
        with self._lock:
            if group not in self._groups:
                return 0
            
            rl = self._groups[group]
            elapsed = time.time() - rl.last_update
            
            if elapsed >= 1.0:
                return 0
            
            if rl.remaining_sec <= 0:
                return 1.0 - elapsed
            
            return 0
    
    async def wait_for_rate_limit(self, group: str = 'default') -> None:
        """Rate limit을 위해 비동기 대기"""
        wait_time = self.wait_if_needed(group)
        if wait_time > 0:
            logger.debug(f"Waiting {wait_time:.2f}s for rate limit (group: {group})")
            await asyncio.sleep(wait_time)
    
    def mark_order_sent(self) -> None:
        """주문 전송 시각 기록"""
        with self._lock:
            self._last_order_time = time.time()
    
    def can_send_order(self) -> bool:
        """
        주문 전송 가능 여부 (1초 제한)
        
        명세 요구사항: 주문은 1초에 1회 이하로 제한
        """
        with self._lock:
            return (time.time() - self._last_order_time) >= ORDER_MIN_INTERVAL_SEC
    
    def time_until_next_order(self) -> float:
        """다음 주문까지 대기 시간"""
        with self._lock:
            elapsed = time.time() - self._last_order_time
            remaining = ORDER_MIN_INTERVAL_SEC - elapsed
            return max(0, remaining)
    
    async def wait_for_order_slot(self) -> None:
        """주문 가능할 때까지 비동기 대기"""
        wait_time = self.time_until_next_order()
        if wait_time > 0:
            logger.debug(f"Waiting {wait_time:.2f}s for order slot")
            await asyncio.sleep(wait_time)
    
    def get_status(self) -> Dict[str, Dict]:
        """현재 rate limit 상태 조회"""
        with self._lock:
            return {
                group: {
                    'remaining': rl.remaining_sec,
                    'age': time.time() - rl.last_update
                }
                for group, rl in self._groups.items()
            }

"""Config package"""
from .settings import *

# secrets.py가 있으면 로드, 없으면 환경변수에서 읽기
try:
    from .secrets import UPBIT_ACCESS_KEY, UPBIT_SECRET_KEY
except ImportError:
    import os
    UPBIT_ACCESS_KEY = os.environ.get("UPBIT_ACCESS_KEY", "")
    UPBIT_SECRET_KEY = os.environ.get("UPBIT_SECRET_KEY", "")

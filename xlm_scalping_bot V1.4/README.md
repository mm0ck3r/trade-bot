# KRW-XLM Scalping Bot

Upbit 거래소의 KRW-XLM 마켓에서 24/7 자동 스캘핑을 수행하는 트레이딩 봇입니다.

## 주요 기능

- **1초 주기 메인 루프**: 실시간 시장 데이터 분석
- **이중 전략**: TREND (추세장), RANGE (횡보장) 모드 자동 전환
- **리스크 관리**: 연속 손실 쿨다운, 일일 손실 한도, 포지션 사이징
- **자동 청산**: TP (목표가), SL (손절가), 시간 기반 청산

## 기술적 지표 (고정)

| 지표 | 설정 |
|------|------|
| EMA | 9, 21 |
| RSI | 14 (Wilder) |
| ATR | 14 (Wilder) |
| Bollinger Bands | 20, 2.0 |
| VWAP | 60 (1분 캔들) |

## 설치

```bash
# 저장소 클론
git clone <repository_url>
cd xlm_scalping_bot

# 가상환경 생성
python3 -m venv venv
source venv/bin/activate

# 의존성 설치
pip install -r requirements.txt

# 설정
cp config/secrets.py.example config/secrets.py
# secrets.py에 Upbit API 키 입력
```

## 실행

### 직접 실행
```bash
python main.py
```

### systemd 서비스
```bash
# 서비스 파일 복사
sudo cp systemd/xlm-scalping-bot.service /etc/systemd/system/

# 서비스 활성화 및 시작
sudo systemctl daemon-reload
sudo systemctl enable xlm-scalping-bot
sudo systemctl start xlm-scalping-bot

# 상태 확인
sudo systemctl status xlm-scalping-bot

# 로그 확인
journalctl -u xlm-scalping-bot -f
```

## 프로젝트 구조

```
xlm_scalping_bot/
├── config/
│   ├── settings.py      # 고정 파라미터 (변경 금지)
│   └── secrets.py       # API 키 (git 제외)
├── core/
│   ├── state_machine.py # 봇/포지션 상태 관리
│   ├── execution_manager.py # 주문 실행
│   └── main_loop.py     # 메인 루프
├── api/
│   ├── upbit_rest.py    # REST API 클라이언트
│   ├── upbit_ws.py      # WebSocket 클라이언트
│   └── rate_limiter.py  # Rate Limit 관리
├── data/
│   ├── candle_manager.py    # 캔들 데이터 버퍼
│   ├── orderbook_manager.py # 호가 데이터 버퍼
│   └── indicator_calc.py    # 기술적 지표 계산
├── strategy/
│   ├── filters.py       # 진입 필터
│   ├── regime.py        # 시장 상태 분류
│   ├── entry_signal.py  # 진입 신호 생성
│   └── exit_signal.py   # 청산 신호 생성
├── db/
│   └── database.py      # SQLite 데이터베이스
├── utils/
│   ├── logger.py        # 로깅 설정
│   ├── tick_utils.py    # 호가 단위 유틸
│   └── time_utils.py    # 시간 유틸
├── logs/                # 로그 파일
├── main.py              # 진입점
└── requirements.txt     # 의존성
```

## 상태 머신

### BOT_STATE
- `INIT` → `RUNNING`: 초기화 완료
- `RUNNING` → `COOLDOWN`: 3회 연속 손실
- `RUNNING` → `HALTED`: 일일 -2% 손실
- `COOLDOWN` → `RUNNING`: 30분 경과
- `HALTED` → `RUNNING`: KST 00:00 자동 재개

### POSITION_STATE
- `FLAT` → `ENTRY_PENDING`: 진입 신호 발생
- `ENTRY_PENDING` → `LONG`: 체결 완료
- `LONG` → `EXIT_PENDING`: SL/TimeStop 트리거
- `LONG` → `FLAT`: TP 체결
- `EXIT_PENDING` → `FLAT`: 청산 완료

## 주의사항

⚠️ **이 봇은 실제 자금으로 거래합니다. 반드시 충분한 테스트 후 사용하세요.**

- `config/settings.py`의 값은 계약(contract)이므로 절대 변경하지 마세요.
- 봇을 중지하면 열린 포지션은 자동으로 시장가 청산됩니다.
- API 키는 반드시 안전하게 관리하세요.

## 라이선스

Private - All Rights Reserved

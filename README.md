# PiHID

라즈베리파이 USB HID(마우스 `/dev/hidg0` + 키보드 `/dev/hidg1`) 독립 펌웨어 및 배포 저장소입니다.  
PC 클라이언트는 목표 좌표·입력 명령만 전송하고, 파이는 검증된 USB HID 송출·해제·안전 제한을 독립적으로 담당합니다.

## 디렉터리 구조

```text
PiHID/
├── firmware/                  # 실제 파이 /opt/ma-hid-mouse 에 배포되는 실행 파일
│   ├── setup_mouse.py         # USB 마우스 기본 가젯 구성
│   ├── setup_input.py         # USB 마우스 + 키보드 복합 가젯 구성
│   ├── wa_keyboard.py         # /dev/hidg1 키보드 장치 관리
│   ├── mouse.py               # 마우스 리포트 유틸리티 (키보드 공존 패치 반영)
│   ├── relay_mouse.py         # 물리 5버튼 마우스 패스스루 릴레이
│   ├── hid_protocol.py        # v2~v5 명령·범위 검증 규격
│   ├── hid_session.py         # 세션 임대(1초/8초/128개)·해제·시그널 보호
│   ├── ssh_bridge.py          # 제한 SSH 강제 명령 진입점
│   └── test_reports.py        # HID 리포트 검증 도구
├── systemd/                   # 파이 systemd 유닛·drop-in 원본
├── scripts/
│   ├── deploy.py              # root 권한·문법 검증·잠금·자동 백업·롤백 배포기
│   └── update.sh              # 파이 내부 1줄 갱신 래퍼 (git pull → deploy --bridge-only)
├── tests/                     # 독립 단위 테스트 (pytest)
└── docs/
    └── PROTOCOL.md            # USB HID SSH 프로토콜 규격서
```

## 파이 배포 구조 (안전 분리)

실행 디렉터리(`/opt/ma-hid-mouse`, root 전용)에서 직접 `git pull` 하지 않고, **Git 수신 폴더(`~/pi-hid`)**와 **실행 폴더(`/opt/ma-hid-mouse`)**를 분리합니다.

1. 파이에서 이 공개 저장소를 `~/pi-hid`에 클론합니다(인증 키 불필요):
   ```sh
   git clone https://github.com/ure8562/PiHID.git ~/pi-hid
   ```
2. 브리지 코드 갱신 시(USB HID 재연결 없음):
   ```sh
   ~/pi-hid/scripts/update.sh
   ```
   - `git pull --ff-only`로 최신 `main`을 받고,
   - `sudo python3 ~/pi-hid/scripts/deploy.py --bridge-only`가 `/run/ma-hid-mouse.lock` 배타 잠금 → 문법 검사 → `/var/backups/weeklyauto-hid/<UTC시각>` 백업 → 교체를 수행합니다.
   - 실패 시 기존 백업으로 자동 롤백(신규 추가 파일은 `unlink`)합니다.
3. 수동 롤백:
   ```sh
   sudo python3 ~/pi-hid/scripts/deploy.py --rollback /var/backups/weeklyauto-hid/<타임스탬프>
   ```

## 테스트

```powershell
pytest tests/
```

*(단위 테스트는 장치·서비스를 모의 객체로 검증하며, 실제 라즈베리파이 배포·USB 실기 검증과는 구분합니다.)*

## 보안 원칙

- 공개 저장소이므로 IP 주소, 계정 정보, 비밀번호, SSH 개인키, 런타임 로그는 절대 커밋하지 않습니다.
- 라즈베리파이에는 GitHub 쓰기 자격 증명을 두지 않으며, 공개 HTTPS로 읽기 전용 `git pull`만 수행합니다(비공개 전환 시에도 읽기 전용 Deploy Key만 사용).

# PiHID 프로토콜 규격

PC 클라이언트는 제한된 SSH 강제 명령(`authorized_keys`)으로만 파이 브리지(`ssh_bridge.py`)와 통신합니다. 임의 셸 명령 실행은 허용하지 않습니다.

## 1. 지원 SSH 명령

| 명령 | HID 잠금/전송 | 용도 |
|---|---|---|
| `ma-hid-caps-v5` | 없음 (읽기 전용) | 브리지 기능 확인 (`CAPS input-v5 state-move`) |
| `ma-hid-ready-v5` | 없음 (준비 확인) | `READY input-v5` → `CANCEL`로 연결·권한만 확인 |
| `ma-hid-input-v5` | 공유 잠금 사용 | 일반 UI 입력 + 전투 상태 보고 통합 세션 |
| `ma-hid-ready-v2`~`v4`, `ma-hid-input-v2`~`v4`, `ma-hid-click`, `ma-hid-key esc` | 호환용 유지 | 기존 클라이언트 호환 |

## 2. 안전 제한 (v5 세션)

- **무응답 보호**: 1초 동안 보고가 없으면 세션 임대 만료 → 두 HID 장치(`/dev/hidg0`, `/dev/hidg1`) 즉시 해제
- **입력 구간 한도**: 최대 **8초 / 128개 보고** (클라이언트는 6.5초 또는 120개 전에 `{"op":"cycle"}` 전송 → `OK cycle-v5` 확인 후 새 구간 시작)
- **오류·단절·시그널 보호**: EOF, 통신 끊김, `SIGTERM`/`SIGINT`, 검증 오류 시 두 HID 장치 해제 시도
- **정상 해제 판정**: `{"op":"end"}` 후 `OK input-v5` 수신 및 SSH 정상 종료 코드 `0`
- **재전송 금지**: ACK 유실·통신 오류 시 클라이언트는 동일 입력을 자동 재전송하지 않음

## 3. 예정 확장 (1차: 파이 독립형 `glide`)

- `ma-hid-caps-v5` 응답에 `glide` 토큰(및 배포 버전/해시) 추가 예정
- `{"op":"glide","dx":420,"dy":-180,"duration_ms":240}`
  - `dx`, `dy`: `int`(`bool` 제외), `-4096 ~ +4096`, `(0, 0)` 거부
  - `duration_ms`: `int`(`bool` 제외), `40 ~ 450` ms
  - 독립 모듈 `firmware/human_move.py`가 3차 베지어 + 비대칭 가감속 스텝을 125~166Hz로 송출
  - 스텝 대기 중 `select(stdin)` EOF/시그널 감지 즉시 중단 및 해제, `buttons = 0` 고정, 총 이동량 100% 보존

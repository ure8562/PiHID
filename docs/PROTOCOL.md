# PiHID 프로토콜 규격

PC 클라이언트는 제한된 SSH 강제 명령(`authorized_keys`)으로만 파이 브리지(`ssh_bridge.py`)와 통신합니다. 임의 셸 명령 실행은 허용하지 않습니다.

## 1. 지원 SSH 명령

| 명령 | HID 잠금/전송 | 용도 |
|---|---|---|
| `ma-hid-caps-v5` | 없음 (읽기 전용) | 브리지 기능·배포 해시 확인 (`CAPS input-v5 state-move glide rev=<8자리>`) |
| `ma-hid-ready-v5` | 없음 (준비 확인) | `READY input-v5` → `CANCEL`로 연결·권한만 확인 |
| `ma-hid-input-v5` | 공유 잠금 사용 | 일반 UI 입력 + 전투 상태 보고 통합 세션 |
| `ma-hid-ready-v2`~`v4`, `ma-hid-input-v2`~`v4`, `ma-hid-click`, `ma-hid-key esc` | 호환용 유지 | 기존 클라이언트 호환 |

## 2. 안전 제한 (v5 세션)

- **무응답 보호**: 1초 동안 보고가 없으면 세션 임대 만료 → 두 HID 장치(`/dev/hidg0`, `/dev/hidg1`) 즉시 해제
- **입력 구간 한도**: 최대 **8초 / 128개 보고** (클라이언트는 6.5초 또는 120개 전에 `{"op":"cycle"}` 전송 → `OK cycle-v5` 확인 후 새 구간 시작)
- **오류·단절·시그널 보호**: EOF, 통신 끊김, `SIGTERM`/`SIGINT`, 검증 오류 시 두 HID 장치 해제 시도
- **정상 해제 판정**: `{"op":"end"}` 후 `OK input-v5` 수신 및 SSH 정상 종료 코드 `0`
- **재전송 금지**: ACK 유실·통신 오류 시 클라이언트는 동일 입력을 자동 재전송하지 않음

## 3. 파이 독립형 `glide` 커서 이동 (1차 구현 완료)

- `ma-hid-caps-v5` 응답: `CAPS input-v5 state-move glide rev=<8자리 sha256>`
  - `rev=`는 브리지 4파일(`hid_protocol.py`, `hid_session.py`, `human_move.py`, `ssh_bridge.py`)의 LF 기준 결정론적 해시 앞 8자리(HID 장치·잠금 미접촉)
- 요청 JSON (정확히 4키만 허용, `ACK glide` 1회 응답):
  ```json
  {"op":"glide","dx":420,"dy":-180,"duration_ms":240}
  ```
- 안전 제한:
  - `dx`, `dy`: `int`(`bool` 제외), `-4096 ~ +4096`, `(0, 0)` 거부
  - `duration_ms`: `int`(`bool` 제외), `40 ~ 450` ms
  - 세션 남은 기한(`deadline - now`)이 `duration_ms / 1000 + 0.1`초 미만이면 실행 전 거부(`TimeoutError`)
  - 독립 모듈 `firmware/human_move.py`(표준 라이브러리 전용)가 3차 베지어(40px 초과 법선 5~14%, 최대 ±80px; 40px 이하 직선화) + 비대칭 가감속(35% 가속 / 65% 감속) 스텝을 125~166Hz로 생성
  - 모든 패킷 `buttons = 0`, `dx/dy ∈ [-127, 127]`, 총합 `(dx, dy)` 100% 보존, 스텝 대기 중 `select(stdin)` EOF/데이터·시그널 감지 즉시 중단 후 두 HID 해제

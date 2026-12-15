# 181. 출결 설정 칸 정리·시각 계산 (AT-6)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` T36·T37·T39·T44·**T45**
- 계획: `docs/implement_plans/attendance_backend.md` §3.2·§4.1, AT-6
- 이전 기록: [180](180_attendance_judgement.md) (AT-5b 판정 모듈은 이 PR에서 지움)

## 배경
출결 관리를 HRD-Net 기준으로 다시 설계(T35~T44)하면서 기수 출결 설정의 뜻과 칸이 바뀌었다. 입실·퇴실 시간은 정규 일정 시작·종료가 되고, 하루 휴식 총량은 규정으로 계산하며, 확인/조치 구분과 재입실 유예는 없어졌다. 이 PR은 설정 칸을 새 설계에 맞추고, 이후 PR(HRD 조회·판정·1분 작업)이 쓸 시각 계산을 `schedule.py`에 만든다.

## 구현 내용
### 설정 칸 (`attendance_settings`, 마이그레이션 57)
- 지움: `daily_break_limit_minutes`, `admin_basis`, `reentry_wait_minutes`와 CHECK `check_attendance_admin_basis`·`check_attendance_break_limits`. `AdminBasis` enum과 DBML `AttendanceAdminBasis`도 지움.
- 더함: `checkout_deadline_minutes`(종료 뒤 분, 기본 60).
- 새 CHECK:
  - `check_attendance_break_limit`: 1회 휴식 제한 10~30분.
  - `check_attendance_checkout_deadline`: 마감 ≥ 0, 종료 + 마감 ≤ 24:00.
- 기본값: 일정 10:00~18:50(`entry_minute` 600, `exit_minute` 1130), 점심 11:50~12:50, ZEP 미입실 유예 10분, 1회 휴식 제한 20분.
- 도메인 `domain/settings.py`·모델·리포지토리·설정 API(`settings_router.py`)가 같은 칸과 검증을 쓴다. API 설명은 '정규 일정 시작·종료', 'ZEP 미입실 유예', '퇴실 마감(종료 후)', '1회 휴식 제한'.
- 변경 이력(`application/history.py`) 이름표를 새 뜻으로 바꿨다. 지운 칸의 이름표는 남겨 예전 감사 로그가 그대로 읽힌다.

### 시각 계산 (`domain/schedule.py`)
`DaySchedule`(하루 일정, KST 자정부터 분)이 계산한다.

| 값·함수 | 뜻 |
| --- | --- |
| `watch_start` | 감시 시작 = 시작 − 1시간(자정보다 이르면 자정, T36) |
| `late_entry_from` | 지각 입실이 시작되는 시각 = 시작 + 11분(그 전까지 정상) |
| `late_cutoff` | 지각 처리 마감. 종료에서 거꾸로 소정훈련시간의 절반을 세고, 딱 맞은 곳 바로 앞이 점심이면 점심 시작으로 당김(T45 ⑤) |
| `normal_checkout_from` | 정상 퇴실이 시작되는 시각 = 종료 − 10분 |
| `zep_grace_deadline` | ZEP 미입실 유예 끝 = 시작 + 유예 |
| `checkout_deadline` | 퇴실 마감 = 종료 + 마감 분 |
| `training_time` | 소정훈련시간(시작 ~ 종료 − 점심) |
| `segments`·`in_window`·`counted`·`reach` | 휴식 구간(점심 제외) 조각·포함 여부·구간 안 시간·제한 도달 시각 (AT-5a 그대로) |
| `remaining_after(t)` | t 이후 남은 훈련시간 |
| `is_late_entry(t)` | 입실 시각이 지각인지 |
| `daily_break_allowance(entered_at)` | 하루 휴식 총량. 정상 입실(또는 모름)은 소정훈련시간을 시간 단위 반올림 × 10분, 지각 입실은 입실 완료 뒤 남은 훈련시간 버림 × 10분 (T39·T45) |

AT-5b의 `reentry_deadline`(재입실 대기)은 지웠다(T39).

### 지운 모듈
AT-5b의 `domain/state.py`·`domain/judgement.py`와 그 단위 테스트를 지웠다. 판정은 AT-9에서 새 규칙으로 다시 만든다(T45 ⑥). `messages.py`(DM 문구 치환)는 남긴다. DM 문구 구분은 알림 PR(AT-13)에서 다시 정한다(T37).

## 주요 결정 (사용자 결정, T45)
- 기본 일정은 10:00~18:50, 점심은 11:50~12:50이다.
- 퇴실 마감은 '종료 뒤 몇 분'으로 저장하고, 기본값은 60분이다.
- 지각 입실자의 하루 휴식 총량은 입실 완료 시각을 기준으로 한다.
- 정상 입실자의 하루 휴식 총량은 소정훈련시간을 시간 단위로 반올림해 계산한다.
- AT-5b 판정 모듈은 지금 지운다.

## 발견한 문제와 해결
- **aerich가 이름 바꾸기로 잘못 판단함:** `aerich migrate`가 `daily_break_limit_minutes` → `checkout_deadline_minutes`를 이름 바꾸기로 묻다가 비대화형에서 멈췄다. '아니오'로 답해 열 삭제 + 추가로 만들었다.
- **CHECK를 직접 추가:** 지운 칸이 들어간 CHECK를 명시적으로 지운 뒤 새 CHECK를 걸었다. downgrade는 예전 CHECK를 되살린다.
- **지각 처리 마감의 경계:** 절반이 정확히 한 구간 길이와 같을 때를 테스트로 고정했다. 예: 09:00~18:00·점심 13:00~14:00 → 13:00, 09:00~17:00·점심 12:00~13:00 → 13:30.

## 검증
- `ruff check .`·`ruff format --check .`·`mypy`·`mypy tests`·`lint-imports`·`pytest`(통합 포함 1,526개) 통과.
- 마이그레이션: `aerich upgrade` → `aerich migrate`("No changes detected") → `aerich downgrade -v 57` → `aerich upgrade`.
- DBML: `@dbml/core` 11 (`dbmlv2`) 파싱 통과.
- 단위 테스트 범위:
  - 기본값과 감시 시작.
  - 입실 경계: 09:10:59는 정상, 09:11은 지각.
  - 지각 처리 마감: 점심 위치 7가지.
  - 하루 총량: 반올림·버림·지각 입실.
- 통합 테스트: 새 CHECK가 1회 휴식 9·31분, 마감 −1, 종료 + 마감 > 24:00을 막는다.
- API 테스트: 설정 저장·검증 오류·변경 이력.

## 남은 작업
- AT-7 HRD 클라이언트·수강생 연결(`HRD_API_KEY`, HRD 훈련생 ID).

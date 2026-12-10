# 174. 출결 설정 변경 이력·설정 점검 (AT-3b)

- 상태: 완료
- 관련 PR: #314
- 관련 결정: `docs/decisions.md` T15·T19·**T29**(새로 추가)
- 계획: `docs/implement_plans/attendance_backend.md` §5 AT-3b
- 이전 기록: [173](173_attendance_settings.md)

## 배경
AT-3a에서 설정 저장·감시 시작/중지·운영 상태 전환과 과정 알림 채널 변경을 모두 `audit_logs`에 남겼다. AT-3b는 이 기록으로 설정 변경 이력을 보여 주고, 감시를 시작하기 전에 Slack·Discord 연결을 미리 확인하는 설정 점검을 만든다. 계획에 있던 설정 복원은 사용자 결정으로 빼고 이력은 보기만 한다(T29).

## 구현 내용
### 감사 기록 여러 대상 조회 (`contexts/audit`)
- `AuditLogRepository.list_for_targets(targets, actions, limit, before)`: (target_type, target_id) 여러 개를 OR로 묶고 action으로 거른 뒤 `id` 내림차순(uuid7 커서 `before`). 기존 `list_for_target`은 그대로다.
- 공개 서비스 `AuditQueries.list_for_targets`, 인메모리 가짜에도 같은 메서드.

### 변경 이력 (`application/history.py`)
- 대상: 그 기수 설정(`attendance_settings`, `attendance.settings.update|start|stop|status`) + 기수가 속한 과정의 알림 채널 변경(`bootcamp`, `academy.bootcamp.attendance_channel`). 설정을 저장한 적이 없으면 과정 기록만 본다.
- `limit + 1`개를 읽어 다음 페이지가 있으면 `next_before`(그 페이지 마지막 id)를 준다.
- 종류: `update`·`start`·`stop`·`status`·`alert_channel`.
- 바뀐 칸 요약 `summarize`: 스냅샷의 칸을 한국어 이름과 보기 좋은 값으로 바꾼다.
  - 시각 HH:MM, 분 `N분`, 켜짐/꺼짐, 요일 `월, 수, 금`, 운영 상태·행정 처리 기준은 한국어, 휴강일은 3개까지 + `외 N일`, DM 문구는 구분마다 한 줄(`DM 문구 · 지각 입실`).
  - `revision`·`delivery_revision`·`activated_at`은 요약하지 않는다.
  - 처음 저장(전 스냅샷 없음)은 기본값과 비교한다.
- 과정 기록은 스냅샷에서 알림 채널 칸만 남긴다(과정의 다른 칸은 이 이력과 무관).

### 설정 점검 (`application/setup_check.py`)
저장된 설정 기준으로 다섯 항목을 `ok`·`error`·`skipped`와 설명으로 돌려준다. 아무것도 바꾸지 않는다.

| 항목 | 확인 |
| --- | --- |
| `slack` Slack 봇 연결 | console이면 건너뜀, 토큰 없음·연결 실패·다른 워크스페이스면 오류 |
| `zep_log_channel` ZEP 로그 채널 | 지정했는지 → (Slack 연결이 안 되면 건너뜀) → `conversations.info`로 봇이 볼 수 있는지·들어가 있는지 |
| `alert_channel` 과정 알림 채널 | 같은 기준 |
| `alert_staff` 알림 담당 Slack ID | 기수 담당 조교가 있는지, 조교·매니저 모두 Slack 멤버 ID가 있는지(없는 사람 이름 표시) |
| `discord_guild` 수강생 Discord 서버 | Discord DM을 켰을 때만. 기수 디스코드 서버가 연결돼 있는지, 봇이 그 서버에 있는지(console이면 건너뜀) |

- Slack 클라이언트에 `channel_info`(`conversations.info`, `channel_not_found`면 None)를 더했다. 비공개 채널에 봇이 없으면 Slack이 `channel_not_found`를 주므로 "찾을 수 없음 — 비공개면 봇 초대" 안내로 묶었다.
- 디렉터리 포트에 `SlackDirectory.channel`·`DiscordDirectory.guild_name`(기존 `get_guild`, 봇이 없으면 None)을 더했고, 연결 서비스가 점검용 `slack_status`·`discord_state`·`slack_channel`·`discord_guild_name`을 공개한다.
- 기수 조회(`AttendanceCohort`)에 `discord_guild_id`를 더했다.

### API (`presentation/settings_router.py`)

| 요청 | 내용 | 권한 |
| --- | --- | --- |
| `GET /admin/cohorts/{id}/attendance/changes?limit=&before=` | 변경 이력, 최신순 50개(최대 100), 항목에 처리자 이름·바뀐 칸·전/후 스냅샷, `next_before` | `attendance.settings.read`(기수 범위) |
| `POST /admin/cohorts/{id}/attendance/setup-check` | 저장된 설정 점검, `ok`(오류 항목이 없으면 true)·`checks` | `attendance.settings.read`(기수 범위) |

- 처리자 이름은 `UserQueries.get_many`로 한 번에 가져온다.
- `attendance.settings` 관리 권한 설명에서 '변경 이력 복원'을 지웠다.
- `openapi.json`·`schema.gen.ts`를 다시 생성했다.

## 주요 결정
- **T29 (사용자 결정)**:
  - 설정 복원은 하지 않고 변경 이력은 보기만 한다(T1·T9·T15의 복원 변경).
  - 설정 점검은 저장된 설정 기준이다.
  - 변경 이력에 과정 알림 채널 변경도 함께 보여 준다.
- 계획을 따른 구현 세부: 점검·이력 모두 조회 권한, 이력은 감사 로그 커서(uuid7) 페이지.

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports` 통과.
- `pytest` 1436개 통과(통합 포함):
  - 새 테스트: 여러 대상 감사 조회·커서(통합), Slack `conversations.info`(단위, respx), 이력 요약·합치기·커서, 점검 항목별 결과(단위, 가짜 Slack·Discord), 이력·점검 API·권한(API).
  - 기존 테스트는 가짜 디렉터리에 새 포트 메서드만 더했다.
- 프론트 `typecheck` 통과.
- CI(Backend·Frontend) 통과 후 병합.
- 쿼리: 이력은 기수·과정·설정 조회 + 감사 기록 1번 + 처리자 이름 1번. 감사 기록 조건은 `(target_type, target_id, created_at)` 인덱스를 쓴다.

## 남은 작업
- AT-3c Slack 채널 만들기(T27).

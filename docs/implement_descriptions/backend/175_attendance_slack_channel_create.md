# 175. 출결 Slack 채널 만들기 (AT-3c)

- 상태: 완료
- 관련 PR: #316
- 관련 결정: `docs/decisions.md` T27·**T30**(새로 추가)
- 계획: `docs/implement_plans/attendance_backend.md` §5 AT-3c
- 이전 기록: [174](174_attendance_settings_history.md) · 직원 Slack 멤버 ID 화면 [frontend/113](../frontend/113_employee_slack_member_id.md)

## 배경
과정 알림 채널과 기수 ZEP 로그 채널은 지금까지 Slack에서 만든 뒤 화면에서 골라야 했다. T27에 따라 화면에서 [채널 만들기]를 누르면 봇이 비공개 채널을 만들고, 운영진을 초대하고, 채널 ID를 바로 저장한다.

## 구현 내용
### Slack (`integrations/slack/client.py`, 게이트웨이·포트)
- `create_private_channel(name)`: `conversations.create`(`is_private=true`, 스코프 `groups:write`). 봇은 만든 채널에 들어가 있다.
- `invite(channel_id, user_ids)`: `conversations.invite`로 여러 명을 한 번에(`force=true`) 초대하고, 초대하지 못한 사람 → 오류 코드를 돌려준다. 이미 들어가 있으면(`already_in_channel`) 성공으로 본다. 호출 자체가 실패하면 모두 그 오류다(예: 한 명이고 없는 사람이면 `user_not_found`).
- 포트 `SlackDirectory`에 두 메서드를 더하고, 연결 서비스에 채널 만들기용 `slack_for_write()`(console·설정 없음이면 503 `slack_not_configured`)를 더했다.

### 채널 만들기 (`application/channel_setup.py`)
- 이름: 과정 알림 `{과정코드 소문자}-출결알림`, ZEP 로그 `{과정코드 소문자}-{기수}기-zep-monitoring`.
- 지정된 채널이 있으면 만들지 않는다(409 `attendance_channel_already_set`, T30).
- ZEP 로그 채널은 요청의 `revision`을 채널을 만들기 전에 확인한다. 만든 뒤 기수 감시 설정의 `zep_log_channel_id`로 저장한다(`revision` +1, 변경 이력의 `update`).
- 과정 알림 채널은 학사 서비스로 저장한다(감사 로그 `academy.bootcamp.attendance_channel`, 변경 이력의 `alert_channel`).
- 저장한 뒤 초대한다.
  - 대상: 만든 사람(직원이면) + 과정 운영진 전체(과정 담당자 + 그 과정 모든 기수의 기수 담당자). 사람은 직원 기준으로 한 번씩, 만든 사람이 맨 앞이다. 같은 Slack ID는 한 번만 보낸다.
  - Slack 멤버 ID가 없으면 `no_slack_id`, 초대에 실패하면 그 Slack 오류 코드를 결과에 남긴다.
- Slack 오류:

  | Slack | 응답 |
  | --- | --- |
  | `name_taken` | 409 `slack_channel_name_taken` |
  | `restricted_action`·`missing_scope`·`not_allowed_token_type` | 422 `slack_<오류>` |
  | `invalid_name…` | 422 `slack_channel_name_invalid` |
  | 그 밖 | 503 `slack_unavailable` |

- 조립 `app/composition/attendance_cohorts.py`: 기수 조회에 과정 코드·기수 번호, 과정 조회 `bootcamp`, 과정 운영진 `bootcamp_team`, 회원 → 직원 `staff_member`. 조직 리포지토리에 `CohortStaff` `list_by_cohorts`(IN 한 번)를 더했다.

### API (`presentation/settings_router.py`)

| 요청 | 내용 | 권한 |
| --- | --- | --- |
| `POST /admin/bootcamps/{id}/attendance/slack-channel` | 과정 알림 채널 만들기 → 201 | `attendance.settings.manage`, 과정 범위 |
| `POST /admin/cohorts/{id}/attendance/zep-log-channel` | 본문 `revision`, ZEP 로그 채널 만들기 → 201 | `attendance.settings.manage`, 기수 범위 |

- 응답: `channel_id`·`channel_name`·`invitees`(이름·Slack ID·`error`, null이면 초대함)·`revision`(ZEP 로그 채널이면 저장 후 설정 revision).
- `openapi.json`·`schema.gen.ts`를 다시 생성했다.

## 주요 결정
- **T30 (사용자 결정)**: 채널은 지정된 채널이 없을 때만 만든다.
- 한글 채널 이름: 구현 후 실제로 확인하기로 함(사용자 결정) → 확인함(아래 검증).
- 계획을 따른 구현 세부: 만든 뒤 바로 저장하고 초대, 초대 일부 실패는 결과로 알림, 담당 변경 시 자동 초대 없음.

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports` 통과.
- `pytest` 1449개 통과(통합 포함).
  - 새 테스트: Slack 만들기·초대 응답(단위, respx), 초대 대상 합치기·순서(단위), 과정 알림 채널 만들기·초대 대상(다른 기수 담당 포함, 다른 과정 제외)·초대 실패·이미 있음, ZEP 로그 채널 저장·revision·변경 이력, Slack 오류 매핑, console 503·권한(API).
- 실제 Slack 확인(개발 앱, 사용자 허락): 개발 DB 과정 AH에 과정 알림 채널을 만들었다. Slack이 `ah-출결알림`을 그대로 받아 **한글 이름이 된다**. 채널 `C0CS2S8LMT2`가 AH의 과정 알림 채널로 저장됐고, AH 과정 담당 직원 1명이 초대됐다. 없는 Slack ID 하나만 초대하면 Slack이 `user_not_found`를 준다.
- 프론트 `typecheck` 통과.
- CI(Backend·Frontend) 통과 후 병합.

## 남은 작업
- 화면(FA-1): [채널 만들기] 버튼, 만든 뒤 ZEP 연결 안내, 초대하지 못한 사람 표시.
- AT-4 수강생 연결.

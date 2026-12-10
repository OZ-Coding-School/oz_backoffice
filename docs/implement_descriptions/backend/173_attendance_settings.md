# 173. 출결 테이블 정리·감시 설정·시작/중지·알림 담당·과정 알림 채널 (AT-3a)

- 상태: PR 진행 중
- 관련 PR: (작성 후 기록)
- 관련 결정: `docs/decisions.md` T4·T9·T15·T19·T23·T24·**T28**(새로 추가)
- 계획: `docs/implement_plans/attendance_backend.md` §3·§5 AT-3a
- 이전 기록: [130](130_attendance_models.md) · [131](131_attendance_integrations.md)

## 배경
출결 감시는 ZEP 로그를 Slack Events API로 받아 새 판정 규칙으로 `zep_daily_logs`에 남기는 방식으로 다시 설계했다(T17~T27). AT-1에서 만든 원본 엔진용 테이블(수집 대기 이벤트·엔진 상태·수업 종료 집계)과 설정 칸을 새 모델에 맞게 정리하고, 기수 감시 설정·감시 시작/중지·운영 상태·과정 알림 채널 API를 만든다.

## 구현 내용
### 마이그레이션 55 (`attendance_zep_daily_logs`)
- 삭제: `attendance_inbox_events`·`attendance_cohort_states`·`attendance_daily_reports` (AT-1 테이블, 운영 데이터 없음).
- `attendance_settings`:
  - 원본 칸을 지웠다: ZEP·사전 공유 채널 배열, 수업 시작·끝, 시작 지연, 카메라 ON 확인, 제외 닉네임, Discord 방식·채널·대체 발송·재발송 간격, 미접속·카메라 OFF 문구.
  - T19 칸을 더했다: `zep_log_channel_id`(인덱스)·`entry_minute` 610·`exit_minute` 1120·`late_grace_minutes` 10·`break_limit_minutes` 20·`daily_break_limit_minutes` 60·`admin_basis`(기본 `DAILY_TOTAL`)·`reentry_wait_minutes` 10·`dm_messages` jsonb.
  - CHECK를 더했다: `입실 + 유예 < 퇴실 ≤ 24:00`, 휴식 제한 1분 이상, 재입실 대기 0 이상, 휴강일 366개까지, DM 문구 키가 정확히 5개, `admin_basis` 값.
- 새 테이블 `zep_daily_logs`(T23):
  - 판정 근거 메시지 칸 `start_message_ts`·`start_message_text`·`end_message_ts`·`end_message_text`(T28).
  - 이벤트 유형과 구분의 짝, 상태, 사유 처리(처리 완료 ⇔ 사유·처리 시각, 기타는 메모 필수), 시간을 CHECK로 막는다.
  - 수강생·날짜마다 처음 입실·미입실·정상 퇴실은 하나다(부분 UNIQUE 3개).
- `attendance_deliveries`:
  - `kind`를 `LOG_ALERT`·`DAILY_SUMMARY`로 바꿨다.
  - `zep_daily_log_id`를 더했다(FK RESTRICT, 인덱스).
  - 원본 전용 JSON 칸 4개를 `resolution_update` 하나로 바꿨다.
- `bootcamps.attendance_slack_channel_id`: 과정 Slack 알림 채널.
- downgrade는 지운 테이블·칸·제약을 마이그레이션 43 상태로 되돌린다. 개발 DB에서 upgrade → migrate(변경 없음) → downgrade -v 55 → upgrade를 확인했다.
- DBML을 고치고 `@dbml/core`로 검증했다. 새 enum은 `AttendanceAdminBasis`·`ZepEventType`·`ZepLogCategory`·`ZepLogStatus`·`ZepResolutionReason`이고 `DiscordMode`는 지웠다.

### 감시 설정 (`contexts/attendance`)
- 도메인 `domain/settings.py` `AttendanceSettings`:
  - 설정 한 문서를 검증한다.
  - `changed`: 저장마다 `revision` +1, 발송 조건(ZEP 채널을 뺀 설정 항목)이 바뀌면 `delivery_revision` +1.
  - `started`: 종료·보관이 아니고 ZEP 로그 채널이 있으면 감시 중이 된다. `activated_at`은 마지막 감시 시작 시각이다.
  - `stopped`: 감시·발송을 끄고 상태를 중지로 바꾼다(종료·보관이면 상태는 그대로).
  - `with_status`: 준비 중·종료·보관으로 바꾸고 감시·발송을 끈다.
  - 발송은 감시 중일 때만 켤 수 있고, 켤 때 Slack·Discord 중 하나 이상을 고른다.
- 서비스 `application/settings_service.py`:
  - 처음 조회하면 저장하지 않은 기본값(`configured=false`, `revision=0`)을 준다.
  - 저장·시작·중지·운영 상태 전환은 기수 행을 잠그고 `revision`을 확인한다(다르면 409 `attendance_settings_conflict`). 행이 없으면 그때 만든다. 첫 저장이 동시에 들어와 UNIQUE에 걸려도 409.
  - 모든 변경은 `audit_logs`(`attendance.settings.update|start|stop|status`, 전·후 스냅샷)에 남겨 AT-3b의 변경 이력·복원이 바로 쓰게 했다.
  - 감시 시작은 기수 쪽 사유를 먼저 알려 준다: 종료·보관 → ZEP 로그 채널 → 과정 알림 채널 → Slack 봇. Slack 확인은 외부 호출이라 트랜잭션 밖에서 한다. 연결 서비스에 `slack_ready()`(connected이고 워크스페이스 불일치가 아님)를 더했다.
- 알림 담당·과정 정보 조립 `app/composition/attendance_cohorts.py`:
  - 조교 = 기수 담당자, 매니저 = 과정 담당자 중 직위 '운영 매니저'. 이름과 Slack 멤버 ID를 같이 준다(T4).
  - 과정 알림 채널 저장은 학사 서비스의 새 메서드 `AcademyAdminService.set_bootcamp_attendance_channel`로 한다(감사 로그 `academy.bootcamp.attendance_channel`). 과정 수정 API의 항목에는 넣지 않았다.
- API `presentation/settings_router.py`:

  | 요청 | 내용 | 권한 |
  | --- | --- | --- |
  | `GET /admin/cohorts/{id}/attendance/settings` | 감시 설정 + 알림 담당 | `attendance.settings.read` |
  | `PUT /admin/cohorts/{id}/attendance/settings` | 설정 한 문서 저장, 하루 중 시각은 `"HH:MM"` | `attendance.settings.manage` |
  | `POST …/attendance/start` · `…/stop` | 감시 시작·중지 | `attendance.monitor.manage` |
  | `POST …/attendance/status` | 운영 상태를 준비 중·종료·보관으로 | `attendance.settings.manage` |
  | `GET /admin/bootcamps/{id}/attendance/slack-channel` | 과정 알림 채널 조회 | `attendance.settings.read`, 그 과정 담당이거나 과정에 속한 기수 하나라도 담당 |
  | `PUT /admin/bootcamps/{id}/attendance/slack-channel` | 과정 알림 채널 수정 | `attendance.settings.manage`, 과정 범위 |

  - 시작·중지·상태 전환 요청은 모두 `revision`을 받는다.
- 권한 8개의 설명 문구를 새 기능에 맞췄다. 코드는 그대로다.

### 직원 Slack 멤버 ID (`contexts/organization`)
- 직원 엔티티·리포지토리에 `slack_member_id`(칸은 AT-1에서 만듦)를 더했다.
- `PATCH /admin/employees/{id}`의 `slack_member_id`:
  - 형식은 `U`·`W`로 시작하는 대문자·숫자이고, null이면 비운다.
  - 다른 직원과 같으면 409 `employee_slack_id_taken`.
  - 권한은 `org.employee.manage`다. 디스코드 ID(G13)와 같은 규칙이다.
- 직원 응답에 `slack_member_id`를 더했다.

### 그 밖
- 지운 모델 `infrastructure/models/pipeline.py`와 그 테스트를 정리했다.
- `openapi.json`·`schema.gen.ts`를 다시 생성했다. 스키마 이름은 멘토링 설정과 겹치지 않게 `Attendance…`로 붙였다.
- `external_setup.md` §9-3에 감시 시작의 Slack 조건을 적었다.

## 주요 결정
- **T28 (사용자 결정)**: 판정 근거 Slack 메시지를 시작·끝으로 나눠 ts와 원문을 저장한다. 채널은 기수 ZEP 로그 채널이고, 원본 링크는 채널 ID와 ts로 만든다.
- 계획·결정을 그대로 따른 구현 세부:
  - 발송 켜기·끄기와 채널 선택은 설정 저장(`notifications_enabled`·`notify_slack`·`notify_discord`)으로 한다(T15, 원본 저장과 같음).
  - 감시 시작·중지·운영 상태 전환은 원본처럼 `revision`을 받는다.
  - 설정 변경은 AT-3a부터 `audit_logs`에 남긴다(AT-3b는 조회·복원만).
  - Discord DM 기본 문구 5개는 `{이름}`만 쓰는 짧은 안내로 넣었다. 치환 변수는 AT-8 발송 때 확정한다.

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports` 통과.
- `pytest` 1418개 통과(통합 포함):
  - 새 테스트: DB 제약·부분 UNIQUE(통합), 설정 도메인 경계값·전이(단위), 설정·시작 조건·권한·과정 범위·감사 로그(API), 직원 Slack ID(API).
  - 기존 테스트는 고치지 않았다. AT-1 모델 테스트는 새 스키마에 맞게 다시 썼다.
- 프론트 `typecheck` 통과.

## 남은 작업
- AT-3b 변경 이력·복원·설정 점검 → AT-3c Slack 채널 만들기.

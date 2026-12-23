# 223. 출결 재설계 R-5c: 알림 종류별 미리보기·시험 발송

- 상태: 완료
- 관련 PR: #373
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §6 R-5, `attendance_backend.md` AT-15
- 이전 기록: [222 출결 재설계 R-5b: 실시간 현황·수강생 상세 보완과 날짜 메모](222_attendance_redesign_r5b_live_notes.md)

## 배경

FR-1 설정 화면 Figma를 확정하면서 알림 칸을 바꾸기로 했다(T91).

- 알림 칸에 '세부 알림 설정' 펼치기를 둔다.
- 종류마다 실제 발송 모양의 미리보기와 시험 발송을 둔다.

그런데 기존 API로는 이 화면을 만들 수 없었다.

- 미리보기 문구를 줄 API가 없었다.
- 시험 발송은 Discord 연결 확인 문구 하나뿐이었다(`[시험]`, 명단 관리 권한).

FR-1 화면 앞에 백엔드 PR 하나로 이 API를 만든다(T91 ⑤).

## 구현 내용

### 예시 값 (`domain/notice_samples.py`)

- `sample_values(kind, settings, day)`: 종류마다 그 기수 설정에 맞는 예시 값을 만든다.
  - 예시 수강생 이름은 `김오즈`·`이오즈`·`박오즈`이고, 휴식은 14:10에 시작한다.
  - 1회 휴식 초과: 제한 + 1분.
  - 경고 확정 / 외출 처리 예정: 제한 + 5분, 경고 1회 / 2회.
  - 1일 휴식 초과: 1일 제한 + 1분.
  - 잔여 휴식 안내: 15분.
  - 휴식 초과 사용·훈련 불참: 25분이고 10분 넘음.
  - 결석 처리 대상: 불참이 소정 훈련 시간의 절반 + 1분.
  - QR 미스캔: 정상 입실 마감 5분 전.
- `sample_dm`은 실제 DM 문구(`render_dm`)를 쓴다.
- `sample_slack`이 종류에 따라 만드는 것:
  - 즉시 알림: 실제 블록(`alerts.render`). 1회 휴식 초과는 경고 결정 대기 상태다.
  - 종료 요약: 외출·결석·경고 대기 줄이 들어간 실제 블록.
  - 미퇴실 공유: 두 명.
- `as_test(message)`
  - 제목 앞에 `[테스트] `를 붙인다.
  - [제재 없음]·[경고 처리] 버튼의 `action_id`를 `attendance_test_noop_{n}`으로, 값을 `test`로 바꾸고 확인 창을 뺀다.
  - Slack 인터랙션 서비스는 모르는 `action_id`를 무시하므로 눌러도 아무 일도 없다.
  - [상세 보기 ↗]는 그 기수 실시간 현황(`/admin/attendance/status?cohort=`)으로 간다.

### 서비스 (`application/notice_previews.py`)

- `previews(cohort_id)`
  - 저장된 설정(없으면 기본값)과 오늘 업무 날짜로 Slack 6종·DM 11종 미리보기를 만든다.
  - 태그는 실제 발송과 같다. 즉시 알림은 종류별 대상이고, 요약은 조교 + 매니저다.
  - `mention_names`(Slack ID → 이름)로 화면이 `<@ID>`를 이름으로 보여 준다.
- `send_slack_test(cohort_id, kind)`
  - 과정의 출결 Slack 알림 채널로 보낸다. 태그는 넣지 않는다.
  - 채널이 없으면 422 `attendance_slack_channel_missing`.
  - Slack 설정이 없으면 503 `slack_not_configured`.
  - 봇이 채널에 없거나 채널이 없거나 보관됐으면 422 `slack_bot_not_in_channel`.
  - 그 밖의 실패는 503 `slack_unavailable`.
  - Slack이 console이면 보내지 않고 `sent=false`.
- `send_dm_test(cohort_id, kind, actor_id)`
  - 요청한 운영진 본인에게 `## [테스트] …`로 보낸다.
  - 디스코드 ID가 없으면 422 `staff_discord_id_missing`.
  - 발송 실패는 기존 DM 실패 매핑(`dm_failed`)을 쓴다.

### API (`presentation/notice_router.py`)

권한은 모두 그 기수 `attendance.settings.manage`다(T91 ⑤).

- `GET /admin/cohorts/{cohort_id}/attendance/notice-previews` → `{slack: [{kind, label, text, blocks, color}], dm: [{kind, label, content}], mention_names}`
- `POST …/attendance/slack/test` `{kind}` → `{sent, channel_id}`
- `POST …/attendance/discord/test` `{kind}` → `{sent, content}`
  - 예전 연결 확인 문구 발송(`roster_router`, `attendance.roster.manage`)을 대신한다.
  - `DiscordToolsService.send_test`와 그 테스트를 지웠다.

### 화면 (최소 수정)

- 생성 타입을 갱신했다.
- 설정 화면의 '시험 DM' 버튼은 지금은 QR 미스캔 예시(`kind: QR_MISSING`)를 보내고, 설정 관리 권한일 때만 보인다.
- 알림 칸 개편과 '시험 DM' 줄 삭제는 FR-1에서 한다.

## 주요 결정 (사용자)

- T91 (2026-12-23, FR-1 Figma 확정):
  - 미리보기는 백엔드가 실제 발송 코드로 예시 값을 채워 만든다. (②)
  - Slack 시험은 과정 알림 채널로 `[테스트]`·태그 없이 보낸다. 처리 버튼은 모양만 남기고, [상세 보기]는 실시간 현황으로 간다. (③)
  - DM 시험은 본인에게 보내고 앞머리를 `[테스트]`로 한다. (④)
  - 세 API는 설정 관리 권한이고, 이 백엔드 PR 다음이 FR-1이다. (⑤)

## 검증

- 백엔드: ruff·mypy(src 448·tests 255)·lint-imports(13 계약)·pytest **1,958건** 통과.
  - 단위(예시 값): 종류별 값·설정 반영, `[테스트]` 제목, 처리 버튼 무력화, 상세 보기 링크.
  - 단위(서비스): 태그·이름표, 채널 없음·Slack 미설정·봇 미참여·그 밖의 실패 매핑, console, DM 본인 발송·디스코드 ID 없음.
  - API: 미리보기 6·11종·권한(조회만 403·비로그인 401), Slack 채널 없음 422·console `sent=false`·잘못된 종류 422, DM 본인 발송·디스코드 ID 없음 422·명단 권한만 403.
- 프론트엔드: typecheck·lint·format·출결·외부 연결 단위 테스트 통과.
- CI(#373): 변경 감지·백엔드·프론트엔드 검사·E2E 모두 통과.
- 실제 Slack·Discord 시험 발송은 하지 않았다(사용자 확인 전 외부 발송 금지). 화면에서 FR-1과 함께 확인한다.

## 남은 작업

- FR-1: 설정 화면 하루 흐름 새 표지, 알림 칸 '세부 알림 설정'·종류별 미리보기·시험 발송, [이전 기수에서 복사] 창.
- FR-2: 실시간 현황 불참·확인 필요 칩, 수강생 상세 메모 탭·경고 결정 패널.

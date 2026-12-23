# 219. 출결 재설계 R-3b: 1회 휴식 초과 경고 결정·경고 확정·외출 처리 대상

- 상태: 완료
- 관련 PR: #369
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §6 R-3, `attendance_backend.md` AT-15
- 이전 기록: [218 출결 재설계 R-3a: 입실 점검·휴식 알림·수강생 DM](218_attendance_redesign_r3a_alerts.md)

## 배경

R-3a는 1회 휴식 초과 Slack 알림을 [상세 보기 ↗]만 있는 카드로 보냈다. 재설계 문서 15번은 이 알림에서 운영진이 [제재 없음]이나 [경고 처리]를 고르게 한다(T82 ②). 경고 처리로 그달 경고가 2회 이상이 되면 그날은 출결 정정(외출 처리) 대상이 된다. R-3b는 이 결정, 결정에 따른 수강생 DM 두 종류, 외출 처리 대상 히스토리를 만든다. AT-14d(T70)에서 지운 Slack 인터랙션 수신을 이 버튼용으로 되살렸다.

## 구현 내용

### 결정 규칙 (`domain/warning.py`)

- 고를 수 있는 것은 제재 없음(`NO_SANCTION`)과 경고 처리(`WARNED`)뿐이다.
- 1회 제한을 넘은 휴식(결정 칸이 있는 휴식)만 대상이다. 아니면 404 `warning_not_found`.
- 한 번 고르면 바꿀 수 없다. 이미 골랐으면 409 `warning_already_decided`.
- 그 휴식이 있었던 날 안에서만 고를 수 있다. 날이 지났으면 422 `warning_decision_closed`.
- 제재 없음은 사유가 필수이고 1,000자까지다(`warning_reason_required`·`warning_reason_too_long`).
- 경고 처리는 사유를 자동으로 채운다: '운영진에게 사전 공유 없이 휴식 제한 기준({1회 제한}분)을 초과한 것으로 확인됨.'
- 경고 처리 뒤 그달 경고가 2회 이상이면 외출 처리 대상이다.

### 결정 서비스 (`application/warning_decision.py`)

- 화면 API와 Slack 버튼이 같은 `WarningDecisionService.decide`를 쓴다.
- 한 트랜잭션에서 차례로 처리한다.
  1. 그 수강생의 그달 1회 초과 휴식을 id 순서로 잠근다(같은 달 경고 수를 동시에 세지 않게).
  2. 고를 수 있는지 보고 결정을 저장한다(결정자·시각·사유).
  3. 그달 경고 수를 세고, 2회 이상이면 그날 '외출 처리 대상'(`OUTING_TARGET`) 히스토리를 남긴다. 히스토리 유일 인덱스 때문에 수강생·날짜마다 하나다.
  4. 보낸 1회 초과 Slack 알림을 다시 그리도록 예약하고, 커밋 뒤 발송 작업을 깨운다.
- 자정 자동 제재 없음: 1분 작업(`attendance_tick`)이 입실 점검 다음에 `expire_pending`을 부른다. 오늘 이전 날의 대기 결정을 제재 없음(사유 '당일 미처리로 자동 제재 없음', 결정자 없음)으로 바꾸고 그 알림을 다시 그린다. 수강생 DM은 없다. 대기 결정을 찾는 부분 인덱스를 더했다.

### Slack 알림·버튼 (`domain/alerts.py`·`application/slack_warning.py`·`presentation/slack_interactions_router.py`)

- 결정 대기인 1회 초과 알림에는 [제재 없음]·[경고 처리](빨강, Slack 확인 창)·[상세 보기 ↗] 버튼이 있다. 버튼 값은 `{기수 id}:{휴식 id}`다.
- 처리한 알림은 ✅ 제목·초록 띠·[상세 보기 ↗]만 남는다. 처리 줄은 다음 두 줄이다.
  - `• 처리: 제재 없음 (사유)` 또는 `• 처리: 경고 처리`
  - `• 처리일시: MM.DD HH:MM (@처리자)`. 자동이면 `(자동)`이다.
- 경고 처리로 그달 경고가 2회 이상이면 각주 '해당 수강생은 월 경고 N회 누적으로 출결 정정(외출 처리) 대상입니다.'를 붙인다.
- `POST /integrations/slack/interactions`가 Slack 서명(±300초)과 워크스페이스를 확인한다.
  - [경고 처리]는 바로 처리한다.
  - [제재 없음]은 고를 수 있는지 먼저 보고 사유 창을 연다. 창을 내면 처리한다. 사유가 비었거나 처리할 수 없으면 창의 사유 칸에 오류를 보여 준다.
  - 누른 사람은 직원 Slack 멤버 ID로 찾는다. 그 기수 `attendance.monitor.manage` 권한이 없으면 누른 사람에게만 보이는 안내를 남긴다. 창을 낼 때도 권한을 다시 본다.
  - 이미 처리했거나 날이 지났을 때도 누른 사람에게만 안내한다.
- Slack 클라이언트의 `views.open`·`chat.postEphemeral`과 콘솔 드라이버를 되살렸다.

### 화면 결정 API (`presentation/warning_router.py`)

- `POST /admin/cohorts/{cohort_id}/attendance/breaks/{break_id}/warning` (`attendance.monitor.manage`, 기수 범위)
  - 요청 `{decision: "NO_SANCTION" | "WARNED", reason?}`
  - 응답: 휴식 id, 결정, 사유, 결정 시각, 그달 경고 수(`monthly_warnings`), 외출 처리 대상 여부(`outing_target`).
- 화면은 FR-2에서 붙인다.

### 수강생 DM (`domain/notices.py`·`infrastructure/deliveries.py`·`application/dm_sender.py`)

- 경고 부여 확정(`WARNING_CONFIRMED`): '출결 경고 부여 확정 안내'.
  - 같은 1회 초과 히스토리에 두 번째 DM으로 붙는다.
  - 발송 큐 id는 히스토리 DM id 뒤에 `:WARNING_CONFIRMED`를 붙이고, 이미 넣었는지는 종류(`notice`)까지 비교한다.
  - 보낼 때 그 휴식이 경고 처리일 때만 보낸다. 아니면 취소(`not_dm`)한다.
- 외출 처리 예정(`OUTING_TARGET`): '출결 정정 처리 예정 안내'. 외출 처리 대상 히스토리에서 나간다.
- 두 DM 모두 재설계 문서 15번 문구 그대로다. 조치·사유·이번 달 경고 누적 횟수 줄과 휴식 규정 각주를 넣는다.
- 종류별 스위치 2개를 더해 DM 스위치는 10개다(마이그레이션 75가 `dm_kinds_off` CHECK를 바꿈). 스위치 화면은 FR-1이다.

### 운영 문서

- `docs/operations/external_setup.md` Slack 앱 5번(Interactivity Request URL)·8번(버튼을 누를 운영진의 Slack 멤버 ID·권한)을 되살렸다.

## 주요 결정 (사용자)

- T88 (2026-12-23):
  - 한 번 고르면 끝이다.
  - 그날 안에서만 고를 수 있고, 자정까지 고르지 않으면 1분 작업이 자동 제재 없음(사유 '당일 미처리로 자동 제재 없음')으로 처리한다.
  - 화면 결정 API는 R-3b에서 Slack 버튼과 같은 서비스로 만든다.
  - 처리한 알림은 ✅ + 처리 줄로 다시 그린다.
  - 경고 부여 확정·외출 처리 예정 DM에 스위치 2개를 더한다.
- 재설계 문서 15번에도 당일 처리·자동 제재 없음·변경 불가를 반영했다(사용자 승인).

## 발견한 문제와 해결

- 경고 부여 확정 DM은 1회 초과 DM과 같은 히스토리의 두 번째 DM이다. 발송 큐가 히스토리당 DM 하나라고 보고 있어서 id·중복 검사에 종류를 넣었다.
- 같은 달 두 휴식을 동시에 경고 처리하면 경고 수를 둘 다 1로 셀 수 있다. 결정 때 그 수강생의 그달 1회 초과 휴식을 모두 같은 순서로 잠근다.
- ZEP 수신이 휴식 행을 고칠 때 결정 칸은 COALESCE로 남겨 결정이 지워지지 않는다(R-2부터).

## 검증

- 백엔드: ruff·mypy(src 440·tests 246)·lint-imports(13 계약)·pytest **1,878건** 통과.
  - 단위: 결정 규칙 경계(이미 처리·지난 날·사유 공백·1,000자), 결정 서비스(2번째 경고에 외출 대상, 알림 다시 그리기, 커밋 뒤 깨우기, 자정 만료), Slack 버튼(권한·사유 창·창 열기 실패), 알림 카드(대기 버튼·처리 줄·자동·외출 각주), DM 문구 2종, DM 발송(경고 처리일 때만·스위치).
  - 통합: 저장소 잠금·한 번만 결정·외출 대상 하루 하나·자정 만료, 발송 큐 두 번째 DM, DM 종류 CHECK 10개.
  - API: 결정 401·403·404·409·422·200, Slack 서명·워크스페이스·[경고 처리]·[제재 없음] 창·권한 없음 안내.
  - 마이그레이션 75는 upgrade → `aerich migrate`("No changes detected") → `aerich downgrade -v 75` → upgrade로 확인했다.
- 프론트엔드: 생성 타입만 바뀌었다. typecheck·lint·format 통과.
- DBML: `@dbml/core` 11 파서 통과(테이블 60개).
- 실제 Slack·Discord 발송과 실제 Slack 버튼 누르기는 하지 않았다.
- CI: 백엔드·프론트엔드 검사·E2E 모두 통과(#369).

## 남은 작업

- 로컬에서는 `docker compose restart worker scheduler`를 해야 자정 자동 제재 없음이 돈다.
- 운영 Slack 앱에서 Interactivity를 켜고 Request URL을 넣어야 버튼이 동작한다.
- R-4: 종료 요약, 09:00 미퇴실 공유.
- FR-1: DM 스위치 10개 화면. FR-2: 수강생 출결 상세의 경고 결정 화면.

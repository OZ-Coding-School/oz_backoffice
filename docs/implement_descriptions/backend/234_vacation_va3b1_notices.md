# 234. 휴가 신청 VA-3b-1: 휴가 알림 발송 큐·문구·스위치 종류

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 결정: decisions V15 (V10·V14 이어서)
- 계획: `docs/implement_plans/vacation.md` VA-3b-1
- 이전 기록: [233 VA-3a](233_vacation_va3a_admin_api.md)

## 배경

VA-3a로 운영진이 휴가를 승인·반려·취소하고 HRD 처리 완료를 표시할 수 있게 됐다. 이제 새 신청·취소를 운영진 Slack에, 처리 결과를 수강생 Discord DM으로 알린다. 문구는 사용자가 쓴 `docs/vacation_notification_messages.md`를 따른다. VA-3b를 PR 둘로 나누고(V15 ①) 이 PR은 백엔드 발송까지 다룬다. 발송 이력·미리보기·시험 발송의 휴가 종류와 출결 설정 화면은 VA-3b-2다.

## 구현 내용

- **종류** `domain/enums.py`: 발송 종류 `VACATION_ALERT`·`VACATION_DM`, Slack 알림 종류 `VACATION_REQUESTED`·`VACATION_CANCELED`, DM 종류 `VACATION_APPROVED`·`VACATION_REJECTED`·`VACATION_STAFF_CANCELED`·`VACATION_REFUNDED`. 출결 알림 미리보기·시험 발송은 휴가 종류를 뺀 `ATTENDANCE_SLACK_KINDS`·`ATTENDANCE_DM_KINDS`만 다루고(휴가 종류 시험 발송은 422 `attendance_notice_kind_unsupported`), 휴가 종류는 VA-3b-2에서 더한다. 이름은 `notices.py` 라벨에 더했다.
- **문구** `domain/vacation_notices.py`(순수 함수)
  - 날짜 줄 `day_ranges`: 신청의 훈련일 기준으로 이어진 날은 `1/5(화) ~ 1/6(수)`, 끊기면 쉼표, 끝에 `· N일`(V15 ⑦).
  - Slack `request_alert`(새 휴가 신청, 처리되면 결과 줄 `✅ *승인완료*`·`❌ *반려됨*`·`❌ *취소됨*`을 붙이고 버튼을 뺀다)·`cancel_alert`(수강생 취소, HRD 취소 안내 줄 항상). 둘 다 조교 + 매니저 태그, 대상 줄 굵게, [상세 보기 ↗].
  - DM `approved_dm`·`rejected_dm`·`staff_canceled_dm`(HRD 처리가 필요하면 '행정 처리 이후 복구될 예정')·`refunded_dm`.
  - 발송 id `delivery_id`: sha256(발송 종류:휴가 신청 또는 취소 묶음:알림 종류:채널) — 같은 일로 두 번 넣지 않는다.
- **잔여** `domain/vacation.py` `available_now`: 오늘까지 생긴 휴가 − 사용 중 − 반납 대기, 0 아래는 0(V15 ⑧).
- **테이블** (마이그레이션 83): `attendance_deliveries.vacation_request_id`(FK `vacation_requests` ON DELETE CASCADE + 인덱스), CHECK `check_attendance_delivery_kind`에 휴가 종류, `check_attendance_delivery_student`(DM 두 종류는 수강생 필수·Discord), 새 `check_attendance_delivery_vacation`(휴가 종류 ⇔ 휴가 신청, 휴가 Slack은 Slack, 히스토리 없음), 출결 설정 `slack_alert_kinds_off`·`dm_kinds_off` CHECK에 휴가 종류. downgrade는 휴가 발송 행과 스위치 값을 지우고 예전 CHECK로 되돌린다. DBML 함께.
- **저장소** `infrastructure/vacation_notices.py` `TortoiseVacationNoticeStore`
  - 넣기: 출결 설정의 Slack·DM 전체 스위치와 종류 스위치가 켜진 기수만 `INSERT … SELECT … ON CONFLICT DO NOTHING`. 문구는 `message.draft`(Slack)·`message.content`(DM), 새 신청은 고칠 때 다시 쓸 값 `message.values`.
  - 결과 줄로 고치기 `revise_request_alert`: `message.outcome`이 없을 때 한 번만. 아직 안 보냈으면 `draft`를 바꾸고, 보냈거나 보내는 중이면 `edit` + `update_due_at`으로 보낸 메시지 고치기를 예약한다.
  - 잡기·끝내기(`claim`·`finish`, 보내면 `draft` → `slack`), 고치기 잡기·끝내기(`claim_update`·`finish_update`, 성공하면 `edit` → `slack`).
- **서비스** `application/vacation_notices.py`
  - `VacationNotifier`: 신청·처리 서비스가 같은 트랜잭션 안에서(`queue_notice`, savepoint — 알림이 실패해도 휴가 처리는 되돌리지 않음, 커밋 뒤 발송 작업을 깨움) 부른다. 새 신청 → Slack, 승인·반려 → 새 신청 Slack 결과 줄 + DM, 수강생 취소 → Slack(승인 전 모두 취소면 새 신청 Slack '취소됨'), 운영진 취소 → DM, 취소 묶음 HRD 처리 완료 → 반납 DM(복구 전 = 복구 후 − 이번 날 수).
  - `VacationNoticeSender`: 보낼 때 스위치를 다시 보고 꺼졌으면 취소, 과정 알림 채널이 없으면 `no_channel`, Discord ID가 없으면 `no_discord_id` 실패. 전송 실패 분류는 출결 알림과 같다(`failure_outcome`). 날이 지나도 보낸다.
  - `application/vacation_types.py`: `VacationStudent`·`VacationCohort`를 옮겨 순환 import를 끊었다.
- **연결**: `StudentVacationService`·`AdminVacationService`에 notifier·kicker 주입(라우터 의존성), 출결 발송 작업 `attendance.deliveries.send`가 매분 `VacationNoticeSender`도 돌린다(Slack이 없으면 DM만).
- 프론트 `openapi.json`·`schema.gen.ts` 갱신(종류 enum).

## 주요 결정 (사용자, V15)

- 휴가 알림은 **출결 알림 종류에 더한다** — 출결 설정의 전체·종류 스위치를 함께 따른다.
- V10에 더해 **운영진 취소 → DM**, **반납 완료 → DM**.
- 새 신청 Slack은 **처음 처리 결과만** 결과 줄로 고친다.
- 수강생 취소 Slack은 **항상**, HRD 취소 안내 줄도 **항상**.
- 태그는 **조교 + 매니저**.
- 날짜는 **이어진 날은 묶고 끊기면 쉼표**, '휴가 잔여일수'는 **지금 쓸 수 있는 휴가**, DM 일수는 **이번에 돌려주는 날 수**.
- PR **둘**(VA-3b-1 백엔드 발송 → VA-3b-2 이력·미리보기·설정 화면).

## 발견한 문제와 해결

- 휴가 종류를 enum에 더하면 모든 종류를 도는 출결 알림 미리보기가 깨져, 미리보기·시험 발송은 출결 종류 목록만 쓰도록 했다(휴가 종류는 VA-3b-2).
- 보내는 중(SENDING)에 처리되면 보낼 문구만 바뀌어 이미 나간 메시지가 결과 줄로 고쳐지지 않을 수 있어, 보내는 중·확인 필요도 고치기 예약으로 처리했다.
- 사용자 문구 초안은 수강생 취소 Slack에서만 대상 줄이 굵었는데, 두 Slack 모두 굵게 맞췄다(V15 ⑩).

## 검증

- 개발 DB: `aerich upgrade` → `aerich migrate`(No changes detected) → `downgrade -v 83` → `upgrade`.
- DBML 파서(@dbml/core 11) 통과 (64개 테이블).
- `ruff check`·`ruff format --check`·`mypy`·`mypy tests`·`lint-imports`(13개 계약), 프론트 `typecheck`.
- `pytest` 전체 통과 (문구 11개, 잔여 1개, 저장소·CHECK 6개, 흐름 API 3개 — 신청 → 보냄 → 승인(결과 줄 고침·DM) → 운영진 취소 DM → 반납 DM, 보내기 전 반려·수강생 취소, 스위치, 발송 이력 조회).

## 남은 작업

- VA-3b-2: 발송 이력·알림 미리보기·시험 발송에 휴가 종류, 출결 설정 '세부 알림 설정'에 '휴가' 묶음.
- VA-3c 출결 연결. 상세 보기 주소 `/admin/attendance/vacations?cohort=&request=`는 FV-2 화면에서 확정.

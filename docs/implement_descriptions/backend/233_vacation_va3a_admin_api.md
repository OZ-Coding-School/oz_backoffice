# 233. 휴가 신청 VA-3a: 운영진 승인·반려·취소·HRD 처리 완료 API

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 결정: decisions V14 (V7·V8·V13 이어서)
- 계획: `docs/implement_plans/vacation.md` VA-3a
- 이전 기록: [232 VA-2](232_vacation_va2_student_api.md)

## 배경

VA-2로 수강생이 휴가를 신청·취소할 수 있게 됐다. 운영진은 기수별로 신청을 보고 승인·반려하고, HRD 시스템에 반영한 뒤 [HRD 처리 완료]를 눌러야 한다. VA-3을 PR 셋으로 나누고(V14 ①) 이 PR은 운영진 처리 API만 다룬다. 알림은 VA-3b, 출결 화면 연결은 VA-3c다.

## 구현 내용

- **규칙** `contexts/attendance/domain/vacation.py`
  - `approve`·`reject`(사유 필수 300자): 승인 대기인 신청 묶음만(아니면 409 `vacation_not_pending`). 반려하면 사용 중인 날을 모두 REJECTED.
  - `mark_hrd_processed`: 승인 신청 묶음에 한 번만(승인 아님 422, 이미 처리 409). 취소 묶음 `mark_hrd_processed`: `requires_hrd`인 묶음에 한 번만. 되돌리기 없음(V14 ③).
  - `cancel_days(..., by_staff=True, staff_reason=)`: 운영진 취소는 사유 필수 300자, 기한은 수강생과 같이 그날까지(V14 ②). 사유는 취소 묶음에 저장.
  - `hrd_pending`: 승인 후 HRD 처리 전이거나 반납 대기 취소 묶음이 있음.
- **테이블** (마이그레이션 82): `vacation_cancellations.reason varchar(300)` + CHECK `check_vacation_cancellations_reason`(빈 글자 금지). DBML 함께.
- **저장소** `infrastructure/vacations.py`: `save_decision`(반려면 사용 중인 날을 한 UPDATE로 REJECTED), `save_hrd`, `save_cancellation_hrd`, `page_of_cohort`(상태 여러 개·id 커서), `status_counts`(상태별 건수, 없는 상태는 0).
- **서비스** `application/vacation_admin.py` `AdminVacationService`: 신청이 경로의 기수에 속하는지(아니면 404), 신청 행 잠금 안에서 처리, 처리마다 `audit_logs`(target_type `vacation_request`, action `attendance.vacation.approve|reject|cancel|hrd_process|cancellation_hrd_process`)에 전·후 값. 목록·단건에 수강생 이름·수강 중, 처리한 사람 이름을 붙인다.
- **학사 정보** `composition/attendance_cohorts.py` `vacation_students`(수강생 id → 이름·수강 중).
- **API** `presentation/vacation_admin_router.py` `/admin/cohorts/{cohort_id}/vacations`
  - 조회(`attendance.vacation.read`): `GET ?status=&cursor=&limit=`(응답 `counts`는 상태 필터와 무관), `GET /{id}`, `POST /{id}/pdf-link`.
  - 처리(`attendance.vacation.manage`): `POST /{id}/approve`, `/reject {reason}`, `/cancel {dates, reason}`, `/hrd-processed`, `/cancellations/{cancellation_id}/hrd-processed`.
  - 응답: 신청 내용·하루 휴가·취소 묶음(운영진 취소 여부·사유·취소한 사람·HRD 처리 필요·반납 대기)·`hrd_pending`·처리한 사람 이름.
- **수강생 응답** `/me/vacations`의 취소 묶음에 `canceled_by_staff`·`reason`(V14 ⑤).
- 프론트 `openapi.json`·`schema.gen.ts` 갱신.

## 주요 결정 (사용자)

- VA-3은 **PR 셋**(운영진 API → 알림 → 출결 연결).
- 운영진도 **날짜를 골라 취소**, 기한은 **그날까지**, **사유 필수 300자**.
- **[HRD 처리 완료]는 되돌리지 않음.**
- 목록 탭 구성과 **운영진 홈 건수는 FV-2 Figma 확정 뒤** — 이 PR은 상태 여러 개 필터와 상태별 건수만.

## 발견한 문제와 해결

- 없음.

## 검증

- 개발 DB: `aerich upgrade` → `aerich migrate`(No changes detected) → `downgrade -v 82` → `upgrade`.
- DBML 파서(@dbml/core 11) 통과 (64개 테이블).
- `ruff check`·`ruff format --check`·`mypy`·`mypy tests`·`lint-imports`(13개 계약)
- `pytest` 전체 2,047개 통과 (도메인 27개, 통합 저장 21개, 운영진 API 2개·수강생 API 6개)

## 남은 작업

- VA-3b Slack·수강생 DM 알림, VA-3c 출결 연결.
- FV-2 Figma 확정 뒤 목록 탭·운영진 홈 건수.

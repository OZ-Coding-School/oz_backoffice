# 231. 휴가 신청 VA-1: 테이블·권한·단위기간·휴가 수 계산

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 결정: decisions V1~V12 (V12 이번 PR에서 확정)
- 계획: `docs/implement_plans/vacation.md` VA-1

## 배경

수강생 휴가 신청(원본 `prev_tools/vacation`) 이전의 첫 백엔드 PR이다. 이후 VA-2(수강생 신청 API)와 VA-3(운영진 처리)이 쓸 테이블·권한·규칙만 먼저 만든다. API는 없다.

## 구현 내용

- **규칙** `contexts/attendance/domain/vacation.py`
  - `unit_periods(개강일, 종료일)`: 달력 기준 1개월 단위기간(V5). N번째 끝 = 개강일의 일을 N개월 뒤로 옮긴 날의 전날, 그 일이 없는 달이면 그 달 말일, 종료일을 넘지 않음, 남은 1개월 미만도 하나.
  - `earned_on(단위기간, 날짜)`: 그 날짜 전에 끝난 단위기간 수 = 쓸 수 있게 생긴 휴가 수.
  - `training_days`: 수업 요일 − 공휴일 − 휴강일(출결 감시일과 같은 판단).
  - `check_new_request`: 시작일 어제(또는 개강일)부터·기수 종료일까지·훈련일 1일 이상·활성 신청과 기간 겹침(409 `vacation_overlap`)·날짜마다 `그날 이하 활성 휴가일 ≤ 생긴 휴가 수`(`vacation_not_earned`). 승인 대기도 센다.
  - `VacationRequest` 엔티티, 상태 `PENDING·APPROVED·REJECTED·CANCELED`, 사유 정리(선택 200자), 리포지토리 Protocol.
- **테이블** `vacation_requests` (마이그레이션 80, `infrastructure/models/vacation.py`): 시작·종료일만 저장(V12 ②), 서명 이미지·PDF S3 키, 승인·반려 시각·처리자·반려 사유, 취소 시각, HRD 처리 완료 시각·처리자.
  - CHECK: 상태 값, 시작 ≤ 종료, 빈 사유 금지, 반려 ⇔ 반려 사유, 대기는 처리 시각 없음·승인·반려는 있음, 취소 ⇔ 취소 시각, HRD 처리 완료는 승인 또는 승인 뒤 취소만.
  - `EXCLUDE USING gist (student_id =, daterange(start, end, '[]') &&) WHERE status IN (PENDING, APPROVED)`: 활성 신청 기간 겹침을 DB에서도 막는다(V7).
- **저장소** `infrastructure/vacations.py` `TortoiseVacationRequestRepository` (add·get(잠금)·of_student).
- **권한** `attendance.vacation.read`·`.manage` (출결 감시 그룹, 기수에 속함, 개발 시드 조교 이상).
- DBML `vacation_requests`.

## 주요 결정 (사용자)

- 테이블은 공통 신청 구조 대신 **휴가 신청 전용**(신청은 휴가 · 일정 불참 공유 · 공가 세 가지로 나눔, V1 변경).
- 날짜 행 테이블 없이 **한 테이블**, 훈련일은 **시작·종료일만 저장**하고 그때 설정으로 다시 센다.
- 출결 설정이 없는 기수는 **기본값**(월~금), 코드는 **attendance 컨텍스트**.

## 발견한 문제와 해결

- 1/31 개강의 3번째 단위기간을 처음 테스트에서 4/29까지로 잘못 적었다. 규칙(그 달에 그 일이 없으면 그 달 말일)대로면 3/31~4/30이 맞아 기대값을 고쳤다.
- `aerich downgrade`가 확인 질문을 기다려 멈췄다. `yes |`로 답해 되돌리기·다시 적용을 확인했다.

## 검증

- 개발 DB: `aerich upgrade` → `aerich migrate`(No changes detected) → `downgrade -v 80` → `upgrade`, 제약 6개 확인.
- DBML 파서(@dbml/core 11) 통과.
- `ruff check`·`ruff format --check`·`mypy`·`mypy tests`·`lint-imports`(13개 계약)
- `pytest` 전체 2,018개 통과 (새 단위 테스트 15개 `test_vacation.py`, 통합 테스트 15개 `test_vacation_store.py`, 권한 수 59 → 61)

## 남은 작업

- VA-2 수강생 신청·취소·서명·PDF API (시작 전 확인: PDF 라이브러리, '휴가 당일까지' 취소 기준일)
- VA-3 운영진 승인·반려·HRD 처리·알림·출결 연결

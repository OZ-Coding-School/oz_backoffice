# 232. 휴가 신청 VA-2: 하루 단위 저장과 수강생 신청·취소·PDF API

- 상태: PR 진행 중
- 관련 PR: (PR을 만든 뒤 기록)
- 결정: decisions V13, B18 (V8·V12 ①②③ 보완·변경)
- 계획: `docs/implement_plans/vacation.md` VA-2
- 이전 기록: [231 VA-1](231_vacation_va1_model.md)

## 배경

VA-1은 신청 한 건을 한 행(시작·종료일)으로 두었다. VA-2를 시작하며 사용자가 **여러 날 휴가를 하루 단위로 쪼개 저장하고 하루씩 취소**하도록 정했다. 승인·반려는 신청 묶음 단위, 같이 취소한 날은 취소 묶음 하나다. 휴가 수는 신청할 때 미리 빼고, 취소하면 HRD에 반영된 날만 운영진의 HRD 처리 완료 때 돌려준다(V13). 이 구조 위에 수강생 신청·조회·취소·휴가신청서 PDF API를 만든다.

## 구현 내용

- **규칙** `contexts/attendance/domain/vacation.py`
  - 신청 묶음 `VacationRequest` 안에 하루 휴가 `VacationDay`(ACTIVE·CANCELED·REJECTED)와 취소 묶음 `VacationCancellation`(`requires_hrd`, HRD 처리 완료, `refund_pending`).
  - `cancel_days`: 승인 대기·승인 신청의 사용 중인 날만, **그날까지**(한국 날짜) 취소. 승인·HRD 처리 완료된 신청이면 `requires_hrd`. 남은 날이 없으면 신청 묶음 CANCELED.
  - 차감되는 날 = 사용 중 + 반납 대기. `check_new_request`는 같은 날 사용 중 휴가(409), 그리고 **신청 첫 날 이후 모든 날짜**에서 그날까지 차감되는 날 ≤ 생긴 휴가 수를 본다.
  - `vacation_balance`: 단위기간, 과정 전체·오늘까지 생긴 휴가, 사용 중·승인 대기·반납 대기·남은 휴가, 어제 ~ 기수 종료일 훈련일마다 하루만 신청할 때의 상태(AVAILABLE·OCCUPIED·NOT_EARNED).
- **테이블** (마이그레이션 81): `vacation_days`(신청 묶음 × 날짜 유일, 같은 수강생 × 날짜 ACTIVE 하나 부분 유니크 `uq_vacation_days_active_date`, 상태·취소 묶음 CHECK)·`vacation_cancellations`(HRD 처리 완료는 `requires_hrd`일 때만). `vacation_requests`의 기간 겹침 EXCLUDE는 삭제. DBML 함께.
- **저장소** `infrastructure/vacations.py`: 하루 휴가·취소 묶음을 IN 쿼리 두 번으로 함께 읽음, 같은 날 충돌은 409로 바꿈, 수강생별 advisory lock(`pg_advisory_xact_lock`)으로 신청 검사·저장 직렬화, 신청한 본인 목록 id 커서.
- **서비스** `application/vacations.py` `StudentVacationService`: 수강 중 확인(V2) → 검사 → reportlab PDF(스레드) → S3에 서명·PDF 업로드 → 잠금 안에서 다시 검사·저장, 실패하면 올린 파일 삭제. 조회·취소·PDF 링크는 신청한 본인만(404).
- **학사 정보** `composition/attendance_cohorts.py`: `vacation_student`(명단의 본인 수강 등록·이름·생년월일·수강 중), `vacation_cohort`(개강·종료일, PDF 훈련과정·차수는 HRD 과정 이름·회차, 없으면 과정 이름·기수).
- **PDF** `integrations/pdf/vacation_form.py`: 원본 A4 양식(머리글·제목·표·신청 사유 줄바꿈·신청 문구·작성일·신청자 + 서명), 원본 파일 이름 `YYYYMMDD_과정_N기_이름_휴가신청서.pdf`, `is_png`(PNG·2,000px까지·열리는지). 글꼴 Noto Sans KR Regular·Bold TTF와 OFL 라이선스 포함.
- **S3** `S3Storage.put`(서버가 만든 파일 올리기).
- **API** `presentation/vacation_router.py` `/me/vacations`: `GET /summary?cohort_id=`, `GET ?cohort_id=&cursor=&limit=`, `POST`(multipart `cohort_id`·`start_date`·`end_date`·`reason`·`signature`), `GET /{id}`, `POST /{id}/cancel {dates}`, `POST /{id}/pdf-link`.
- 의존성 `reportlab`·`python-multipart`, mypy 무시 목록에 `reportlab.*`. 프론트 `openapi.json`·`schema.gen.ts` 갱신.

## 주요 결정 (사용자)

- 여러 날 휴가는 **하루 단위 저장**, 승인·반려는 **신청 묶음**, 취소는 **날짜 골라 즉시**·같이 취소한 날이 **취소 묶음**.
- 휴가 수는 **신청 때 선차감**(V6 유지). 취소는 **HRD 반영 여부로 나눔** — HRD 처리 완료된 승인의 날은 취소 묶음 HRD 처리 완료 때 반납, 그 밖은 바로 반납. 취소한 날짜는 **바로 비움**.
- PDF는 **reportlab**, 글꼴 **Noto Sans KR TTF 포함**, 서명은 **multipart PNG 500KB**, 취소 기한은 **그날까지**, 목록은 **커서**, PDF 링크 **10분**.

## 발견한 문제와 해결

- VA-1의 휴가 수 검사는 **새로 신청한 날짜에서만** 그날까지의 수를 봤다. 뒤 날짜에 이미 신청한 휴가가 있으면 앞 날짜 신청이 그 휴가를 모자라게 만들 수 있었다(예: 3번째 단위기간에 2개를 쓴 뒤 2번째 단위기간 날을 신청). 신청 첫 날 이후 모든 날짜를 보게 고치고 테스트를 더했다.
- 제목에 쓴 reportlab 텍스트 객체의 글자 간격이 캔버스 상태로 남아 표 글자가 모두 벌어졌다. 띄어 쓰는 글자는 한 글자씩 그리게 바꿨다.
- 서비스에서 Tortoise `IntegrityError`를 직접 잡지 않도록 같은 날 충돌을 저장소에서 409로 바꾼다.

## 검증

- 개발 DB: `aerich upgrade` → `aerich migrate`(No changes detected) → `downgrade -v 81` → `upgrade`.
- DBML 파서(@dbml/core 11) 통과 (64개 테이블).
- PDF를 직접 만들어 화면으로 원본 양식과 비교(긴 사유 줄바꿈 포함).
- `ruff check`·`ruff format --check`·`mypy`·`mypy tests`·`lint-imports`(13개 계약)
- `pytest` 전체 통과 (도메인 22개, 통합 저장 13개·S3 `put`, API 6개, PDF 2개)

## 남은 작업

- VA-3 운영진 승인·반려·HRD 처리 완료(승인 신청 묶음·취소 묶음)·알림·출결 연결.
- 운영진이 HRD에 등록했지만 [HRD 처리 완료]를 누르기 전에 수강생이 취소하면 'HRD 처리 필요 없음'으로 분류된다. VA-3 운영진 화면에서 신청의 취소 내역을 함께 보여 알아채게 한다.
- 마이그레이션 81을 되돌리면 EXCLUDE를 다시 거는데, 그사이 같은 기간에 활성 신청이 여러 건 생겼으면 실패한다(운영 데이터 전이라 영향 없음).

# 208. 출결 정정 요청 출결 여러 개·요청 시각·메모 없앰

- 상태: PR 진행 중
- 관련 PR: (PR 번호)
- 관련 결정: `docs/decisions.md` **T71** (T56 ⑤·⑦, T63 ⑦·⑬, T70 ④ 일부 변경)
- 이전 기록: [193](193_attendance_correction.md), [207](207_attendance_student_detail.md)

## 배경
FA-4 수강생 출결 상세 화면(#356)의 '출결 정정 완료' 폼을 보고 사용자가 정했다. 지각·외출·조퇴는 하루에 함께 생길 수 있으니 여러 개를 고르고, 출석·결석만 혼자 고른다. 정정 기록에는 '어떤 출결로 처리했는가'와 '왜'만 남기고 요청 시각과 메모는 뺀다.

## 구현 내용
- `domain/correction.py`
  - `CorrectionRequest(codes, reason)`: 코드 묶음(겹침을 없애 코드 순)과 사유.
  - 검사: 비면 `attendance_correction_code_required`, 없는 코드면 `attendance_correction_code_invalid`, 출석·결석이 다른 코드와 함께면 `attendance_correction_code_combination`.
  - `Correction.memo`를 없앴다. `update`는 반영 대기만 받고 반영됨·미반영은 `attendance_correction_not_editable`.
  - `matches`: HRD 코드가 요청 코드 중 하나면 반영됨. 시각은 보지 않는다.
  - `request_label`: 코드 이름을 `·`로 잇는다(예: '지각·조퇴').
- `application/correction.py`: 만들기·고치기에서 메모 인자 제거. 수정 DM(A-15)은 코드 묶음이 바뀔 때만. 감사 로그 스냅샷은 `requested_codes`·`reason`.
- 모델·마이그레이션 70: `attendance_corrections.requested_codes VARCHAR(2)[]`.
  - 기존 `requested_code`를 한 개짜리 배열로 옮기고, `requested_code`·`requested_entry_minute`·`requested_exit_minute`·`memo` 칸을 삭제했다.
  - `check_attendance_corrections_values`: 하나 이상, 01~05만, 둘 이상이면 01·02 없음.
  - 내리기는 첫 코드를 `requested_code`로 되돌린다.
- `presentation/correction_router.py`
  - 요청·응답 `requested_codes`(만들 때 필수, 1개 이상).
  - `requested_*_minute`·`memo` 제거.
  - PATCH는 `requested_codes`·`reason`·`history_ids`만 받고, null은 보내지 않은 것과 같다.
- `domain/student_dm.py`: 시험 DM 수정 예시의 이전 요청 출결을 '지각·조퇴'로 바꿨다.
- `docs/database_schema_v2.dbml`: 칸·CHECK 갱신.
- `apps/frontend/openapi.json`·`src/api/schema.gen.ts` 다시 생성.

## 주요 결정 (사용자)
- 여러 개를 고르면 HRD 코드가 그중 하나일 때 반영됨으로 본다.
- 요청 시각·메모 칸은 같은 PR에서 삭제한다(기존 값은 버린다).

## 검증
- 단위:
  - 코드 정렬·중복 제거, 조합 오류(01+03·02+05·01+02), 빈 목록·없는 코드.
  - 여러 코드 반영 비교, 시각 무시.
  - 반영됨·취소 수정 막힘, DM 라벨 '지각·조퇴'.
  - 재조회 반영(지각·조퇴 요청을 조퇴로 반영).
- 통합: 배열 CHECK 위반 경우, 저장·조회 왕복.
- API: 만들기 코드 순 응답·메모 없음, 조합 422, 빈 목록 422, 수정, 권한(사유 수정), 만들 때·수정 DM 라벨.
- 마이그레이션 70: 올리기 → `aerich migrate` 변경 없음 → 내리기 → 올리기. 개발 DB 기존 정정 3건이 한 개짜리 배열로 옮겨졌다.
- DBML 파서(`@dbml/core` 11.1, dbmlv2) 통과.
- 전체: ruff·mypy·mypy tests·lint-imports·pytest 2035 통과.

## 남은 작업
- 프론트엔드 FA-4(#356)에서 여러 개 고르기·요청 시각·메모 입력 삭제.

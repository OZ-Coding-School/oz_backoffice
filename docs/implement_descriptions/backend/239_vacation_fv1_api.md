# 239. 휴가 신청 FV-1 보완 백엔드: 신청서 값·휴가 현황 칸·기간 확인·휴가신청서 PDF 맞춤

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 결정: [V19·V20](../../decisions.md)
- 이전 기록: [238 VA-3c-2 백엔드](238_vacation_va3c2_monitoring_exclusion.md)

## 배경

FV-1 수강생 휴가 신청 화면을 Figma로 확정했다(V19: 4단계 위저드 종류 선택 → 날짜 선택 → 사유 입력 → 확인 및 서명, 신청 완료 화면, 신청 내역 메뉴 없음). 화면에 필요한 값과 원본에 맞춘 휴가신청서 PDF를 화면 PR보다 먼저 백엔드에서 준비한다(V20).

## 구현 내용

- 신청서 값 `GET /me/vacations/form?cohort_id=` (`presentation/vacation_router.py`, `application/vacations.StudentVacationService.form`)
  - `name`·`birth_date`(명단), `course_name`(HRD 과정 이름, 없으면 과정 이름)·`cohort_number`(HRD 회차, 없으면 기수), `written_on`(오늘, 한국 날짜), `default_reason`('개인 사정으로 인한 휴가'). PDF와 같은 출처다.
  - 현황과 같이 그 기수 수강 중인 본인만(아니면 403 `vacation_not_enrolled`).
- 휴가 현황 칸 (`GET /me/vacations/summary`, `domain/vacation.vacation_balance`)
  - `approved_count`: 사용 = 승인된 사용 중인 날 + 반납 대기.
  - `unused_count`: 미사용 = 오늘까지 생긴 휴가 − 사용 중(승인 대기·승인) − 반납 대기, 0 아래는 0.
  - `next_earn_date`: 다음에 휴가가 생기는 날 = 오늘이 속한(개강 전이면 첫) 단위기간이 끝난 다음 날(`next_earn_date()`). 마지막 단위기간은 기수 종료일에 끝나 그 휴가를 쓸 수 없으므로 null.
- 기간 확인 `POST /me/vacations/check {cohort_id, start_date, end_date}` (`StudentVacationService.check`)
  - 신청과 같은 `check_new_request`로 검사하고 `days`(휴가로 쓰는 훈련일)·`day_count`를 돌려준다. 저장·파일 없음. 막히면 신청과 같은 오류 코드(`vacation_overlap` 409, `vacation_not_earned`·`vacation_no_training_day`·`vacation_start_too_early` 등 422).
- 휴가신청서 PDF (`integrations/pdf/vacation_form.py`)
  - 표의 값은 칸 가운데 정렬. 표 행은 `form_rows()`로 뽑았다.
  - 차수는 'N 차수'(예전 'N기 차수').
  - 서명 칸 `signature_box()`: 신청자 이름 끝 ~ 표 오른쪽 테두리(양쪽 2pt 띄움)라 이름을 가리지 않고 가운데는 '(인)' 가운데와 거의 같다. 높이 36pt, 글자 가운데보다 9pt 위. 이미지는 비율을 지켜 칸 가운데에 넣는다.
- 사유 200자(V20 ④)는 이미 도메인 `clean_reason`이 검사한다(넘으면 422 `vacation_reason_too_long`). 요청 Form의 1,000자는 앞뒤 공백까지 받는 상한이라 그대로 두고 주석을 달았다.
- `openapi.json`·`schema.gen.ts`를 다시 만들었다. 마이그레이션 없음.

## 주요 결정

- V19: FV-1 화면 확정(출결 메뉴 내 출결현황 · 신청하기, 신청 내역은 내 출결현황 달력의 고른 날로(FV-1b), 4단계 위저드, 이름 정자 서명, 신청 완료 화면).
- V20: 미리보기는 화면이 양식을 그리고 값은 새 `GET /me/vacations/form`, 휴가 현황 칸 세 개, 기간 확인 API, 사유 200자, PDF 가운데 정렬·'N 차수'·(인) 서명, 백엔드 PR 하나.

## 발견한 문제와 해결

- 서명 칸 폭을 '(인) 가운데 ~ 이름 끝 거리의 두 배'로 잡으니 30pt밖에 안 돼 서명이 글자보다 작게 들어갔다. 오른쪽은 표 테두리까지 비어 있으므로 칸을 이름 끝 ~ 테두리로 넓혔다(가운데는 (인) 가운데에서 3pt 안쪽 차이).

## 검증

- 단위: `test_vacation.py`(`test_balance`에 사용·미사용·다음 지급일, `test_next_earn_date` 개강 전·단위기간 끝날·마지막 단위기간 null, `test_balance_approved_and_unused_count`), `test_vacation_pdf.py`(`form_rows` 'N 차수', 서명 칸이 이름 끝 뒤·테두리 안·글자 위).
- API: `test_my_vacations.py`(현황 새 칸, `test_form_values` 값·403·401, `test_check_range_without_saving` 주말 뺀 훈련일·저장 없음·오류 코드).
- 표본 PDF를 그려 값 가운데 정렬·'7 차수'·서명 위치를 눈으로 확인했다.
- ruff·mypy·lint-imports·pytest(통합 포함, 2,101 passed) 통과. 프론트 typecheck·format 통과.

## 남은 작업

- FV-1 화면 PR(위저드·완료 화면·메뉴, 목데이터).
- FV-1b 내 출결현황(Figma부터).

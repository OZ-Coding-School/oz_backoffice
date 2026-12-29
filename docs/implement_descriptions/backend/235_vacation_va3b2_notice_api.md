# 235. 휴가 신청 VA-3b-2 백엔드: 발송 이력·알림 미리보기·시험 발송에 휴가 종류

- 상태: 완료
- 관련 PR: #392
- 결정: decisions V16 (V15 이어서)
- 계획: `docs/implement_plans/vacation.md` VA-3b-2
- 이전 기록: [234 VA-3b-1](234_vacation_va3b1_notices.md)

## 배경

VA-3b-1로 휴가 알림(Slack 2종·DM 4종)을 출결 발송 큐로 보내게 됐다. 하지만 발송 이력에서 휴가 Slack 알림의 해당 인원이 비어 있었고, 알림 미리보기·시험 발송은 휴가 종류를 막아 두었다(422 `attendance_notice_kind_unsupported`). Figma 초안('Admin - 출결' VA-3b-2)을 확정한 뒤, 화면 PR 앞에 필요한 API를 이 PR에서 연다(V16 ①).

## 구현 내용

- **발송 이력** `infrastructure/delivery_log.py`
  - 목록·건수·단건 쿼리에 `LEFT JOIN vacation_requests`를 더하고 수강생을 `coalesce(발송 행, 근거 히스토리, 휴가 신청)`으로 정한다. 그래서 휴가 Slack 알림의 해당 인원은 신청한 수강생이고 이름 검색에 걸린다(V16 ②).
  - 휴가 Slack 알림에 보낸 메시지(`message.slack`)가 없으면 보낼 예정이던 문구(`message.draft`)를 `slack`으로 돌려준다. 목록 내용 칸·패널 '보낸 문구'가 그 문구를 보이고, 문구 검색도 그 문구에서 찾는다(V16 ③). 출결 알림은 그대로다.
- **예시 문구** `domain/notice_samples.py`
  - `sample_slack`·`sample_dm`이 휴가 종류면 `vacation_notices`의 실제 발송 문구 함수에 예시 값을 넣는다. 날은 오늘 다음 평일 이틀(`sample_vacation_days`), 사유 '병원 진료', 잔여 1일(취소는 2일), 반려 사유·운영진 취소 사유 예시, 반납은 0일 → 2일.
  - 링크는 `sample_link`: 휴가 알림은 그 기수 휴가 신청 화면 `vacations_url`(`/admin/attendance/vacations?cohort=`), 그 밖은 출결 실시간 현황.
- **미리보기·시험 발송** `application/notice_previews.py`
  - 미리보기는 Slack 알림 종류·DM 종류 전체(Slack 8종·DM 15종, 휴가가 맨 뒤)를 만든다. 휴가 Slack 태그는 조교 + 매니저(V15 ⑥).
  - 휴가 종류를 막던 `_attendance_kind`(422)를 없앴다. 시험 발송은 출결 알림과 같다: Slack은 과정 알림 채널로 `[테스트]`·태그 없음, DM은 요청한 운영진 본인에게 `[테스트]`(V16 ⑤).
- 마이그레이션·응답 스키마 변경 없음. 프론트엔드 `openapi.json`도 바뀌지 않는다.

## 주요 결정 (사용자 결정)

- 화면은 Figma 초안 먼저, PR은 백엔드 API → 화면 (V16 ①).
- 해당 인원은 신청한 수강생 (V16 ②).
- 보내지 못한 휴가 알림은 보낼 예정이던 문구를 보인다 (V16 ③).
- 시험 발송은 출결 알림과 같게 (V16 ⑤).

## 검증

- 단위 `tests/unit/attendance/test_notice_samples.py`: 예시 휴가 날(주말 건너뜀), 링크, 휴가 Slack 2종 문구·시험 제목, 휴가 DM 4종 문구.
- 단위 `tests/unit/attendance/test_notice_previews.py`: 미리보기가 모든 종류(휴가 포함)를 만들고 휴가 Slack은 조교 + 매니저 태그·휴가 신청 화면 링크, 휴가 Slack 시험 발송은 태그 없이 `[테스트]`·휴가 신청 화면 링크.
- API `tests/api/test_attendance_notice_previews.py`: 미리보기 Slack 8종·DM 15종·휴가 신청 상세 보기 주소, 휴가 Slack 시험 발송 2종(console), 휴가 승인 DM 시험 발송.
- API `tests/api/test_vacation_notices.py`: 전송 실패한 새 휴가 신청 알림이 발송 이력에서 해당 인원 '김오즈'·보낼 예정이던 문구 미리보기·이름/사유 검색·단건 `slack`으로 보인다.
- ruff·mypy·lint-imports·pytest(통합 포함, 2,076 passed) 통과, CI 통과 후 병합.

## 남은 작업

- VA-3b-2 화면: 출결 설정 '세부 알림 설정'의 '휴가' 묶음, 발송 이력의 휴가 종류 이름.
- VA-3c 출결 연결, FV-1·FV-2 화면.

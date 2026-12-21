# 210. 오늘 일정 응답에 정상 퇴실 시작 시각

- 상태: 완료
- 관련 PR: (PR 번호)
- 관련 결정: `docs/decisions.md` T35·T45 (퇴실은 종료 10분 전부터 정상)
- 이전 기록: [206](206_attendance_live_status.md), [207](207_attendance_student_detail.md)

## 배경
실시간 현황의 오늘 일정 막대와 수강생 출결 상세의 하루 흐름에서 '퇴실' 구간이 수업 종료부터 그려졌다. 사용자가 퇴실은 종료 10분 전부터 가능하다고 짚었다. 이 기준(`QR_GRACE`)은 서버 규칙이라 화면이 계산하지 않도록 응답에 넣었다.

## 구현 내용
- `presentation/live_router.py` `LiveScheduleResponse.normal_checkout_from`: `DaySchedule.normal_checkout_from`(종료 − 10분). 실시간 현황(`GET …/attendance/live`)과 수강생 하루(`GET …/attendance/students/{id}/days/{date}`)가 함께 쓴다.
- 생성 타입과 화면 테스트·E2E 고정값에 칸을 더했다. 막대는 FA-4(#356)에서 고친다.

## 검증
- API: 실시간 현황 일정에 `normal_checkout_from` 18:40.
- 전체: ruff·mypy·mypy tests·lint-imports·pytest 2036 통과. 프론트 typecheck·lint 통과.

## 남은 작업
- 없음.

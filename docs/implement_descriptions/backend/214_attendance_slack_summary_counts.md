# 214. 출결 Slack 아침 요약을 유형별 건수로

- 상태: 완료
- 관련 PR: (PR 번호 기록 예정)
- 관련 결정: `docs/decisions.md` **T76** (T59 ②·T74 ⑤ 변경)
- 이전 기록: [196](196_attendance_morning_summary.md), [213](213_attendance_slack_alert_lines.md)

## 배경
아침 요약은 수강생마다 섹션 블록을 두고 확인 대기를 모두 나열해, 대기가 많은 날 메시지가 매우 길어진다. 사용자가 유형별 건수만 보내기로 정했다.

## 구현 내용
- `domain/summary.py` `render_summary`: 즉시 알림(T75)과 같은 한 블록 줄 목록 + 초록 [확인 필요 보기 ↗].
  - `📋 *출결 아침 요약*  @태그` / `*과정 이름 N기 · 날짜*` / `• 확인 대기: N건 (수강생 M명)` / `• 유형 N · …`(`ALERT_TITLES` 순서) / `• 지난 미확인: N건 (최근 7일)`.
  - 대기 없음이면 '• 확인 대기: 없음', 지난 미확인도 없으면 '✅ 특이사항 없음'(초록 띠).
  - 수강생 이름·사유를 쓰지 않아 `SummaryContext`의 `student_names`·`break_limit_minutes`와 `MAX_STUDENTS`를 지웠다.

## 주요 결정 (사용자)
- T76: 유형별 건수만(이름 없이).

## 검증
- AH 7기 과정 알림 채널에 시험 아침 요약을 보냈다.
- 단위: 유형별 건수·수강생 수·블록 2개(대기가 많아도), 발송 서비스의 요약 줄·특이사항 없음.
- ruff·mypy·lint-imports·pytest 통과.

## 남은 작업
- 없음

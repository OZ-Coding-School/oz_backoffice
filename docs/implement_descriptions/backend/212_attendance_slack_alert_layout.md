# 212. 출결 Slack 알림을 색 띠 카드로

- 상태: 완료
- 관련 PR: (PR 번호 기록 예정)
- 관련 결정: `docs/decisions.md` **T74** (T58 ②·T59·T70 모양 변경)
- 이전 기록: [194](194_attendance_slack_alert.md), [196](196_attendance_morning_summary.md)

## 배경
출결 Slack 즉시 알림이 '🟠 유형 · 이름 (AH 7기)' 한 줄 + 흐린 근거 줄로만 되어 있어 읽기 어려웠다. 사용자가 휴가 신청 알림처럼 왼쪽 색 띠가 있고 줄이 나뉜 카드 모양을 원했다.

## 구현 내용
- `integrations/slack/client.py`: `post_message`·`update_message`가 `color`를 받는다. 색이 있으면 블록을 `attachments=[{color, fallback, blocks}]` 안에 넣고 위 `text`는 보내지 않는다(위 글은 첨부 위에 그대로 보여서). 알림·검색용 글은 `fallback`.
- `domain/messaging.py` `SlackPoster`, `infrastructure/messaging.py`(Slack·console): `post`·`update`에 `color`.
- `domain/alerts.py`:
  - `SlackMessage.color`, `PENDING_COLOR`(주황)·`DONE_COLOR`(초록).
  - `render`: 제목 줄(이모지·유형·조교 태그) → 굵은 `과정 이름 N기 | 수강생` → 흐린 발생 시각 → 굵은 라벨 근거(`evidence_label`: 카메라 OFF·ZEP 퇴실·내용) → [상세 보기 ↗](확인 대기는 primary).
  - 처리 뒤: 초록 띠, `✅ *유형* · 처리 완료`, `*처리:*` 줄, 버튼은 기본색.
- `domain/summary.py`: 같은 색 띠, 제목 줄에 날짜와 조교·매니저 태그(따로 있던 '담당:' 줄 없앰), 굵은 기수 줄, primary [확인 필요 보기 ↗]. 확인할 것이 있으면 주황, 특이사항 없음이면 초록.
- `application/alert_sender.py`: `cohort_label`(과정 이름 + 기수, 이름이 없으면 코드), 보내기·고치기에 색을 넘긴다. `AttendanceCohort.bootcamp_name`(`composition/attendance_cohorts.py`).

## 주요 결정 (사용자)
- T74: 기수는 과정 이름으로, 처리 뒤는 초록 띠 + 텍스트·이모지로 처리 완료 표시, 아침 요약도 함께, [상세 보기]는 초록.

## 발견한 문제와 해결
- 색 띠는 Slack 첨부에만 있어 블록을 첨부 안에 넣었다. 첨부 안 멘션이 알림을 보내는지는 문서로 확인하지 못해 실제 채널 시험으로 확인한다(남은 작업).

## 검증
- 단위: 즉시 알림 확인 대기·처리 뒤·근거 라벨, 아침 요약 색·제목 줄, 발송·고치기에 색 전달, Slack 클라이언트 첨부 본문(위 `text`·`blocks` 없음).
- ruff·mypy·lint-imports·pytest(2039) 통과.

## 남은 작업
- 실제 과정 알림 채널에서 모양과 첨부 안 멘션 알림을 확인한다(외부 발송이라 사용자 확인 뒤).

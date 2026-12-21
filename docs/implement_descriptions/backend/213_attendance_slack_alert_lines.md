# 213. 출결 Slack 즉시 알림을 한 블록 줄 목록으로

- 상태: 완료
- 관련 PR: (PR 번호 기록 예정)
- 관련 결정: `docs/decisions.md` **T75** (T74 ②③ 변경)
- 이전 기록: [212](212_attendance_slack_alert_layout.md)

## 배경
#361의 색 띠 카드를 실제 채널에 보내 보니, 줄마다 블록을 나눠 줄 간격이 넓고 Slack이 '더 보기'로 접어 [상세 보기]가 바로 보이지 않았다. 사용자가 제목 · 대상자 · 항목 줄 양식을 정했다.

## 구현 내용
- `domain/alerts.py`:
  - `render`: 색 띠는 그대로, 한 섹션 블록(줄바꿈) + [상세 보기 ↗] 버튼.
    - 확인 대기: `⚠️ *유형 알림*  @조교` / `*과정 이름 N기 수강생*` / `• N월 경고 누적: 3회`(1회 휴식 초과만) / `• 사유: …`.
    - 처리 완료: `✅ *[처리완료] 유형 알림*`, `• 처리일시: 날짜 시각 (@처리자 또는 이름)`, 조기 퇴실로 이어진 건은 `(조기 퇴실로 이어짐)`.
  - `ALERT_TITLES`(1회 휴식 초과는 '휴식 초과'), `reason`(사유 줄), `AlertContext.checked_by_slack_id`.
  - 더 쓰지 않는 `evidence`·`evidence_label`·`processed_line`·`is_exit_check`를 지웠다.
- `application/alert_sender.py`: `AlertDirectory.staff_member`로 처리자의 Slack 멤버 ID를 찾는다(구현은 이미 있던 `composition/attendance_cohorts.py`).

## 주요 결정 (사용자)
- T75: 첫 줄은 알림 종류와 태그만, 대상자는 둘째 줄, 'N월 경고 누적', 처리 내용은 넣지 않고 처리일시만, 처리자는 Slack 태그(없으면 이름), 색 띠 유지.

## 검증
- 실제 과정 알림 채널(AH 7기)에 확인 대기·처리 완료 시험 메시지를 보내 사용자가 확인했다.
- 단위: 사유 줄(유형별), 확인 대기·처리 완료 줄, 경고 누적·경고 취소, 처리자 태그·이름·조기 퇴실, 발송 서비스의 처리자 태그.
- ruff·mypy·lint-imports·pytest(2038) 통과.

## 남은 작업
- 아침 요약 양식(길어지는 문제)은 다음 작업에서 정한다.

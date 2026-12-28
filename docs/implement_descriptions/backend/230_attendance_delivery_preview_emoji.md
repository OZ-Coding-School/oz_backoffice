# 230. 출결 발송 이력 내용 칸에서 제목 그림 문자 빼기

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 결정: decisions T97 ⑥
- 이전 기록: [229 출결 발송 이력 API](229_attendance_delivery_log_api.md)

## 배경

FA-6 발송 이력 화면(#385)을 실제 데이터로 보니 Slack 알림 행의 '내용' 칸이 '⚠️ 1일 휴식 제한 초과 알림 · …'처럼 제목 줄 그림 문자로 시작했다. Figma 초안에는 없던 모양이라 사용자에게 물었고, Slack 메시지에는 그대로 두되 웹 화면 내용 칸에서는 빼기로 했다.

## 구현 내용

- `domain/delivery_log.py` `_slack_lines`: Slack 블록의 각 줄 **맨 앞** 그림 문자(⚠️·✅·📋 등 `U+1F000~1FAFF`·`U+2600~27BF`와 변형 선택자)를 뺀다. 줄 가운데 그림 문자(예: '결정: ✅ 경고 처리')는 그대로 둔다.
- 보낸 Slack 메시지(`message.slack`)와 패널의 메시지 모양은 바뀌지 않는다. 바뀌는 것은 목록·단건 응답의 `preview` 한 줄뿐이다.

## 검증

- `ruff check`·`ruff format --check`·`mypy`·`mypy tests`·`lint-imports`(13개 계약)
- `pytest` 전체 1,988개 통과 (새 테스트 `test_slack_preview_drops_leading_emoji_only`, 기존 미리보기 기대값 두 곳 수정)

## 남은 작업

- 없음

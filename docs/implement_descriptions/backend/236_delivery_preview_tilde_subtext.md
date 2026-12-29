# 236. 발송 이력 내용 칸: 날짜 범위 `~`·Discord 작은 글씨 줄

- 상태: PR 진행 중
- 관련 PR: (작성 예정)
- 결정: 없음 (버그 수정, T97 미리보기 규칙 그대로)
- 이전 기록: [229 발송 이력 API](229_attendance_delivery_log_api.md), [235 VA-3b-2 백엔드](235_vacation_va3b2_notice_api.md)

## 배경

VA-3b-2 화면 확인용 목데이터를 넣고 보니 발송 이력 '내용' 칸 한 줄(`domain/delivery_log.preview`)에서 두 가지가 틀렸다.

- 꾸밈 글자를 빼는 정규식이 `~`를 모두 지워서 휴가 날짜 범위 `12/30(수) ~ 12/31(목)`이 `12/30(수) 12/31(목)`으로 보였다.
- Discord 작은 글씨 줄 `-# - …`이 `# - …`으로 남았다.

## 구현 내용

- `domain/delivery_log.py`
  - `_MARKS`: `~`는 바로 옆이 공백이 아닐 때(취소선 `~글~`·`~~글~~`)만 뺀다. 날짜 범위 ` ~ `는 둔다.
  - `_dm_lines`: 줄 앞 `-# `를 떼고 글만 남긴다.
- 테스트 `tests/unit/attendance/test_delivery_log.py`: 날짜 범위 `~` 유지·취소선 제거(Slack·DM), 작은 글씨 줄.

## 검증

- ruff·mypy·lint-imports·pytest(통합 포함, 2,078 passed) 통과.

## 남은 작업

- 없음.

# 127. 채팅 안내에 예약 요약 (BE-8d, A128 보완)

- 상태: 완료
- 관련 PR: (PR 번호 기록 예정)
- 관련 결정: `docs/decisions.md` A129, F112
- 이전 기록: [126. 채팅 안내 메시지에 안내 정보 (BE-8c, F112 선행)](126_chat_notice_meta.md)

## 배경
안내 카드를 확인하다 보니 메시지 글을 ` · `로 잘라 그려서 '60분'에 라벨이 없고, 희망 일시가 쉼표로 이어지고, 신청자가 보이지 않았다. 글 형식에 기대면 형식이 바뀔 때 카드가 깨진다. 사용자가 카드를 예약 데이터로 그리기로 했다(A129).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/presentation/chat_router.py` | `NoticeResponse`에 `topic`·`duration`·`desired_times`·`requester_name`·`session_starts_at`·`session_ends_at`·`record_duration_minutes`·`reject_reason`·`cancel_reason` (지금 값, 이미 묶어 읽는 신청·세션·신청자에서) |
| 프론트 | `openapi.json`·`schema.gen.ts` 갱신 |
| 테스트 | API 테스트에서 요약 값 확인 |

## 주요 결정
- A129: 메시지 `body`는 그대로 남긴다(방 목록 미리보기, 예전 화면).

## 발견한 문제와 해결
- 백엔드 코드를 고칠 때마다 로컬 `api`가 다시 시작하다 채팅 SSE 연결 때문에 멈춘다(기록 frontend/76). 이번에도 컨테이너를 다시 시작했다.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 999개 통과. CI 통과 후 병합.

## 남은 작업
- 안내 카드 화면을 예약 데이터로(F112).

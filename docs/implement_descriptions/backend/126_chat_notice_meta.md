# 126. 채팅 안내 메시지에 안내 정보 (BE-8c, F112 선행)

- 상태: 완료
- 관련 PR: (PR 번호 기록 예정)
- 관련 결정: `docs/decisions.md` A128, F112 (A58 보완)
- 이전 기록: [125. 운영진 예약 단건 조회 (BE-8a2, F110 선행)](125_admin_request_detail.md)

## 배경
채팅의 멘토링 안내(신청·변경·승인·반려·취소·완료·노쇼)를 가운데 글이 아니라 기존 멘토링 툴처럼 행동한 사람 쪽 카드로, 예약 상세로 가는 버튼과 지금 상태 줄을 달아 보여 주기로 했다(F112). 안내는 글만 저장돼 있어서 어떤 신청인지·누가 했는지를 알 수 없었다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/domain/chat.py` | `ChatNoticeType`·`ChatNoticeActor`·`ChatNotice`, `ChatMessage.notice` |
| `mentoring/infrastructure/models/chat.py`, `chat_repositories.py` | `notice_type`·`request_id`(FK)·`notice_actor` 칸 저장·조회 |
| `migrations/models/40_…_chat_notice.py` | 칸 3개 + CHECK(허용 값, 셋 다 있거나 없음, 시스템 안내에만). 기존 행은 비어 있음 |
| `mentoring/application/chat_notices.py` | 안내마다 종류·신청·행동한 사람. 신청·변경 수강생, 승인·반려·기록 멘토, 자동 반려(불가 시간 충돌) SYSTEM, 취소는 `canceled_by`(신청자 → STUDENT, 없으면 SYSTEM) |
| `mentoring/application/chat_service.py`, `request_cleanup.py` | `post_notice(notice=)`, 자동 반려 표시 |
| `mentoring/presentation/chat_router.py` | `MessageResponse.notice` {type, request_id, actor, actor_name, request_status, session_status}: 신청·세션·신청자를 한 번에 묶어 읽음 |
| `docs/database_schema_v2.dbml` | 칸·CHECK |
| 프론트 | `openapi.json`·`schema.gen.ts` 갱신 |

## 주요 결정
- A128.

## 발견한 문제와 해결
- 없음.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 999개 통과(단위: 안내 종류·행동한 사람, 통합: 저장·조회와 DB 제약, API: 응답 `notice`와 지금 상태). DBML 파서 통과.
- 마이그레이션: upgrade → migrate "No changes detected" → downgrade -v 40 → upgrade.
- CI 통과 후 병합.

## 남은 작업
- 채팅 안내 카드 화면(F112).

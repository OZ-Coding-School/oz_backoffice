# 156. 봇 작업 목록 보완 (DB-6c)

- 상태: 완료
- 관련 PR: #266
- 관련 결정: `docs/decisions.md` G28, F125(FD-4 PR 나누기)
- 계획: `docs/implement_plans/discord_frontend.md` FD-4 앞 백엔드 보완
- 이전 기록: [138. 기수 대상 봇 작업 (DB-6a)](138_discord_bot_tasks.md), [139. 서버 대상 봇 작업 (DB-6b)](139_discord_guild_tasks.md)

## 배경
FD-4 봇 작업 목록은 종류 탭(역할부여·예약 메시지·수료생 서버) + 건수, 표의 '다음 실행' 칸이 필요한데 목록 응답에 다음 실행·검색·탭별 건수가 없었다. 화면이 작업마다 다음 실행 API를 부르지 않게 목록에 더한다(G28).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/tasks.py` | `TaskFilter.query`(이름 부분 일치), `list_next_run`: 일정 기준 첫 시각(`next_runs`와 같은 계산), 작업이 꺼졌거나 켜진 대상이 없으면(기수 작업은 켜진 대상 기수 0개, 서버 작업은 대상 서버 꺼짐) None, 리포지토리 `count_by_kind` |
| `discord/infrastructure/tasks.py` | 필터 조립을 `_filtered`로 묶고, 종류·대상 필터만 뺀 탭별 건수(역할부여 기수 대상·예약 메시지·수료생 서버) |
| `discord/application/bot_tasks.py` | `list_tasks`가 `TaskList(items, total, counts)`를 돌려주고 항목에 `next_run_at` |
| `discord/presentation/bot_task_router.py` | `GET /admin/discord/bot-tasks?q=` 응답 `DiscordBotTaskPage`(`counts`), 항목 `next_run_at` |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |
| 테스트 | `tests/api/test_discord_bot_tasks.py`: 다음 실행(켜진 대상 있음·대상 없음·꺼진 작업·1회 전후·서버 대상 꺼짐), 종류 필터는 건수에 영향 없음, 검색·켜짐 필터는 건수에도 적용 |

## 주요 결정
- G28 (사용자): 다음 실행은 일정 기준, 꺼졌거나 켜진 대상이 없으면 null(기수 일정까지 보지 않음).
- F125 (사용자): DB-6c → FD-4a 목록·상세 패널 → FD-4b 등록·수정 위저드 → FD-4c 대상 기수 관리·수동 실행.

## 검증
- ruff·mypy·mypy tests·lint-imports·pytest(1359, 통합 포함) 통과, CI(#266) 통과.

## 남은 작업
- FD-4a 봇 작업 목록·상세 패널.

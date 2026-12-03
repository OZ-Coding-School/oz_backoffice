# 139. 서버 대상 봇 작업 (DB-6b)

- 상태: 완료
- 관련 PR: #242
- 관련 결정: `docs/decisions.md` G4·G9·G10·G14
- 계획: `docs/implement_plans/discord_backend.md` DB-6b
- 이전 기록: [138. 기수 대상 봇 작업 정의·대상 기수 (DB-6a)](138_discord_bot_tasks.md)

## 배경
원본의 서버 대상 작업(수료생 서버 OZ.NEXT 역할부여)을 옮긴다. 원본은 `guild_bot_tasks` 테이블로 대상 서버를 따로 두었지만, 여기서는 작업 1 : 서버 1이라 DB-1에서 작업 행의 `guild_*` 칸으로 합쳐 두었다(G10).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/tasks.py` | 작업에 대상 서버 칸(`guild_id`·켜짐·결과 채널·결과 남기지 않음), `is_guild_task`, 서버 대상 작업의 마지막 실행 포트 |
| `discord/infrastructure/tasks.py`, `repositories.py` | 대상 서버 칸 읽기·저장(서버는 만든 뒤 바꾸지 않음), 서버 대상 작업별 마지막 실행(`DISTINCT ON`, 대상 기수 없는 실행), 연결 서버 id로 찾기 |
| `discord/application/bot_tasks.py` | 서버 대상 작업 등록(검사·권한·연결 서버·종류·결과 채널), 대상 서버 켜기/끄기·결과 채널 수정, 상세·목록에 대상 서버 |
| `discord/presentation/bot_task_router.py` | 등록 요청 `target_type`·`guild_target`, `PATCH /admin/discord/bot-tasks/{task_id}/guild-target`, 상세 `guild_target`(서버 ID·종류·켜짐·결과 채널·다음 실행·마지막 실행), 목록 `guild_target` 요약 |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 규칙 (원본 + G9)
- 서버 대상 작업은 역할부여만, 대상 기수를 둘 수 없고 대상 서버가 필요하다(422 `invalid_bot_task`). 취업지원 서버 대상은 보류(422 `guild_task_not_supported`, 원본과 같음).
- 대상 서버는 작업 대상 종류로 연결된 서버여야 한다(연결 안 됨 404 `guild_not_connected`, 종류가 다르면 409 `guild_type_mismatch`). 결과 채널은 그 서버의 텍스트·공지 채널.
- 결과를 남기지 않으면 결과 채널을 비운다. 다음 실행은 작업과 대상 서버가 모두 켜져 있을 때만.
- 권한: 조회·등록·수정·삭제·대상 서버 수정 모두 데이터 범위 전체만(G9). 목록에서도 전체 범위가 아니면 빠진다.
- 기수 대상 지정(`PUT …/cohorts/{id}`)은 서버 대상 작업에 쓸 수 없고, 대상 서버 수정은 기수 대상 작업에 쓸 수 없다(422).
- 작업이 있는 서버는 연결을 해제할 수 없다(DB-3, 409 `guild_in_use`). 작업을 지우면 해제할 수 있다.

## 주요 결정
- 계획(DB-6b)·G14와 원본 규칙을 따랐고 새 결정은 없다. 원본의 서버 종류별 권한(ALUMNI_GUILD 등)은 G9대로 `discord.task.*`의 데이터 범위 전체로 바꿨다.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1196개 통과(통합 포함).
- 새 테스트(`tests/api/test_discord_bot_tasks.py`): 연결 안 된 서버 404·종류 다름 409·취업지원 422·메시지/대상 기수/서버 없음 422, 등록·상세·목록 요약, 끄기·결과 남기지 않음·다음 실행 없음, 채널 검사, 기수 대상 지정과 섞기 422, 기수 범위 직원 403·목록에서 빠짐, 작업이 있으면 연결 해제 409·삭제 후 해제.
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-7 실행 틀·실행 이력·예약 메시지 실행·즉시 발송.

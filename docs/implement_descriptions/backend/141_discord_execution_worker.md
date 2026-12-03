# 141. 워커 실행 틀·예약 메시지 실행기·즉시 발송 (DB-7b)

- 상태: 완료
- 관련 PR: #244
- 관련 결정: `docs/decisions.md` G3·G12·G14·G15·G16
- 계획: `docs/implement_plans/discord_backend.md` DB-7b
- 이전 기록: [140. 봇 작업 실행 이력·수동 실행 요청 (DB-7a)](140_discord_executions.md)

## 배경
원본 봇의 실행 소비자·체크포인트·예약 메시지 실행기를 봇 없이 taskiq 워커와 Discord REST로 옮긴다(G2·G3). 이 PR로 예약 메시지의 수동 실행·즉시 발송이 실제로 Discord에 보내진다. 정기 실행은 DB-8, 역할부여 실행기는 DB-11.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `integrations/discord/client.py` | 메시지 보내기(`allowed_mentions`: 고른 역할·사용자만, `parse` 없음), 채널 최근 메시지, 시각 → snowflake |
| `discord/domain/run.py` | `RunnerError`(실패 사유 코드), 예외 → 실패 사유(실행기 코드·Discord 403·그 밖 Discord·예상 못 한 예외), 진행 보고(단계 바뀔 때·20건마다, 실패해도 계속), 체크포인트 포트·메모리 구현 |
| `discord/infrastructure/run_state.py` | Redis 체크포인트(`oz:discord:checkpoint:{id}`, 1일), Redis 잠금(`oz:discord:lock:{name}`, 토큰 SET NX, 5분 임대·연장, 남의 잠금은 풀지 않음) |
| `discord/application/execution_worker.py` | `ExecutionWorker`: 대기 실행 — 정기 실행 30분 만료, 역할부여는 전체 잠금 대기(30분 넘으면 만료, 기다리는 중 취소되면 그만), 조건부 시작. 진행 중으로 다시 온 실행은 체크포인트로 이어서. 실행 중 1분마다 `progress.updated_at` 갱신·잠금 연장. 결과 COMPLETED(기존 결과와 합침, 이어서 했으면 `resumed`)·FAILED, 체크포인트 삭제 |
| `discord/application/reservation_runner.py` | 예약 메시지 실행기(원본 규칙, 아래) |
| `discord/application/executions.py` | 실행기 있는 작업에 예약 메시지 추가, 담당자 태그 사용자 ID를 실행 이력 `result.mention_user_ids`에 저장(G16), 즉시 발송 `ensure_sendable`·`send_now` |
| `discord/application/bot_tasks.py`, `presentation/bot_task_router.py` | 등록 요청 `send_immediately`(1회 예약 메시지 + 대상 기수 필수, 실행 시각 = 등록 시각), 등록 응답 `executions` |
| `discord/infrastructure/executions.py`, `discord_gateway.py`, `domain/guilds.py` | 진행 단계 저장(진행 중일 때만), 메시지 보내기·최근 메시지·봇 사용자 ID 포트 |
| `workers/tasks/discord.py` | `discord.run_execution`이 `ExecutionWorker`를 조립해 실행(봇 토큰이 없으면 FAILED `DISCORD_API_ERROR`) |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 예약 메시지 실행기 (원본 봇 규칙)
- 기수 서버가 없으면 `GUILD_NOT_LINKED`, 봇이 없으면 `BOT_NOT_IN_GUILD`, 본문이 없으면 `MESSAGE_MISSING`.
- 채널: 직접 고른 채널이면 그 채널만(없으면 `CHANNEL_NOT_FOUND`, 만들지 않음). 아니면 기본 채널 이름으로 찾고(Discord처럼 소문자·공백→하이픈 비교) 없으면 만들고(거부되면 `CHANNEL_CREATE_FORBIDDEN`), 같은 이름이 여럿이면 `CHANNEL_NAME_DUPLICATED`.
- 멘션: `<@&role:이름>`·`<#channel:이름>`을 그 서버의 같은 이름 하나로 바꾸고 없거나 여럿이면 `@이름`·`#이름` 글자(G12). 알림은 바꾼 역할과 담당자 변수로 들어간 사람만(G16), @everyone·@here·본문에 직접 쓴 `<@ID>`는 알림 없음.
- 보내기 거부: 403 `MESSAGE_SEND_FORBIDDEN`, 그 밖 `DISCORD_MESSAGE_REJECTED`(Discord 문장 포함). 자동 재시도 없음(중복 발송 방지).
- 이어서 실행: 기록한 채널을 다시 쓰고(또 만들지 않음), 메시지 ID가 있으면 보내지 않으며, 발송 직전 기록만 있으면 채널 최근 50개에서 봇이 보낸 같은 본문을 찾는다. 확인할 수 없으면 보내지 않고 `CHANNEL_HISTORY_UNAVAILABLE`.
- 진행 단계 `RESOLVE_CHANNEL` → `SENDING` → `SENT`, 결과 `{guild_id, channel_id, message_id, channel_created}`.

## 발견한 문제와 해결
- CI에서 진행 단계 테스트가 가끔 실패했다. 1분마다의 갱신이 단계를 읽은 뒤 DB에 쓰기 전에 실행기가 새 단계를 써서, 갱신이 더 오래된 단계로 덮어쓸 수 있었다(실제로는 드물지만 가능한 경합). 마지막 진행 값을 한곳에 두고 잠금 안에서 순서대로 쓰도록 바꿨다(`_ProgressWriter`).

## 주요 결정
- G16(사용자 결정): 역할부여 잠금 대기는 30분 넘으면 만료, 사람 태그 알림은 담당자 변수만(알림 보낼 ID를 실행 이력에 저장).
- 잠금은 redis-py `Lock`(Lua 스크립트) 대신 토큰 SET NX + 확인 후 연장·해제로 만들었다(테스트의 fakeredis가 Lua를 쓰지 않도록, 연장·해제 사이 경합은 임대 5분 안에서 무해).
- 멈춘 실행 다시 보내기·`BOT_RESTARTED`는 스케줄러(DB-8)가 한다. 워커는 진행 중으로 온 실행을 이어서 실행만 한다.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1227개 통과(통합 포함).
- 새 테스트: `tests/unit/discord/test_reservation_runner.py`(원본 봇 예약 메시지 테스트를 옮김: 이름으로 찾기·역할 멘션, 채널 만들기·이름 비교, 직접 고른 채널, 이름 중복, 만들기 거부, 보내기 403·400, 서버·봇·본문 없음, 멘션·담당자만 알림, 체크포인트·단계, 이어서 실행 4가지, 기록 조회 실패), `tests/integration/discord/test_execution_worker.py`(완료·결과 합치기·진행 단계·체크포인트 삭제, 실패 사유 4가지, 만료·수동 실행은 만료 없음·취소된 실행 건너뜀·실행기 없음, 이어서 실행, 역할부여 잠금 대기·만료·해제, 메시지는 잠금 없음, Redis 체크포인트·잠금), `tests/api/test_discord_executions.py`(즉시 발송: 켜진 기수만·등록 시각·발행, 반복·대상 없음 422, 보낼 수 없으면 등록 안 함).
- 실제 워커 확인: 개발 DB에 확인용 작업·실행을 만들어 taskiq로 보내 워커가 처리하는 것을 확인(개발 환경은 봇 토큰이 없어 `DISCORD_API_ERROR`로 끝남), 확인 후 삭제.
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-8 정기 실행 스케줄러(예정 시각 실행 이력 만들기, 멈춘 실행 다시 보내기·`BOT_RESTARTED`, 종료된 메시지 대상 끄기).
- 실제 Discord 서버에 예약 메시지를 보내 확인하는 것은 봇 토큰을 넣은 뒤 한다.

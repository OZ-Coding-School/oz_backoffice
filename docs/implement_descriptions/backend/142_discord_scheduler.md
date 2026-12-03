# 142. 디스코드 정기 실행 스케줄러 (DB-8)

- 상태: 완료
- 관련 PR: #245
- 관련 결정: `docs/decisions.md` G3·G14·G15·G17
- 계획: `docs/implement_plans/discord_backend.md` DB-8
- 이전 기록: [141. 워커 실행 틀·예약 메시지 실행기·즉시 발송 (DB-7b)](141_discord_execution_worker.md)

## 배경
원본 백엔드의 봇 작업 스케줄러(`python -m app.scheduler`, `BotSchedulerService`)를 taskiq 정기 작업으로 옮긴다. 봇이 없으므로 멈춘 실행은 DB 기준으로 다시 보낸다(G3).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/application/scheduler.py` | `DiscordScheduler`: 정기 실행 만들기(예정 시각 30분 안 회차, 켜진 작업 × 켜진 대상 기수 또는 켜진 대상 서버, 역할부여 단계·스케줄링 메시지 단계·발송 종료일, 역할부여 10시 회차 닉네임 안내, 즉시 발송 작업 제외, 실행기 있는 작업만), 메시지 본문 치환(보낼 수 없으면 FAILED로 남김), 메시지 작업 자동 끄기(끝난 대상 기수·모든 대상이 끝난 작업, 역할부여는 끄지 않음), 멈춘 실행 다시 보내기·`BOT_RESTARTED`, 2시간 `TIMEOUT_NO_REPORT`, 대기 60분 `EXPIRED_UNCLAIMED`, 180일 지난 끝난 이력 삭제 |
| `discord/application/executions.py` | `ExecutionPublisher`(보내기·다시 보내기)를 따로 둬 API·스케줄러가 함께 쓴다 |
| `discord/infrastructure/executions.py`, `tasks.py` | 새 회차만 만들기(대상·예정 시각 UNIQUE 위반이면 건너뜀), 진행 중 목록, 조건부 재시도(시도 횟수가 그대로일 때만 +1), 대기 만료 일괄, 끝난 이력 삭제, 작업·대상 끄기, 켜진 작업 목록 |
| `workers/tasks/discord.py` | `discord.schedule`(1분마다, Redis 잠금 2분 임대로 한 주기만, 시도마다 `oz:discord:scheduler:heartbeat`에 마지막 시도·실패 시각), `discord.cleanup`(매일 04:40 KST) |

### 기준 (G17)
- 멈춤: 진행 갱신(`progress.updated_at`, 없으면 시작 시각)이 10분 넘게 없으면. 시도 1번째는 시도 횟수 +1 후 다시 보내 이어서 실행(DB-7b 체크포인트), 2번째면 FAILED `BOT_RESTARTED`.
- 시작 후 2시간이 지나면 갱신이 되고 있어도 FAILED `TIMEOUT_NO_REPORT`.
- 대기(PENDING) 60분, 30분 안 회차, 10시 닉네임 안내, 180일 보관은 원본·계획 그대로.

## 주요 결정
- G17(사용자 결정): 멈춤 기준 10분, 실행 상한 2시간.
- 서버 템플릿 적용이 멈춘 것을 정리하는 일(원본 10분)은 서버 템플릿 적용을 만드는 DB-9에서 붙인다.
- 원본은 발행 실패를 대기로 두었다가 만료로 정리했지만, 여기서는 DB-7a의 규칙대로 바로 FAILED `QUEUE_PUBLISH_FAILED`로 남긴다.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1234개 통과(통합 포함).
- 새 테스트 `tests/integration/discord/test_discord_scheduler.py`(원본 스케줄러 테스트를 옮김: 역할부여 회차·꺼진 대상 제외·중복 방지·10시 닉네임, 기간 밖·30분 창, 메시지 치환·2000자 초과 FAILED·즉시 발송 제외, 서버 대상 회차, 메시지 자동 끄기·역할부여는 유지, 멈춘 실행 다시 보내기·BOT_RESTARTED·멈추지 않은 실행 유지·2시간 타임아웃·대기 만료, 180일 정리).
- 개발 환경 워커에서 `discord.schedule`이 1분마다 돌고 heartbeat가 남는 것 확인. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-9 기수 서버 템플릿(+ 멈춘 적용 정리).
- 서비스 운영 대시보드(DB-10)가 heartbeat를 읽는다.

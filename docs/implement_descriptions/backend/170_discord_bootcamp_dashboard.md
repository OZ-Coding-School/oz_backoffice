# 170. 과정별 디스코드 대시보드 API (DB-10d)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` G41 (G19 보완), F164
- 관련 계획: `docs/implement_plans/discord_backend.md` DB-10d, `docs/implement_plans/discord_frontend.md` FD-7
- 이전 기록: [146. 디스코드 대시보드 과정 운영 (DB-10a)](146_discord_dashboard_course.md)

## 배경
디스코드 대시보드를 원본처럼 탭 3개로 옮기지 않고 **과정별**로 구성하기로 했다(F164). 상단 과정-기수 선택기에서 '과정 전체'를 고르면 과정 대시보드, 기수를 고르면 기수 대시보드를 보여 준다. 기존 API는 요약·일정이 전체 기준이고 역할부여 통계만 과정·기수별이라, 과정 대시보드에 필요한 API 하나와 일정 필터를 더한다. 기수 대시보드는 기존 API(서버·봇 점검·역할부여 기수별·실행 목록·적용 이력)로 충분해 새 API를 만들지 않는다(G41, 사용자 결정).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/discord/domain/dashboard.py` | 예약 메시지 집계 `MessageRun`·`message_numbers`·`message_daily`(서울 날짜)·`message_by_task`(작업별 성공·실패·마지막 실행·마지막 실패 사유), 기본 기간 `BOOTCAMP_DASHBOARD_DAYS = 14` |
| `contexts/discord/domain/executions.py`, `infrastructure/executions.py` | `message_runs(where)`: 끝난(완료·실패) 기수 대상 예약 메시지 실행의 필요한 칸만 |
| `contexts/discord/application/dashboard.py` | `bootcamp_dashboard`: 요약(종료 안 된 기수 단계별 수·서버 미연결 수 / 오늘 실행·명단에 없는 멤버 합), 기수별 행(보관 제외 모든 기수, 최근 기수 먼저: 단계·서버 ID·기간 안 역할부여 숫자·다음 예정 작업·기간 안 실패 수), 예약 메시지 성공·실패. `upcoming`에 `bootcamp_id`·`cohort_id` 필터 |
| `composition/discord_task_cohorts.py` | `list_by_bootcamp`: 그 과정의 기수(보관 제외) |
| `contexts/discord/presentation/dashboard_router.py` | `GET /admin/discord/dashboard/bootcamps/{bootcamp_id}?days=`(1~90, 기본 14), `GET …/upcoming?bootcamp_id=&cohort_id=` |
| 테스트 | 도메인 집계(서울 날짜 경계·마지막 실패 사유), API(섹션·행·기간·권한 섹션별 null·범위 밖 403·없는 과정 404·기간 422), 일정 필터 |
| `apps/frontend/openapi.json`, `src/api/schema.gen.ts` | 다시 생성 |

## 주요 결정
- G41 (사용자): 과정 대시보드 전용 API 하나 + `upcoming` 필터, 기수 대시보드는 기존 API 재사용, 섹션 권한은 G19 그대로(`discord.guild.read` → 기수 단계·서버, `discord.task.read` → 실행·역할부여·메시지).
- 구현 세부: 과정을 볼 수 있는지는 두 조회 권한 중 하나가 전체 데이터이거나 과정 담당이거나 그 과정의 담당 기수가 있을 때. 기수별 '실패'는 기간 안 실패한 기수 대상 실행(역할부여 + 예약 메시지), '다음 예정 작업'은 켜진 대상 중 가장 이른 실행(즉시 발송 메시지 제외). 종료 기수도 행에 담고 화면이 거른다.

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1378개) 통과.

## 남은 작업
- FD-7a 선택기·과정·기수 대시보드 → FD-7b 수료생 서버·서비스 상태.

# 171. 과정 대시보드 다시 설계 (DB-10e)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` G42 (G41 과정 대시보드 응답 교체), F165
- 관련 계획: `docs/implement_plans/discord_backend.md` DB-10e, `docs/implement_plans/discord_frontend.md` FD-7
- 이전 기록: [170. 과정별 디스코드 대시보드 API (DB-10d)](170_discord_bootcamp_dashboard.md)

## 배경
FD-7a 화면(#307)을 본 뒤 사용자가 기수 대시보드는 의미가 없다며 과정 대시보드 하나로 합치고, **종료 전 기수만** 기준으로 작업 모니터링·데이터 가시성·요약 관점에서 다시 구성하기로 했다(G42·F165). 요약의 '종료 전 기수'와 '서버 준비'는 '봇 등록 현황' 하나로 합쳤다(사용자 결정).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `domain/dashboard.py` | `CohortRun`(상태 무관 기수 대상 실행, `is_stale` 10분 G17), `last_finished`·`outcome_daily`·`today_numbers`, 상수 `READINESS_DAYS`(7)·`STALE_AFTER`. DB-10d의 예약 메시지 집계(`MessageRun` 등)는 쓰는 곳이 없어져 지웠다 |
| `domain/tasks.py` | `run_times_between` — 역할부여는 역할부여 기간 안의 cron 시각, 메시지는 `send_times_between` |
| `domain/executions.py`, `infrastructure/executions.py` | `cohort_runs`(dry run 제외, 상태 무관, 필요한 칸만), `latest_role_runs`(기수별 마지막 완료 역할부여, DISTINCT ON). `message_runs` 삭제 |
| `domain|infrastructure/guild_template_applications.py` | `LatestApplication`, `latest_by_cohorts`(DISTINCT ON, 인덱스 기수·생성 시각) |
| `composition/discord_task_cohorts.py` | `roster_counts` — 역할부여 과정-기수 명단 규칙(중도포기·이동·삭제 행 제외)으로 기수별 인원 |
| `application/dashboard.py` | `bootcamp_dashboard` 다시 작성: 종료 전 기수만, 봇 상태(REGISTERED·MISSING·UNLINKED·UNKNOWN, 봇 서버 목록 5분 캐시), 확인할 문제(FAILED·STALE·NOT_READY), 오늘 실행 줄, 14일 추이·실패 분류, 기수별 현황. 서비스에 `applications`·`bot_guilds` 주입 |
| `presentation/dashboard_router.py` | `GET /admin/discord/dashboard/bootcamps/{id}` 응답 교체, `days` 없앰 |
| 테스트 | API: 전체 섹션·순서·권한별 null·Discord 조회 실패, 단위: 마지막 끝난 실행·날짜별·멈춤·역할부여 실행 시각 |

## 주요 결정
- G42 (사용자): 범위는 모집·베이스캠프·진행 중, 기수 대시보드 없앰, 요약은 봇 등록 현황·오늘 작업·확인 필요, 나머지는 제안대로.
- 세부(제안을 따름): 확인할 문제의 '실패'는 켜진 작업·켜진 대상의 (작업, 기수)마다 최근 14일 마지막 끝난 실행이 실패일 때(이후 성공하면 빠짐), '멈춤'은 G17 기준(10분), '준비 안 됨'은 앞으로 7일 안에 실행할 작업의 서버가 미연결·봇 없음일 때(Discord 조회 실패면 세지 않음).
- 역할부여 결과의 `target_count`는 역할이 없는 서버 멤버 수라 명단 인원이 아니다. 실행 동작을 바꾸지 않으려고 명단 인원은 대시보드가 `students`로 센다(진행 중 기수만, 모집 기수 명단은 CRM이라 null).

## 검증
- `ruff check`·`ruff format --check`·`mypy`·`mypy tests`·`lint-imports`·`pytest`(1,380) 통과.
- 조회 쿼리: 실행(과정·14일, 인덱스 기수·생성 시각), 대상 작업, 작업 이름, 마지막 역할부여·적용(DISTINCT ON 각 1회), 명단(GROUP BY 1회).

## 남은 작업
- 화면 FD-7a를 이 응답으로 다시 만든다.

# 146. 디스코드 대시보드 — 과정 운영 (DB-10a)

- 상태: 완료
- 관련 PR: #249
- 관련 결정: `docs/decisions.md` G5·G9·G19
- 계획: `docs/implement_plans/discord_backend.md` DB-10a
- 이전 기록: [145. 기수 서버 템플릿 적용·이력 (DB-9c)](145_discord_guild_template_applications.md)

## 배경
원본 어드민 대시보드의 '과정 운영' 탭(요약·역할부여 현황·다가오는 일정)을 옮긴다. DB-10은 탭별로 PR 셋(DB-10a 과정 운영 → DB-10b 수료생·취업지원 → DB-10c 서비스 운영)으로 나눴다(G19).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/dashboard.py` | 원본 집계 규칙(순수 함수): 역할부여 실행 `RoleRun`, 기간 합계 + 기수별 마지막 완료 실행 값의 합(`role_numbers`), 하루별(`role_daily`), 기수별 보기의 단계 행(`phase_rows`, 베이스캠프·과정-기수, 예정·진행·종료), 기수 단계 수(`stage_counts`, G5), 기수 일정(모집 시작·개강·종강), 역할부여 일정(기간 시작·전환·마지막 날). 원본 기준값(최근 실패 24시간·5건, 명단에 없는 멤버 48시간, 모집 시작일 없으면 개강 60일 전부터, 기본 30일·7일) |
| `discord/domain/tasks.py` | `send_times_between` (예약 메시지를 기수에 보낼 시각, 원본) |
| `discord/domain/executions.py`, `infrastructure/executions.py` | 필터 `bootcamp_id`, `role_runs`(끝난 기수 대상 역할부여 실행, dry run 제외, 오래된 순, 필요한 칸만) |
| `composition/discord_task_cohorts.py` | `list_unfinished(today)`(종강일 ≥ 오늘, 보관 제외)·`get_bootcamp` |
| `discord/application/dashboard.py` | `DashboardService`: 요약·역할부여 현황(전체/과정/기수)·일정, 섹션별 권한과 담당 범위 |
| `discord/presentation/dashboard_router.py` | `GET /admin/discord/dashboard/summary`, `…/role-automation-stats`, `…/role-automation-stats/bootcamps/{id}`, `…/role-automation-stats/cohorts/{id}`, `…/upcoming` (최근 실패는 실행 이력 응답 그대로) |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 섹션과 권한 (G19)
| 섹션 | 권한 (담당 범위) |
| --- | --- |
| 호출 | `discord.*` 조회 권한 중 하나 (없으면 403) |
| 기수 단계 수·서버 미연결 기수·기수 일정 | `discord.guild.read` |
| 오늘 실행 상태별 수·최근 실패·명단에 없는 멤버·다음 예약 메시지·자동화 일정 | `discord.task.read` |
| 역할부여 현황 (전체·과정·기수) | `discord.task.read` 필수 (기수별은 그 기수 권한) |

권한이 없는 섹션은 null. 숫자는 담당 기수(또는 담당 과정의 기수)만 센다.

### 원본과 다른 점
- 봇 상태 칸과 가입 승인 대기 섹션은 뺐다(G19: 봇 컨테이너 없음, 운영진 홈).
- 기수 단계에 따로 된 베이스캠프 칸이 없다(G5: 모집/베이스캠프 하나).
- 원본 '과정(course)'은 `bootcamp`로 부른다(경로 `…/bootcamps/{id}`, 응답 `bootcamp_rows`).
- 일정·응답의 작업은 `task {id, name, task_type, cron_expression}`, 기수는 `{id, bootcamp_id, bootcamp_name, bootcamp_code, cohort_number}`.
- 역할부여 수치는 DB-11 실행기가 원본 결과 형식(`granted_count`·`target_count`·`matched_count`·`unmatched_count`)으로 남길 값을 읽는다. 실행기 전까지는 수동 테스트 데이터로만 채워진다.

## 주요 결정
- G19 (2026-12-03 사용자 결정): 탭별 PR 셋, 새 권한 없이 섹션별 기존 권한, 원본 결과 형식, 봇 상태 칸 제외.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1301개 통과(통합 포함).
- 새 테스트: `tests/unit/discord/test_dashboard.py`(마지막 완료 실행 합·숫자 아닌 값, 하루별, 서울 날짜, 단계 행 상태, 모집 시작일 없는 시작일, 단계 수, 기수·역할부여 일정, `send_times_between`), `tests/api/test_discord_dashboard.py`(요약 섹션별 권한·범위·403·401, 역할부여 전체/과정/기수·dry run 제외·범위·404·기간 검사, 일정 정렬·범위).
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- 다음 DB-10b 수료생·취업지원 대시보드.

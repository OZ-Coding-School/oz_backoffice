# 147. 디스코드 대시보드 — 수료생·취업지원 (DB-10b)

- 상태: 완료
- 관련 PR: #250
- 관련 결정: `docs/decisions.md` G9·G11·G19
- 계획: `docs/implement_plans/discord_backend.md` DB-10b
- 이전 기록: [146. 디스코드 대시보드 — 과정 운영 (DB-10a)](146_discord_dashboard_course.md)

## 배경
원본 어드민 대시보드의 '수료생·취업지원' 탭(요약·수료생 현황·역할 변경 추이)을 옮긴다(G19 탭별 PR 중 둘째).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/alumni_dashboard.py` | 원본 집계 규칙: 서버 대상 역할부여 실행 `GuildRun`, 서버별 작업 고르기(작업·대상이 켜진 것 → 먼저 만든 것), 멈춘 이유(봇 없음 → 작업 없음 → 작업 꺼짐 → 대상 꺼짐), 확인이 필요한 멤버 수(시트에 없음·닉네임 규칙·역할 변경 실패), 역할별·과정별 인원, 역할 변경 합계·하루별 |
| `discord/domain/guilds.py`, `infrastructure/repositories.py` | 연결 서버 `list_by_type` (연결한 순) |
| `discord/domain/tasks.py`, `infrastructure/tasks.py` | 서버 종류별 작업 `list_guild_tasks` |
| `discord/domain/executions.py`, `infrastructure/executions.py` | `guild_role_runs`(끝난 서버 대상 역할부여 실행, dry run 제외, 오래된 순), `latest_role_count_runs`(서버별로 `role_counts`를 보고한 마지막 완료 실행, `DISTINCT ON`) |
| `discord/application/guilds.py` | `GuildService.bot_guilds()` (서버 목록과 같은 5분 캐시) |
| `composition/discord_task_cohorts.py` | `bootcamp_names(codes)` (과정 코드 → 이름) |
| `discord/application/alumni_dashboard.py` | `AlumniDashboardService`: 요약·수료생 현황·역할 변경 추이 |
| `discord/presentation/dashboard_router.py` | `GET /admin/discord/dashboard/alumni/summary`, `…/alumni/status`, `…/alumni/role-change-stats?days=` |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 권한 (G9·G19)
- 호출은 `discord.*` 조회 권한 중 하나(없으면 403). 수료생·취업지원 섹션은 `discord.guild.read` **데이터 범위 전체**일 때만, 아니면 null.

### 원본과 다른 점
- 원본의 서버 종류별 권한(ALUMNI_GUILD·INTERNSHIP_GUILD) 대신 `discord.guild.read` 전체 범위(G9). 봇 상태 칸은 뺐다(G19).
- 수료생 서버의 작업은 작업 1 : 서버 1(DB-6b)이라 대상 켜기는 작업의 `guild_target_active`.
- '대기'(waiting) 인원은 상태 역할이 없는 멤버 수로 DB-11 실행기가 보고한다(G11).
- Discord 조회가 실패하거나 봇 토큰이 없으면 서버 이름·인원·봇 참여만 null이고 나머지는 돌려준다(원본과 같음). 이때 '봇 없음'은 판단하지 않는다.

## 주요 결정
- 새 결정 없음(G9·G11·G19와 계획 DB-10b대로).

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1307개 통과(통합 포함).
- 새 테스트: `tests/unit/discord/test_alumni_dashboard.py`(작업 고르기, 멈춘 이유 순서, 인원·과정 인원 읽기, 확인 필요 수, 합계·하루별), `tests/api/test_discord_alumni_dashboard.py`(요약·현황·추이, dry run 제외, 과정 이름, 담당 범위만이면 null, 403, Discord 실패 시 나머지 응답).
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- 다음 DB-10c 서비스 운영 대시보드.

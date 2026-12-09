# 172. 디스코드 대시보드 API 삭제 (DB-10f)

- 상태: PR 진행 중
- 관련 PR: (PR 번호 기록 예정)
- 관련 결정: `docs/decisions.md` G43·F166 (G19·G41·G42·F164·F165 폐기)
- 이전 기록: [146](146_discord_dashboard_course.md) · [147](147_discord_dashboard_alumni.md) · [148](148_discord_dashboard_service.md) · [170](170_discord_bootcamp_dashboard.md) · [171](171_discord_bootcamp_dashboard_redesign.md)

## 배경
과정 대시보드 화면(FD-7a, #307 → 다시 설계한 #309)을 보고, 대시보드에 올린 정보 대부분이 서버·봇 작업 메뉴와 겹치거나 보고 할 일이 없는 숫자라 대시보드 화면 기능을 모두 없애기로 했다(F166). 쓰는 곳이 없어진 대시보드 API도 지운다(G43). #307·#309는 병합하지 않고 닫았다.

## 구현 내용
- 라우터 `presentation/dashboard_router.py`(`/admin/discord/dashboard/*` 전부)와 `api/v1.py` 등록 삭제.
- 서비스·도메인 삭제: `application/dashboard.py`·`alumni_dashboard.py`·`service_dashboard.py`, `domain/dashboard.py`·`alumni_dashboard.py`·`service_dashboard.py`, `infrastructure/service_probes.py`.
- 대시보드만 쓰던 조회 삭제:
  - 실행 이력: `role_runs`·`cohort_runs`·`latest_role_runs`·`guild_role_runs`·`latest_role_count_runs`, 서비스 상태 집계, `ExecutionFilter.bootcamp_id`.
  - 서버 템플릿 적용: 기수별 마지막 적용(`latest_by_cohorts`).
  - 작업·서버: `list_guild_tasks`, `list_by_type`, `GuildService.bot_guilds`, 작업 일정 계산 `send_times_between`·`run_times_between`.
  - 기수 정보 조립(`composition/discord_task_cohorts.py`): 종료 전 기수·과정·명단 인원·과정 이름 조회.
- 테스트: 대시보드 단위·API 테스트 6개 파일 삭제.
- `openapi.json`·`schema.gen.ts` 다시 생성.
- 실행 이력·작업 일정·스케줄러·서버 템플릿 적용 등 다른 기능이 쓰는 코드는 그대로 둔다. 마이그레이션 없음(대시보드는 테이블을 만들지 않았다).

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1350개, 통합 포함) 통과.
- 프론트 `typecheck` 통과(develop의 화면은 대시보드 API를 쓰지 않는다).

## 남은 작업
- 없음. 디스코드 관리 이전은 대시보드 없이 끝난다.

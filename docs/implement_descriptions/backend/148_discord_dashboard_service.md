# 148. 디스코드 대시보드 — 서비스 운영 (DB-10c)

- 상태: 완료
- 관련 PR: #251
- 관련 결정: `docs/decisions.md` G19·G20
- 계획: `docs/implement_plans/discord_backend.md` DB-10c
- 이전 기록: [147. 디스코드 대시보드 — 수료생·취업지원 (DB-10b)](147_discord_dashboard_alumni.md)

## 배경
원본 어드민 대시보드의 '서비스 운영' 탭(서비스 상태·실행 처리 현황·최근 오류)을 옮긴다(G19 탭별 PR 중 마지막). 원본의 봇 컨테이너·Redis Stream 대신 우리는 워커가 taskiq로 실행하므로 서비스 상태 칸을 다시 정했다(G20).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/service_dashboard.py` | 원본 집계 규칙: 실행 하나 `StatsRow`(기수/서버 대상, 처리 시간, 실패 분류), 처리 수치(전체·완료·실패·타임아웃·만료·취소·다시 실행·평균/최대 처리 시간), 사유·분류별 건수, 하루별, 대기열 주의(10분). 포트 `ExecutionStatsRepository`·`TaskQueueProbe`·`DatabaseProbe` |
| `discord/infrastructure/executions.py` | `TortoiseExecutionStatsRepository`: 기간 안 실행(필요한 칸만), 실패 사유별 건수, 가장 오래된 대기 실행, 대상별 진행 중 실행·켜진 작업 수 |
| `discord/infrastructure/service_probes.py` | taskiq 대기열 길이(`taskiq` Redis 리스트, `TASKIQ_REDIS_URL`), DB 확인(`SELECT 1`)·마지막 마이그레이션(aerich) |
| `discord/application/service_dashboard.py` | `ServiceDashboardService`: 상태(영역마다 따로 확인, 실패해도 나머지 응답)·실행 처리 현황·최근 오류 |
| `discord/presentation/dashboard_router.py` | `GET /admin/discord/dashboard/service/status`, `…/service/execution-stats?days=`(1~90, 기본 30), `…/service/errors?days=&limit=`(1~30일 기본 7, 1~50건 기본 20). 최고 관리자만(`super_admin_only`). 오류 항목은 실행 이력 응답 그대로 |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 서비스 상태 (G20)
- 워커 대기열: 워커가 아직 가져가지 않은 작업 수(taskiq 대기열 길이)와 가장 오래된 대기(PENDING) 실행의 생성 시각. 10분 넘게 기다린 실행이 있으면 `WARN`, 확인하지 못하면 `ERROR`.
- DB: `OK`(응답 시간 ms·마지막 마이그레이션) 또는 `ERROR`.
- 원본의 봇·스케줄러 heartbeat, Discord 연결 상태 칸은 없앴다.

## 주요 결정
- G20 (2026-12-03 사용자 결정): 봇·스케줄러·Discord 연결 상태 칸 없음, 대기열은 대기 수 + 오래된 대기 실행(10분 주의), 실행 처리 현황·최근 오류는 원본대로.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1312개 통과(통합 포함). 개발 DB에서 마지막 마이그레이션(`45_…`) 확인(테스트 DB는 마이그레이션 SQL을 직접 적용해 aerich 이력이 없다).
- 새 테스트: `tests/unit/discord/test_service_dashboard.py`(대기열 10분 경계, 처리 수치·사유·분류, 하루별), `tests/api/test_discord_service_dashboard.py`(상태·대기 주의·대기열 실패에도 DB 응답·최고 관리자만, 처리 현황(대상별 행·기간 밖 제외)·오류 목록·기간/건수·422·403).
- 프론트 typecheck·format 통과.
- CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- 디스코드 대시보드 API(DB-10) 완료. 다음 DB-11 역할부여 실행기 🔒.

# 145. 기수 서버 템플릿 적용·이력 (DB-9c)

- 상태: 완료
- 관련 PR: #248
- 관련 결정: `docs/decisions.md` G9·G18
- 계획: `docs/implement_plans/discord_backend.md` DB-9c
- 이전 기록: [144. 기수 서버 템플릿 적용 미리보기 (DB-9b)](144_discord_guild_template_plans.md)

## 배경
DB-9b의 계획을 실제 기수 서버에 적용하고, 적용 이력과 항목별 결과를 남긴다. 원본은 FastAPI 백그라운드 작업으로 돌렸고, 우리는 봇 작업과 같이 taskiq 워커가 Discord REST로 실행한다(G2·G3).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/guild_template_applications.py` | 적용 이력 엔티티(계획 스냅샷·입력·결과), 입력 JSON 변환, 리포지토리 포트(조건부 시작·끝, 발행 실패, 멈춘 적용 정리), 적용 도우미 `merge_role_overwrites`(원본: 템플릿 역할의 보기·보내기만 바꾸고 나머지는 그대로, 모두 상속이어도 목록에 남김)·`role_bits`(모르는 비트 유지) |
| `discord/domain/permissions.py` | `apply_state` 공개 (같은 비트 규칙) |
| `discord/infrastructure/guild_template_applications.py` | 리포지토리 (최근 요청 먼저, PENDING → IN_PROGRESS → 끝은 상태 조건으로만 바꿈) |
| `discord/application/guild_template_applications.py` | `TemplateApplicationService`: 적용 요청(미리보기와 같은 검사·계획, 같은 서버에 진행 중이면 409 `guild_template_application_in_progress`, 저장 + 감사 로그 `discord.guild_template.apply` 후 워커로 발행, 발행 실패면 FAILED + 503), 기수 이력, 상세(그 기수의 템플릿 조회 권한) |
| `discord/application/guild_template_apply.py` | `TemplateApplicationWorker`(원본 `_ApplicationRunner` 이식): 역할 → @everyone → 역할 순서(겹친 위치는 한 번 더) → 카테고리 → 채널, 항목마다 결과 저장, 실패해도 계속, 실패 항목이 있으면 FAILED, 끝나면 역할·채널 캐시 비움. Discord 오류는 항목 사유로(403 봇 권한·400 거부·404 없음) |
| `discord/presentation/guild_template_router.py` | `POST /admin/discord/cohorts/{cohort_id}/guild-template-applications`(202), `GET …/guild-template-applications`(페이지), `GET /admin/discord/guild-template-applications/{id}`(입력값·항목별 결과) |
| `workers/tasks/discord.py` | `discord.apply_guild_template(application_id, reason)`, `TaskiqTemplateApplicationDispatcher`, `discord.schedule`에서 멈춘 적용 10분 정리 |
| `main.py` | `app.state.discord_template_application_dispatcher` |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |
| `docs/operations/production_notes.md` | 워커 작업 설명에 적용 추가 |

### 규칙 (원본 그대로)
- 요청 응답은 저장 직후(PENDING, 진행 0). 화면은 상세를 다시 조회해 진행·결과를 본다.
- 멈춘 적용: 요청 뒤 10분 넘게 PENDING이거나 시작 뒤 10분 넘게 IN_PROGRESS면 FAILED("적용이 중간에 멈췄습니다…"). 이미 정리된 적용의 늦은 결과는 덮어쓰지 않는다.
- Discord 감사 로그 사유: `[admin] 이름: 서버 템플릿 적용 템플릿명`.
- 템플릿을 지워도 이력은 이름·계획 스냅샷으로 남는다(DB-1).

## 주요 결정
- 새 결정 없음(G9·G18과 계획 DB-9c대로). 이력 조회는 G9의 `discord.guild_template` 조회 권한, 적용은 관리 권한(기수 범위).

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1288개 통과(통합 포함). 워커·스케줄러 재시작 후 정상 기동 확인.
- 새 테스트: `tests/unit/discord/test_guild_template_apply.py`(원본 권한 합치기 2개, 모르는 비트 유지, 입력 JSON 왕복, 항목 오류 문구), `tests/api/test_discord_guild_template_applications.py`(그 자리에서 실행하는 발행기로: 적용 성공·역할 생성·순서·카테고리 권한·비공개 봇 접근·카테고리 동기화·이력·상세·감사 로그, 항목 실패해도 계속·FAILED, 진행 중 409·발행 실패 503·권한·404, 멈춘 적용 정리·늦은 결과 무시).
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- 실제 테스트 서버 적용 확인은 화면(FD) 때. 다음 DB-10 디스코드 대시보드 API.

# 153. 수료생·취업지원 서버 종류 하나로

- 상태: 완료
- 관련 PR: #257
- 관련 결정: `docs/decisions.md` G25 (G4·G9·G19 일부 변경)
- 계획: `docs/implement_plans/discord_frontend.md` FD-1 앞 백엔드 보완
- 이전 기록: [152. 취업운영시트 과정명 칸 없앰](152_remove_employment_sheet_alias.md)

## 배경
FD-1 서버 목록을 확인하던 사용자가 종류 필터의 '수료생 서버'와 '취업지원 서버'는 같은 의미의 서버 하나라고 알려 주었다. 화면만 합치지 않고 백엔드 종류도 하나로 줄이기로 했다(G25).

## 구현 내용
- `DiscordGuildType`에서 `INTERNSHIP`을 없앴다. 값은 `ALUMNI`를 그대로 쓰고 화면 이름은 '수료생·취업지원'.
- 마이그레이션 47: `discord_guilds.guild_type` CHECK를 `ALUMNI`만, `discord_bot_tasks.target_type` CHECK를 `COHORT`·`ALUMNI`만으로 바꾼다. downgrade는 예전 CHECK로 되돌린다. 데이터는 옮기지 않는다(개발 DB에 INTERNSHIP 행 없음).
- 봇 작업: 취업지원 서버 대상 작업 보류(422 `guild_task_not_supported`)와 종류 불일치 검사(409 `guild_type_mismatch`)를 없앴다. 서버 대상 작업은 `ALUMNI` 하나라 불일치가 생기지 않는다.
- 대시보드 수료생·취업지원 요약(`GET /admin/discord/dashboard/alumni/summary`)에서 `internship` 섹션을 없앴다.
- DBML, 계획(백엔드), 프론트 `openapi.json`·`schema.gen.ts` 다시 생성.

## 주요 결정
- G25 (2026-12-03 사용자 결정): 백엔드도 하나로, 이름은 '수료생·취업지원'.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1357개 통과(통합 포함). 예전 INTERNSHIP 값을 CHECK가 막는 통합 테스트를 더하고, 취업지원 관련 테스트는 422(값 검증)·`internship` 섹션 없음으로 바꿨다.
- 개발 DB에서 `aerich upgrade` → `aerich migrate`("No changes detected") → `aerich downgrade -v 47` → `aerich upgrade`.
- DBML 파서(`@dbml/core` 11) 검증, 프론트 `npm run typecheck` 통과.
- CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- FD-1 서버 화면의 종류를 기수 · 수료생·취업지원 둘로.

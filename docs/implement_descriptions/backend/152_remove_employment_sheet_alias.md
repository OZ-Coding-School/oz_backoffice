# 152. 취업운영시트 과정명 칸 없앰

- 상태: 완료
- 관련 PR: #255
- 관련 결정: `docs/decisions.md` G24 (G6 일부 변경), F116
- 계획: `docs/implement_plans/discord_frontend.md` FD-0 앞 백엔드 보완
- 이전 기록: [151. 디스코드 관리 전환 절차 (DB-12)](151_discord_cutover_procedure.md)

## 배경
DB-2에서 수료생 역할부여용으로 과정에 '취업운영시트 과정명'(`bootcamps.employment_sheet_alias`)을 더했지만, DB-11b에서 수료생 명단을 시트 대신 `students`에서 읽게 되어(G22) 쓰는 곳이 없어졌다. FD-0(학사 패널 보완)을 시작하며 사용자가 화면에서 빼고 칸도 없애기로 했다(G24).

## 구현 내용
- 마이그레이션 46: `bootcamps.employment_sheet_alias` 칸(UNIQUE)을 지운다. downgrade는 칸을 다시 만든다(값은 돌아오지 않음).
- academy: 엔티티 칸·정리·길이 검사, 리포지토리 `get_by_employment_sheet_alias`, 수정 가능 필드, 중복 검사(`bootcamp_employment_alias_taken`), 요청·응답 필드를 없앴다.
- DBML, 계획(백엔드·프론트 FD-0), 전환 절차 문서, CLAUDE.md
- 프론트 `openapi.json`·`schema.gen.ts` 다시 생성(쓰는 화면 없음)
- decisions F116: 화면 작업은 먼저 구현 → 피드백 → 마지막에 Figma (FD-0부터)

## 주요 결정
- G24·F116 (2026-12-03 사용자 결정).

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1356개 통과(통합 포함). 취업운영시트 과정명 테스트 3개를 없애고 CRM Base ID 저장·유지·비움 확인으로 바꿨다.
- 개발 DB에서 `aerich upgrade` → `aerich migrate`("No changes detected") → `aerich downgrade -v 46` → `aerich upgrade`.
- 프론트 `npm run typecheck` 통과.
- CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- FD-0 학사·직원 패널 보완(화면).

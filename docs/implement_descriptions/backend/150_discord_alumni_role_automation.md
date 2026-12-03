# 150. 수료생 서버 역할부여 실행기 (DB-11b)

- 상태: 완료
- 관련 PR: #253
- 관련 결정: `docs/decisions.md` G11·G21·G22
- 계획: `docs/implement_plans/discord_backend.md` DB-11
- 이전 기록: [149. 기수 서버 역할부여 실행기 (DB-11a)](149_discord_role_automation.md)

## 배경
수료생 서버(OZ.NEXT) 대상 역할부여 작업(DB-6b)에 실행기를 붙인다. 원본 봇은 취업운영시트(Google Sheets)를 읽었지만, 수료 여부는 우리 수강생 명단으로 알 수 있으므로 시트를 읽지 않기로 했다(G22).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/alumni_roles.py` | 수료생·`<과정 코드> 수료생`·집중반/도약반 역할, 제외 역할, 예전 과정 역할·과정 기수 수료생 역할, 붙일·뗄 역할 계산(대기자는 건드리지 않음, G11), 취업산정 끝 = 기수 종료일 + 6개월(G22), 역할별·과정별 인원(대기 = 상태 역할 없음), 결과 채널 문구, 닉네임 안내 DM 문구. 포트 `GraduateRoster` |
| `discord/application/alumni_role_runner.py` | `AlumniRoleAutomationRunner`: 명단 조회 → 역할 변경 → 닉네임 안내 DM → 결과 채널. 대상은 역할 변경이 필요한 멤버만. 없는 역할은 바꾸기 전에 한 번씩 만든다. 바꾸지 못한 멤버는 인원 집계에서 원래 역할로 센다 |
| `discord/application/role_writer.py` | (리팩터링) 기수·수료생 실행기가 함께 쓰는 5개씩 동시 실행·결과 채널 `GuildWriter` |
| `discord/domain/role_automation.py` | `is_non_target`에 제외 역할 목록 인자 |
| `composition/discord_role_roster.py` | `DiscordGraduateRoster`: 수료 계열 등록(조기취업·지워진 행 제외)과 기수 번호·종료일·과정 코드 |
| `workers/tasks/discord.py` | `(ROLE_AUTOMATION, ALUMNI)` 실행기 연결. 취업지원 서버는 실행기 없음(`UNSUPPORTED_TASK_TYPE`) |

### 원본과 다른 점
- 명단: 시트 대신 `students`(G22). 결과의 `sheet_count`는 `roster_count`(명단 인원)로 바꿨고, 결과 채널 문구의 '취업운영 시트'는 '수료생 명단'으로 바꿨다. `EMPLOYMENT_SHEET_ALIAS_MISSING` 검사는 없다.
- 집중반·도약반: 시트의 취업산정 마감일·'산정마감' 상태 대신 기수 종료일 + 6개월.
- 대기자 역할은 떼지 않고, '대기' 인원은 상태 역할(수료생·집중반·도약반)이 없는 멤버(G11).

## 주요 결정
- G22 (2026-12-03 사용자 결정): 시트 대신 `students`, 수료 계열(조기취업 제외), 집중·도약반은 기수 종료일 + 6개월.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1358개 통과(통합 포함).
- 새 테스트: `tests/unit/discord/test_alumni_role_runner.py`(원본 봇 테스트 이식: 역할 붙이기·떼기·대기자 유지, dry run, DM, 시작 실패, 결과 문구, 바꿀 것 없음, 제외 멤버, 실패 시 집계, 인원 집계, 이어서 실행, 진행 단계, 6개월 경계), `tests/integration/discord/test_discord_role_roster.py`(수료생 명단 기준).
- 실제 수료생 서버 확인은 아직 하지 않았다.
- CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- 테스트 서버(또는 OZ.NEXT dry run)에서 확인(사용자).
- DB-12 원본 DB 가져오기 CLI와 전환 절차.

# 149. 기수 서버 역할부여 실행기 (DB-11a)

- 상태: 완료
- 관련 PR: #252
- 관련 결정: `docs/decisions.md` G14·G15·G16·G21
- 계획: `docs/implement_plans/discord_backend.md` DB-11
- 이전 기록: [148. 디스코드 대시보드 — 서비스 운영 (DB-10c)](148_discord_dashboard_service.md)

## 배경
기수 대상 역할부여 작업(DB-6a)은 실행 이력까지 만들어지지만 실행기가 없어 `UNSUPPORTED_TASK_TYPE`으로 끝났다. 원본 봇 `role_automation/`의 규칙을 워커 실행기로 옮긴다. 수료생 서버 실행기는 DB-11b로 나눴다(G21).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/role_automation.py` | 원본 규칙: 제외 멤버(소유자·관리자 권한·제외 역할 운영진/관리자/매니저·닉네임 키워드), 닉네임 규칙, 부여 역할(캠프원 / `<과정 코드> <기수>기`), 이유별 결과(`RoleUpdateResult.summary`, 원본 형식·이유마다 200명), 역할 부여 실패 세부 이유, 결과 채널 문구·2,000자 나누기, 닉네임 안내 DM 문구. 포트 `RoleRoster`·`MemberGateway` |
| `discord/application/role_automation_runner.py` | `RoleAutomationRunner`: 단계는 실행할 때 기수 일정으로(G14, 기간 밖이면 `{"skipped": "out_of_period"}`), 명단 조회 → 역할 변경 → '디코' 체크(베이스캠프) → 닉네임 안내 DM → 결과 채널. dry run은 대조만. 체크포인트로 이어서 실행(역할 바꾼 멤버 합치기, DM·결과 메시지 다시 보내지 않음). 5개씩 동시에·역할 0.2초·DM 0.3초 간격 |
| `composition/discord_role_roster.py` | 명단: 베이스캠프는 과정 CRM Base '최종선발'(원본 수식·제외 상태, '디코' 체크), 과정-기수는 `students`(G21 제외 기준) |
| `discord/domain/guilds.py`, `infrastructure/discord_gateway.py` | 멤버(`GuildMember`, 역할 ID), 멤버 역할 붙이기·떼기, DM, 서버 소유자, Discord 오류 코드 |
| `integrations/discord/client.py` | 멤버 역할 ID, `add_member_role`·`remove_member_role`·`send_direct_message`, 서버 `owner_id` |
| `integrations/airtable/client.py` | `update_records`(batch update) |
| `discord/application/bot_tasks.py`, `composition/discord_task_cohorts.py` | 대상 기수에 과정 `crm_base_id` |
| `workers/tasks/discord.py` | `(ROLE_AUTOMATION, COHORT)` 실행기 연결 (역할부여 전체 1건씩 잠금은 DB-7b 그대로) |

### 원본과 다른 점
- 과정-기수 명단은 우리 `students`(G21): 수강 상태 `DROPPED`·`TRANSFERRED`, HRD 상태 `WITHDRAWAL`·`DROPPED_OUT`·`LEAVE`·`EXPELLED`, 지워진 행 제외. KDT 별칭 검사 없음.
- 멤버 목록·관리자 권한은 REST로 계산한다(@everyone + 멤버 역할 권한, 소유자). 봇 멤버는 목록에서 빠진다.
- 결과 채널 이름은 Discord 규칙(소문자·공백 → 하이픈)으로 비교한다(예약 메시지와 같음). 대상 기수의 '결과 남기지 않음'이면 보내지 않는다.

## 주요 결정
- G21 (2026-12-03 사용자 결정): PR 둘(기수 → 수료생), 과정-기수 명단은 `students`, 제외 기준(원본 대응 + 이동·삭제), KDT 별칭 검사 없앰, Airtable 토큰은 기존 `AIRTABLE_TOKEN`에 CRM Base 쓰기 범위 추가.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1345개 통과(통합 포함).
- 새 테스트: `tests/unit/discord/test_role_automation_runner.py`(원본 봇 테스트 이식: 기간 밖·시작 실패·dry run·베이스캠프·과정-기수·별명 역할 떼기·대상 없음·결과 채널 선택/없음/끔·실패 이유·명단 실패·'디코' 실패·이어서 실행·진행 단계), `tests/integration/discord/test_discord_role_roster.py`(students 제외 기준, CRM 조회·체크·오류), Discord·Airtable 클라이언트 단위 테스트 추가.
- 실제 Discord 서버·CRM Base 확인은 아직 하지 않았다(아래 남은 작업).
- CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- 테스트 서버에서 dry run·실제 1건 확인(사용자). 운영 토큰에 CRM Base 쓰기 범위 추가(`docs/operations/external_setup.md` 6).
- DB-11b 수료생 서버 역할부여 실행기.

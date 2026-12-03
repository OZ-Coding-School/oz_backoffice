# 133. 학사 응답·수정에 디스코드 칸 (DB-2)

- 상태: 완료
- 관련 PR: #234
- 관련 결정: `docs/decisions.md` G5·G6·G10
- 계획: `docs/implement_plans/discord_backend.md` DB-2
- 이전 기록: [132. 디스코드 모델·마이그레이션·권한 코드 (DB-1)](132_discord_models.md)

## 배경
DB-1에서 만든 칸(`cohorts.recruitment_start_date`, `bootcamps.crm_base_id`·`employment_sheet_alias`)을 운영진이 학사 API로 보고 고칠 수 있게 한다. 화면은 FD-0.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `academy/domain/entities.py` | `Bootcamp`에 `crm_base_id`(Airtable Base ID 형식 `app` + 영숫자 14자)·`employment_sheet_alias`(50자), 앞뒤 공백 제거·빈 값은 null. `Cohort`에 `recruitment_start_date` |
| `academy/application/academy_admin.py` | 수정 가능 칸에 추가, 취업운영시트 과정명 중복 409 `bootcamp_employment_alias_taken`, 모집 시작일·개강일을 바꿀 때 모집 시작일 > 개강일이면 422 `invalid_cohort` |
| `academy/infrastructure/repositories.py` | 저장 칸 목록, `get_by_employment_sheet_alias` |
| `academy/presentation/admin_router.py` | 과정 수정 요청·응답에 두 칸, 기수 수정 요청·응답에 모집 시작일 (null이면 비움, 보내지 않으면 그대로) |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

## 주요 결정
- CRM Base ID는 Airtable Base ID 형식을 검사한다 (사용자 결정, 원본은 길이만).
- 디스코드 데이터가 참조하는 과정·기수의 삭제 막기(409 `in_use` 사유)는 그 데이터를 만드는 PR(DB-5·DB-6·DB-9)에서 넣는다 (사용자 결정).
- 모집 시작일 ≤ 개강일은 운영진 수정에서만 검사한다. 엔티티 생성 검사에 넣으면 Airtable 기수 동기화가 개강일을 바꿀 때 막히기 때문이다.

## 발견한 문제와 해결
- DB-1의 '동기화가 새 칸을 덮어쓰지 않음' 테스트는 DB에서 다시 읽지 않은 객체를 저장해 새 칸을 지웠다(이번에 새 칸이 저장 칸 목록에 들어갔기 때문). 실제 동기화는 DB에서 읽은 엔티티의 동기화 대상 값만 바꿔 저장하므로, 테스트를 그 흐름(읽기 → 바꾸기 → 저장)으로 고쳤다. 동기화 코드(`cohort_master_sync`)가 `dataclasses.replace`로 읽은 엔티티를 고치는 것을 확인했다.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1087개 통과(통합 포함). 기존 학사 API·동기화 테스트는 고치지 않은 채 통과. 새 테스트 `tests/api/test_academy_discord_fields.py`(저장·비우기·형식·중복·모집 시작일 검사·다른 수정이 새 칸을 바꾸지 않음·권한 403).
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- FD-0 학사 패널 보완(화면), DB-3 Discord REST 확장과 서버 API.

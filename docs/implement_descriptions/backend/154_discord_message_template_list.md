# 154. 메시지 템플릿 목록 보완 (DB-5c)

- 상태: 완료
- 관련 PR: #262
- 관련 결정: `docs/decisions.md` G26, F122(FD-3 화면)
- 계획: `docs/implement_plans/discord_frontend.md` FD-3 앞 백엔드 보완
- 이전 기록: [137. DB-5b 메시지 변수 엔진·템플릿](137_discord_message_templates.md)

## 배경
FD-3 메시지 템플릿 목록 화면을 설계하다 보니 응답에 과정·기수 ID만 있어 표에 이름을 보여 줄 수 없고, 이름 검색과 범위 탭의 건수도 없었다. 화면이 과정·기수 목록을 따로 불러 맞추지 않도록 백엔드에서 채운다(G26).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/message_templates.py` | `TemplateFilter.query`(이름 부분 일치), 리포지토리 `count_by_scope` |
| `discord/infrastructure/message_templates.py` | 필터 조립을 `_filtered`로 모으고(범위 조건은 빼고 쓸 수 있게), 이름 `icontains`, 범위별 건수(전체·과정·기수 세 번 셈) |
| `discord/application/message_templates.py` | `list_templates`가 `TemplateList(items, total, counts)`, `labels()`로 응답의 과정 이름·기수 번호를 한 번에 모음(`TemplateLabels`) |
| `composition/discord_message_context.py` | `labels()`: 기수 → 그 과정, 과정 이름 (과정은 수가 적어 한 번에 읽음) |
| `discord/presentation/message_template_router.py` | 응답 `bootcamp_name`·`cohort_number`(목록·단건·추가·수정 모두), 목록 `q`(50자)·`counts {ALL, BOOTCAMP, COHORT}` |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

## 주요 결정
- G26 (사용자): 응답에 과정 이름·기수 번호, 목록에 이름 검색과 범위별 건수. 건수는 범위 필터만 빼고 같은 조건(분류·과정·기수·검색·보이는 범위)으로 센다. 기수 템플릿의 과정 이름은 그 기수의 과정.

## 검증
- 백엔드 ruff·format·mypy(소스·테스트)·lint-imports·pytest 전체(1358) 통과.
- API 테스트: 과정·기수·전체 템플릿의 과정 이름·기수 번호(목록·단건), 검색어 앞뒤 공백, 검색 + 범위 필터에서 `total`과 `counts`.

## 남은 작업
- FD-3a 메시지 템플릿 목록·패널.

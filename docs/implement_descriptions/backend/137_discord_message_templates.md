# 137. 메시지 변수 엔진·템플릿·변수 목록·미리보기 (DB-5b)

- 상태: 완료
- 관련 PR: #240
- 관련 결정: `docs/decisions.md` G9·G12·G13
- 계획: `docs/implement_plans/discord_backend.md` DB-5b
- 이전 기록: [136. 직원 디스코드 사용자 ID (DB-5a)](136_employee_discord_id.md)

## 배경
원본 메시지 템플릿은 `${cohort_num}` 같은 영문 키, 고정 날짜 형식, 텍스트 사용자 변수 10개만 있어 쓰기 불편했다. 사용자 요청으로 변수 체계를 다시 설계했고(G12), 그 엔진과 템플릿 관리·변수 목록·미리보기 API를 만든다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/message_variables.py` | 변수 엔진(순수): 본문 해석(`{이름}`, `{{`·`}}`), 시스템 변수 13개, 날짜 형식(`YYYY YY MM M DD D 요일 요일요일`)·계산(`+N일`·`-N주`)·D-day, 역할·채널 멘션 토큰, 담당자 태그, 사용자 변수 유형·값 검사·선언 검사(20개), 치환(`render_message`), 보낼 때 멘션 바꾸기(`resolve_mentions`, DB-7에서 사용) |
| `discord/domain/message_templates.py`, `infrastructure/message_templates.py` | 템플릿 엔티티(범위 전체·과정·기수), 변수 JSON 변환, 리포지토리(보이는 범위·범위·과정·기수·분류·쓸 수 있는 기수 필터, 전체 → 과정 → 기수·이름순, 페이지) |
| `discord/application/message_templates.py` | `MessageTemplateService`: 목록·단건·추가·수정(통째로)·삭제, 변수 값, 미리보기. 권한 규칙(아래), 이름 중복 409, 본문·변수 검사 422, `audit_logs` |
| `composition/discord_message_context.py` | 기수 정보: 학사(과정 코드·이름·기수·개강·종강), 조직(조교 = 기수 담당자, 운영 매니저 = 과정 담당자 중 직위 '운영 매니저', T4와 같은 기준), 회원 이름, 직원 디스코드 ID |
| `discord/presentation/message_template_router.py` | `GET·POST /admin/discord/message-templates`, `GET·PUT·DELETE …/{template_id}`, `GET /admin/discord/message-variables`, `POST /admin/discord/message-previews` |
| `docs/database_schema_v2.dbml` | 템플릿·작업의 본문·변수 JSON 설명을 G12 형식으로 (칸 변경 없음) |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 변수 문법 (G12)
| 쓰는 법 | 결과 예 |
| --- | --- |
| `{과정명} {기수} 여러분` | AI 헬스케어 3기 여러분 |
| `{개강일}` · `{개강일:M/D(요일)}` · `{개강일:YYYY.MM.DD}` | 3월 2일 · 3/2(월) · 2026.03.02 |
| `{발송일+1일}` · `{개강일+2주:M/D}` | 3월 28일 · 3/16 |
| `{종강까지}` · `{D-day:과제 마감일}` | D-30 / D-DAY / 지나면 빈 값 |
| `{기수 역할}` · `{@역할:운영진}` · `{#채널:공지}` | `<@&role:AH 3기>` 등 토큰 → 보낼 때 그 서버에서 이름으로 찾고 없으면 `@이름`·`#이름` |
| `{조교}` · `{운영 매니저}` | `<@디스코드 ID>`, ID가 없으면 이름 글자, 여러 명이면 쉼표 |
| `{{` · `}}` | 중괄호 글자 |

- @everyone·@here는 본문 글자로만 나간다(보낼 때 `allowed_mentions`로 막는 것은 DB-7).
- 사용자 변수: 이름 1~20자(`{ } : + - @ #` 불가, 시스템 변수와 겹치면 안 됨), 유형 텍스트·링크(http/https)·날짜(YYYY-MM-DD, 형식·계산·D-day 가능)·숫자·선택지(1~20개), 입력 방식 작업 공통·대상 기수별, 기본값. 값이 유형에 맞지 않으면 값 없음으로 본다.

### 권한 (G9·원본 규칙)
- 기수 템플릿은 그 기수의 담당 범위, 과정 템플릿은 그 과정의 담당 범위. 담당 기수만 있는 직원도 그 기수가 속한 과정의 과정 템플릿은 본다(조회만).
- 전체 템플릿은 조회 권한이 있으면 보고, 추가·수정·삭제는 데이터 범위 전체만.
- 변수 목록·미리보기는 메시지 템플릿 또는 봇 작업 조회 권한, 기수 값은 그 기수가 둘 중 하나의 범위 안일 때.
- 템플릿을 쓰는 과정·기수 삭제는 RESTRICT로 409 `in_use`(DB-2 결정, 테스트로 확인).

## 주요 결정
- G12(사용자 결정): 한글 이름 변수, 날짜 형식·계산, 역할·채널 멘션만(@everyone·@here 막음), 담당자 변수는 태그만, 사용자 변수 유형·20개, 원본 베이스캠프 변수 없앰.
- 원본 템플릿·작업을 가져올 때 `${key}` → `{이름}`으로 바꾸고 베이스캠프 변수가 남은 것은 보고한다(DB-12 계획에 적음).
- 원본처럼 템플릿 수정은 통째로(PUT), 범위는 바꿀 수 없다. 작업은 템플릿을 복사해 쓰므로 템플릿을 지워도 작업은 그대로.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1162개 통과(통합 포함). DBML 파서 검증(58개 테이블).
- 새 테스트: `tests/unit/discord/test_message_variables.py`(원본 치환 테스트를 새 문법으로 옮긴 골든: 기수 값·주차/일차/종강까지 경계·서울 날짜·사용자 변수 우선순위·값 없음·2000자 / 문법 오류·형식·계산·D-day·멘션·담당자·멘션 바꾸기·유형 검사·선언 검사), `tests/api/test_discord_message_templates.py`(CRUD·정렬·분류·중복 409·검사 422·감사 로그, 범위별 보기·쓰기, 쓸 수 있는 기수, 변수 값과 담당자 태그(운영 매니저 직위만), 미리보기(멘션·값 오류·검사만·봇 작업 권한·범위 밖 403), 템플릿이 있는 기수 삭제 409).
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-6 봇 작업 정의·대상(템플릿 복사·대상 기수 범위 검사).
- DB-7에서 보낼 때 `resolve_mentions`와 `allowed_mentions`(역할·사용자만)를 쓴다.

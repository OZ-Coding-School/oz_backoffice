# 157. 담당자 변수가 비면 이름 글자 그대로 (DB-5e)

- 상태: PR 진행 중
- 관련 PR: #PR
- 관련 결정: `docs/decisions.md` G29 (G12 보완)
- 계획: `docs/implement_plans/discord_frontend.md` FD-4a 확인 중 백엔드 보완
- 이전 기록: [155. 미리보기 담당자 이름 (DB-5d)](155_discord_preview_user_names.md)

## 배경
FD-4a 화면 확인 중 사용자가 `{조교}`·`{운영 매니저}`에 담당자가 없을 때 빈 값으로 나가 "늦은 제출은 에게 먼저 알려 주세요."처럼 문장이 깨지는 것을 보고, 빈 값이면 `조교`·`운영 매니저` 글자 그대로 나가게 해 달라고 했다(G29).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/message_variables.py` | `_staff(members, fallback)`: 담당자가 없으면 변수 이름 글자. `render_message` 경고는 담당자가 없을 때 "…'조교' 글자로 나갑니다." |
| `tests/unit/discord/test_message_variables.py` | 담당자가 없으면 `문의: 조교 / 운영 매니저`와 경고 두 개 |

- 시스템 변수 값(`system_values`)에서 바꾸므로 미리보기, 예약 메시지 실행, `GET /admin/discord/message-variables`의 `values`가 모두 같다. API 응답 형식은 그대로라 생성 타입은 바뀌지 않는다.

## 주요 결정
- G29 (사용자): 담당자가 없으면 이름 글자 그대로. 경고는 남겨 화면에서 알 수 있게 한다.

## 검증
- 백엔드 ruff·format·mypy(소스·테스트)·lint-imports·pytest 전체(1359) 통과.

## 남은 작업
- FD-4a 봇 작업 목록·상세 패널.

# 155. 미리보기 담당자 이름 (DB-5d)

- 상태: 완료
- 관련 PR: #263
- 관련 결정: `docs/decisions.md` G27, F122(FD-3 화면)
- 계획: `docs/implement_plans/discord_frontend.md` FD-3a 앞 백엔드 보완
- 이전 기록: [154. 메시지 템플릿 목록 보완 (DB-5c)](154_discord_message_template_list.md)

## 배경
FD-3a 화면 확인 중 사용자가 템플릿 작성 화면에 디스코드 메시지 모양의 미리보기를 넣어 달라고 했다. `{조교}`·`{운영 매니저}`는 치환하면 `<@디스코드 ID>`라 화면이 이름을 알 수 없어, 미리보기 응답에 이름을 더한다(G27).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/message_variables.py` | `Mentions.user_names`: 치환 결과에 태그한 ID 중 그 기수의 조교·운영 매니저인 사람의 이름 |
| `discord/presentation/message_template_router.py` | `POST /admin/discord/message-previews` 응답 `mentions.user_names` |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

## 주요 결정
- G27 (사용자): 담당자 태그 이름은 백엔드가 준다. 미리보기는 FD-3a에 넣고 디스코드 라이트·다크 색을 앱 테마에 맞춘다.

## 검증
- 백엔드 ruff·format·mypy(소스·테스트)·lint-imports·pytest 전체(1358) 통과. 미리보기 API 테스트에 `user_names` 확인.

## 남은 작업
- FD-3a 메시지 템플릿 목록·패널·미리보기.

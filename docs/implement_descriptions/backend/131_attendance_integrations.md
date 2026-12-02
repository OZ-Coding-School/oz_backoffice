# 131. Slack·Discord 어댑터와 연결 상태 (AT-2)

- 상태: 완료
- 관련 PR: #230
- 관련 결정: `docs/decisions.md` T5·T9·T10
- 계획: `docs/implement_plans/attendance_backend.md` AT-2
- 이전 기록: [130. 출결 모델·마이그레이션·권한 코드 (AT-1)](130_attendance_models.md)

## 배경
출결 감시는 Slack(ZEP 로그 수집·운영진 알림)과 Discord(수강생 안내)를 쓴다. 이번 PR은 두 서비스의 클라이언트와 드라이버 선택, 봇 연결 상태·디렉터리 조회 API를 만든다. 수집·발송은 AT-7·AT-9에서 이 클라이언트를 쓴다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `integrations/slack/client.py` | Slack Web API: `call`(ok=false → `SlackApiError`, 429는 `Retry-After`만큼 기다려 3번까지·30초 상한), `auth_test`, 채널·멤버 목록(커서 페이지, 봇·삭제 계정 제외) |
| `integrations/slack/signature.py` | 요청 서명 검증(HMAC-SHA256, ±300초) — AT-7 웹훅이 쓴다 |
| `integrations/discord/client.py` | Discord REST v10: `Bot` 토큰, 429는 `retry_after`만큼, 봇 정보·서버·텍스트 채널(텍스트·공지만, 위치순)·서버 멤버(1000명씩 `after`, 봇 제외) |
| `core/config.py`, `.env.example` | `SLACK_DRIVER`(console/slack)·`SLACK_BOT_TOKEN`·`SLACK_SIGNING_SECRET`·`SLACK_TEAM_ID`, `DISCORD_DRIVER`(console/discord)·`DISCORD_BOT_TOKEN` |
| `core/messaging.py` | 드라이버 선택: console(개발, 호출 없음, 운영이면 not_configured) · not_configured(토큰 없음) · ready |
| `attendance/domain/messaging.py` | 디렉터리 포트(Protocol)와 값, `MessagingError` |
| `attendance/infrastructure/messaging.py` | 클라이언트를 포트로 감싸는 게이트웨이(외부 오류 → 오류 코드만 담은 `MessagingError`) |
| `attendance/application/connection.py` | 연결 상태(실패해도 `state: error` + 오류 코드), 디렉터리(console이면 빈 목록, 설정 없음 503 `*_not_configured`, 실패 503 `*_unavailable`), Slack 워크스페이스 ID 일치 검사 |
| `attendance/presentation/connection_router.py` | `GET /admin/attendance/connection`, `/slack/channels`, `/slack/members`, `/discord/guilds/{guild_id}/channels` — `attendance.settings.read`(어느 기수 범위든) |
| `docs/operations/*` | Slack 앱 스코프·Signing Secret, Discord 봇 SERVER MEMBERS INTENT, 운영 환경 변수 |

## 주요 결정
- T5: 토큰은 환경 변수에만 두고 응답·로그에 넣지 않는다. T10: Discord 봇은 디스코드 관리와 공유.
- 디렉터리는 외부 목록이라 페이지 없이 한 번에 준다(설정 화면 고르기용).
- 응답 스키마 이름에 `Attendance` 접두를 붙였다. 처음 쓴 `MemberResponse`가 기존 회원 응답 이름과 겹쳐 OpenAPI가 기존 스키마 이름을 바꿨기 때문이다(기존 프론트 타입이 깨짐 → 이름을 바꿔 기존 스키마는 그대로).
- 포트 타입은 domain에 둔다. infrastructure가 application을 import할 수 없는 계층 규칙 때문이다.

## 발견한 문제와 해결
- 위의 OpenAPI 스키마 이름 충돌.
- import-linter 계층 위반(infrastructure → application) → 포트를 domain으로 옮김.

## 검증
- ruff, mypy(src·tests), lint-imports(11 계약), pytest 1061개 통과(통합 포함). respx로 Slack·Discord 호출을 고정(서명 경계 300초, 429 재시도·상한, ok=false, 네트워크 오류, 페이지).
- 프론트 `openapi.json`·`schema.gen.ts` 재생성(추가만), typecheck·format 통과.
- 실제 Slack·Discord 연결은 외부 준비물(외부 준비물 9) 뒤 확인. CI 통과 후 병합(백엔드 PR).

## 남은 작업
- AT-3 출결 설정 API(알림 담당 계산 함수 포함).

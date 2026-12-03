# 135. 디스코드 채널·카테고리·역할 관리 (DB-4)

- 상태: 완료
- 관련 PR: #238
- 관련 결정: `docs/decisions.md` G3·G9·G10
- 계획: `docs/implement_plans/discord_backend.md` DB-4
- 이전 기록: [134. 디스코드 서버 API (DB-3)](134_discord_guilds.md)

## 배경
원본 어드민의 서버 상세에서 하던 채널·카테고리·역할 조회와 변경을 옮긴다. 봇 없이 백엔드가 Discord REST로 직접 바꾼다(G2·G3).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `integrations/discord/client.py` | 채널 하나 조회(403·404면 None)·만들기·수정·삭제, 역할 만들기·수정·삭제·순서, 채널 덮어쓰기·역할 색/표시/멘션 값, 오류에 Discord 오류 문장(`message`, 300자) |
| `discord/domain/permissions.py` | 권한 이름·비트(`DiscordPermission`), 위험 권한(관리자·서버 관리·역할 관리·채널 관리·추방·차단·웹훅), 채널 종류, 덮어쓰기 병합·표시 규칙, 모르는 비트 보존 |
| `discord/domain/guilds.py` | 채널·역할 값 확장, 덮어쓰기 값, 변경 포트, 채널·역할 캐시 포트 |
| `discord/application/guild_resources.py` | `GuildResourceService`: 채널 트리·만들기·수정·삭제, 역할 목록·만들기·수정·삭제·순서. 서버별 범위는 `GuildService.require_access` |
| `discord/infrastructure/` | 채널·역할 Redis 캐시(`oz:discord:guild:{id}:channels`·`:roles`, 60초), 게이트웨이 변경 메서드 |
| `discord/presentation/guild_resource_router.py` | `GET·POST …/{guild_id}/channels`, `PATCH·DELETE …/channels/{channel_id}`, `GET·POST …/roles`, `PATCH …/roles/positions`, `PATCH·DELETE …/roles/{role_id}` |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 규칙 (원본 그대로)
- 채널 트리: 카테고리(위치순)와 그 안의 채널, 카테고리 밖 채널. 텍스트 계열이 음성보다 먼저.
- 채널 덮어쓰기: 역할별 보기·보내기만 요청대로 바꾸고, 멤버별 설정과 그 밖의 비트는 그대로 둔다. 요청에 없는 역할의 보기·보내기는 inherit. 그런 설정이 있으면 `has_other_overwrites`. 수정은 캐시가 아닌 최신 채널을 기준으로 합친다. 다른 서버의 채널은 404 `channel_not_found`.
- 역할: 위부터 정렬, `manageable` = 연동 역할·@everyone이 아니고 봇의 가장 높은 역할보다 아래. 연동 역할 수정·삭제와 @everyone 삭제는 422 `role_not_editable`. 수정은 화면이 모르는 권한 비트를 그대로 둔다.
- 삭제는 이름이 같아야 한다(422 `confirm_mismatch`).
- 위험 권한을 붙이거나 떼는 것은 최고 관리자만(403 `dangerous_permission_super_admin_only`, G9).
- Discord 오류: 403 → 409 `discord_missing_permissions`(봇 권한·역할 순서), 400 → 422 `discord_bad_request`(Discord 문장 포함), 404 → 404 `discord_resource_not_found`, 그 밖 → 503.
- 변경은 Discord 감사 로그 사유 `[admin] 이름: 동작`과 `audit_logs`(`discord.channel.*`·`discord.role.*`, 대상 서버·ID·이름)에 남긴다.

## 주요 결정
- 계획(DB-4)·결정(G9)과 원본 규칙을 따랐고 새 결정은 없다.
- 원본의 400 응답은 백엔드 규칙(검증 실패 422)에 맞췄고, 오류 코드는 소문자로 바꿨다. 역할 목록은 `{items}`로 준다.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1110개 통과(통합 포함).
- 새 테스트: `tests/unit/discord/test_discord_permissions.py`(병합 시 멤버·다른 비트 보존, 빈 덮어쓰기 제거, 위험 권한 변경 판정, 모르는 비트 보존), `tests/api/test_discord_guild_resources.py`(트리 정렬·캐시, 만들기 페이로드·감사 로그 사유, 수정 병합, 삭제 이름 확인, 다른 서버 채널, 카테고리 규칙, 역할 정렬·manageable·색, 모르는 비트 보존, 연동·@everyone 거부, 순서, 위험 권한 403, 범위, Discord 403·400 변환, audit_logs).
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-5 메시지 템플릿·변수·미리보기.

# 134. 디스코드 서버 API (DB-3)

- 상태: 완료
- 관련 PR: #237
- 관련 결정: `docs/decisions.md` G3·G4·G9·G10
- 계획: `docs/implement_plans/discord_backend.md` DB-3
- 이전 기록: [133. 학사 응답·수정에 디스코드 칸 (DB-2)](133_discord_academy_fields.md)

## 배경
원본 어드민의 서버 화면(봇이 들어간 서버 목록·상세, 서버 연결·해제, 봇 초대 링크, 봇 상태 점검)을 옮긴다. 봇 컨테이너 없이 백엔드가 Discord REST로 직접 읽는다(G2·G3).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `integrations/discord/client.py` | 봇 서버 목록(200개씩, `with_counts`), 서버 상세(403·404면 None), 역할·채널 전체 조회, 봇 멤버 역할, 애플리케이션 ID(한 번만 조회), 변경 요청의 감사 로그 사유 `X-Audit-Log-Reason`(DB-4부터 사용) |
| `discord/domain/guilds.py` | 서버·역할·채널 값, Discord 조회 포트·캐시 포트·`discord_guilds` 리포지토리 포트, 봇 필수 권한(관리자)·봇이 관리하는 역할 이름 규칙(`<과정 코드> <기수>기`·캠프원·별명을수정해주세요!) |
| `discord/application/guilds.py` | `GuildService`: 목록(이름순, 연결 여부·종류 필터, 권한별로 거름), 상세, 초대 링크, 연결·해제, 봇 점검. Discord 403·404 → 404 `guild_not_found`, 그 밖 → 503 `discord_api_error`, 토큰 없음 → 503 `discord_not_configured` |
| `discord/infrastructure/` | Redis 캐시(`oz:discord:guilds`·`oz:discord:guild:{id}`, 5분), REST 게이트웨이, `discord_guilds` 리포지토리(서버 대상 작업 여부, 기수의 결과 채널 이름) |
| `composition/discord_cohorts.py` | 기수 서버 연결: `cohorts.discord_guild_id`를 서버 ID로 찾고, 바꿀 때는 학사 서비스 `update_cohort`로 바꿔 감사 로그도 학사 규칙대로 남긴다 |
| `discord/presentation/guild_router.py` | `GET /admin/discord/guilds`, `GET …/bot-invite`, `GET …/{guild_id}`, `POST·DELETE …/{guild_id}/connection`, `GET …/{guild_id}/bot-health` |
| `main.py`, `api/v1.py` | 조립·라우터 등록 |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 권한 (G9)
- 라우터는 `discord.guild.read`(연결·해제는 `manage`)가 어느 범위든 있는지 본다.
- 서비스가 서버별로 다시 본다: 기수 서버는 그 기수의 담당 범위, 수료생·취업지원 서버와 미연결 서버는 데이터 범위 전체인 직위만. 목록도 같은 규칙으로 거른다.

### 연결·해제 (원본 규칙)
- 연결: 이미 연결된 서버(어느 종류든) 409 `guild_already_connected`, 이미 서버가 있는 기수 409 `cohort_guild_already_linked`, 봇이 없는 서버는 캐시가 아닌 최신 정보로 확인해 404. 수료생·취업지원은 `discord_guilds`에 행을 만들고 감사 로그 `discord.guild.connect`.
- 해제: 연결되지 않은 서버 404 `guild_not_connected`. 수료생·취업지원 서버는 서버 대상 봇 작업이 있으면 409 `guild_in_use`, 행 삭제·감사 로그 `discord.guild.disconnect`. 기수 서버는 `cohorts.discord_guild_id`를 비운다.
- 연결이 바뀌면 서버 목록·그 서버 캐시를 지운다.

### 봇 점검 (원본 규칙, 캐시 없이)
- 관리자 권한(@everyone + 봇 역할 권한 비트), 봇의 가장 높은 역할, 연결 기수의 관리 역할이 봇 역할보다 아래인지(역할이 없으면 null — 봇이 만든다), 켜진 작업의 결과 채널이 있는지(없어도 healthy에는 영향 없음).

## 주요 결정
- 계획(DB-3)과 원본 규칙을 그대로 따랐고 새 결정은 없다. 봇 초대 권한은 원본 결정대로 관리자, 기수 서버 연결은 기존 칸(G4), 캐시 시간은 계획의 5분.
- 외부 목록이라 서버 목록은 페이지 없이 `{items}`로 준다(출결 디렉터리 API와 같은 방식).

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1100개 통과(통합 포함).
- 새 테스트: `tests/api/test_discord_guilds.py`(목록 범위·필터·캐시·refresh, 초대 링크, 상세 범위, 수료생·기수 연결과 409·404·422, 해제와 작업 있으면 409, 연결 후 캐시 무효화, 봇 점검, 401·403·503), `tests/unit/integrations/test_discord_client.py`(페이지 넘김, 404 → None, ID 캐시, 감사 로그 사유 헤더).
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-4 채널·카테고리·역할 관리.

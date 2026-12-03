# 80. FD-1 디스코드 모듈 · 서버 목록·연결

- 상태: 완료
- 관련 PR: #258
- 관련 결정: `docs/decisions.md` F118(레일·패널·기수 패널 서버 이름), G25(수료생·취업지원 한 종류), F116(선 구현 → 피드백 → 최종 Figma), G4·G9(서버 연결·권한), F59(만든 메뉴만), F68(패널), F85(Segmented)
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-1
- 이전 기록: [79. FD-0 학사·직원 패널의 디스코드 칸](79_discord_admin_fields.md), 백엔드 [134. DB-3 서버](../backend/134_discord_guilds.md), [153. 서버 종류 하나로](../backend/153_merge_alumni_internship_guild.md)

## 배경
디스코드 관리 화면의 첫 PR. 봇이 들어간 서버를 보고 기수 서버 또는 수료생·취업지원 서버로 연결·해제한다(DB-3 API). 기수 서버 연결을 이 화면 한 곳으로 모으고, 학사 기수 패널은 연결된 서버 이름만 보여 준다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `apps/frontend/src/components/icons/discord.tsx` | `DiscordIcon`(앱 아이콘을 뒤집은 모양 — 밝은 둥근 사각형 안에 로고를 비움, 레일·빈 상태), `DiscordLogo`(로고만, 머리 아이콘 타일) |
| `apps/frontend/src/features/staff/nav.ts` | 레일 '디스코드' 모듈(행정 업무 다음) › '서버'(`discord.guild.read`) |
| `apps/frontend/src/routes/_staff/admin/discord/guilds.tsx` | `/admin/discord/guilds?linked=&type=&q=&guild=` 검색 파라미터 검증(서버 ID는 숫자로 읽혀도 문자열로), loader에서 목록 미리 불러오기 |
| `apps/frontend/src/features/admin-discord/api.ts` | 목록(60초 staleTime, 백엔드 5분 캐시)·[새로고침](`refresh=true` 응답으로 캐시 교체)·봇 초대 링크·연결·해제(응답으로 캐시 고침, 학사 캐시 무효화)·`useGuildNames`(서버 ID → 이름) |
| `.../components/guilds-page.tsx` | 머리 [새로고침]·[봇 추가](관리 권한), 종류 선택·검색(입력이 멈추면 주소에), 탭 전체·연결됨·미연결 + 건수, 표(서버·종류·연결 기수·멤버·접속 중·연결), 행 → 패널, 빈 상태·오류 |
| `.../components/guild-sheet.tsx` | 서버 패널(F68): 서버 정보(아이콘·이름·ID·멤버·접속), 연결(상태·종류·연결 기수), [연결] → 연결 폼(종류 Segmented, 기수면 과정 → 기수, 이미 서버가 있는 기수는 '연결됨'으로 막음, 수료생·취업지원은 데이터 범위 전체 권한만), [연결 해제] 확인 창(작업이 있으면 409 이유를 창 안에) |
| `.../components/parts.tsx` | 서버 아바타(아이콘 없으면 첫 글자), 종류 배지(기수 파랑·수료생·취업지원 보라), 연결 배지 |
| `apps/frontend/src/features/admin-academy/components/cohort-sheet.tsx`, `bootcamps-page.tsx` | 기수 패널 '외부 연동 정보'의 디스코드 서버: 이름(작게 ID) + 서버 패널 링크, 없으면 '연결 안 됨 · 서버에서 연결하기', 서버 조회 권한이 없으면 ID만. ID 입력 없앰. 기수 표의 칸도 서버 이름 |
| 테스트 | `guilds.test.tsx`(표·탭·종류·검색·새로고침·기수 연결·수료생·취업지원 연결·범위 권한·해제 409·조회 전용), `academy.test.tsx`(서버 이름·링크, ID만) |

## 주요 결정
- F118 (사용자): 레일 아이콘은 디스코드 앱 아이콘을 밝고 어두운 부분을 뒤집은 모양, 머리 타일은 기존 보라 색에 흰 로고. 행 → 오른쪽 패널, 상세 페이지는 FD-2. 기수 패널은 서버 이름 표시 + 연결은 디스코드 화면에서만.
- G25 (사용자): 수료생 서버와 취업지원 서버는 같은 서버라 종류를 하나로(백엔드 #257 먼저), 이름 '수료생·취업지원'.

## 검증
- 프론트 lint·format·typecheck·단위 테스트·build·E2E 통과.
- 개발 백엔드는 `DISCORD_DRIVER=console`이라 서버 목록이 `discord_not_configured`다. 화면 확인은 목록 응답을 모킹한 미리보기(서버 5개: 기수 연결 2·수료생·취업지원 1·미연결 2)로 했다. 개발 DB에는 헬스케어 8기·1인창업 8기에 가짜 서버 ID(`1100000000000000001`·`…002`)를 넣었다(확인 뒤 지워도 된다).
- 사용자 로컬 확인 후 Figma 반영, CI(프론트·E2E) 통과 후 병합.

### Figma (`OZ 백오피스` 파일, F116 최종 디자인)
- 새 페이지 'Admin - 디스코드': 서버 목록, 서버 패널(연결됨), 서버 연결 폼 — 1440 라이트·다크.
- Admin - 학사 관리: 기수 패널(디스코드 서버 이름) 라이트·다크.

## 남은 작업
- FD-2 서버 상세(채널·역할·봇 점검), 패널 머리에 상세 링크.

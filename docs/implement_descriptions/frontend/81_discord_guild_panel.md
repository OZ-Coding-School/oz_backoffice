# 81. FD-2a 넓은 서버 패널 · 정보 탭(봇 점검)

- 상태: 완료
- 관련 PR: #259
- 관련 결정: `docs/decisions.md` F119(넓은 패널·탭·봇 점검 섹션·PR 셋), F118(서버 화면), F116(선 구현 → 피드백 → 최종 Figma), F59(만든 탭만), F68(패널)
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-2
- 이전 기록: [80. FD-1 디스코드 모듈 · 서버 목록·연결](80_discord_guilds.md), 백엔드 [134. DB-3 서버](../backend/134_discord_guilds.md)

## 배경
FD-2 서버 상세(채널·역할·봇 점검)의 첫 PR. 처음에는 원본 어드민처럼 상세 페이지(`/admin/discord/guilds/{id}`)를 만들었으나, 사용자 피드백으로 상세 페이지를 없애고 목록에서 여는 넓은 슬라이드 패널에 모았다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `apps/frontend/src/features/admin-discord/components/guild-sheet.tsx` | 패널 폭 880px(`w-220`), 머리 [새로고침]·[연결]/[연결 해제], 탭 '정보'(채널·역할은 다음 PR), 연결 기수 옆 [기수 보기](학사 조회 권한일 때 학사 기수 패널로), 정보 탭 아래 봇 점검 섹션 |
| `.../components/bot-health.tsx` | 봇 점검 섹션: 상태 띠(문제 N개 / 정상) + [다시 점검], 봇 권한(빠지면 [봇 다시 추가] — 관리 권한일 때 초대 링크)·역할 순서·결과 채널 세 칸, 항목마다 정상·문제·주의 아이콘과 이유 |
| `.../api.ts` | `GET /admin/discord/guilds/{id}?refresh=true`로 한 서버 새로고침(목록 캐시를 고치고 봇 점검 다시), 봇 점검 조회(staleTime 0), 문제 수 계산(빠진 권한 + 봇 역할보다 위 역할. 없는 역할·채널은 첫 실행 때 만들어지므로 주의) |
| `apps/frontend/src/routes/_staff/admin/discord/guilds.tsx` | 주소는 그대로 `?guild=` (상세 라우트 없음) |
| 테스트 | `guilds.test.tsx`: 정보 탭·[기수 보기]·봇 점검 문제와 이유, [다시 점검]·[새로고침], 조회 전용은 [기수 보기]·관리 버튼 없음 |

## 주요 결정
- F119 (사용자): 상세 페이지 없이 넓은 슬라이드 패널, 탭 정보 · 채널 · 역할, 봇 점검은 정보 탭 아래 섹션. PR은 FD-2a(패널 + 정보) → FD-2b(채널) → FD-2c(역할).

## 검증
- 프론트 lint·format·typecheck·단위 테스트(498)·build·E2E(60) 통과.
- 개발 백엔드는 `DISCORD_DRIVER=console`이라 서버 API가 `discord_not_configured`다. 화면 확인은 서버·봇 점검 응답을 모킹한 미리보기(문제 있는 서버·정상 서버)로 했고, 사용자 확인을 받았다.
- CI(프론트·E2E) 통과 후 병합.

### Figma (`OZ 백오피스` 파일, F116 최종 디자인)
- Admin - 디스코드: 서버 패널 정보 탭(봇 점검 문제·정상), 서버 연결 폼 — 1440 라이트·다크로 교체. FD-1의 좁은 패널 화면은 '이전 화면' Section으로 옮김.

## 남은 작업
- FD-2b 채널 탭, FD-2c 역할 탭.

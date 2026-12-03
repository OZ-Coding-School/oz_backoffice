# 84. FD-3a 메시지 템플릿 목록·패널·본문 미리보기

- 상태: 완료
- 관련 PR: #264
- 관련 결정: `docs/decisions.md` F123(본문 섹션에서 원문·편집 | 미리보기 전환, 디스코드 메시지 모양), F122(표 + 넓은 패널, 과정·기수 필터는 그 범위 템플릿만, 큰 입력칸 + 변수 칩), F119(넓은 패널), F116(선 구현 → 피드백 → 최종 Figma), G12(변수 문법), G26(목록 과정·기수 이름·검색·범위별 건수), G27(미리보기 담당자 이름)
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-3
- 이전 기록: [83. FD-2c 서버 패널 역할 탭](83_discord_roles.md), 백엔드 [137. DB-5b 메시지 템플릿](../backend/137_discord_message_templates.md), [154. DB-5c 템플릿 목록 보완](../backend/154_discord_message_template_list.md), [155. DB-5d 미리보기 담당자 이름](../backend/155_discord_preview_user_names.md)

## 배경
디스코드 모듈의 두 번째 메뉴. 원본 어드민의 메시지 템플릿 관리(목록·만들기·수정·삭제)를 옮기고, 예약 메시지 작업에서 골라 쓸 본문을 실제로 디스코드에 어떻게 보이는지 확인할 수 있게 한다. 사용자 피드백으로 본문 미리보기를 FD-3b에서 이 PR로 당겼고(F123), 미리보기는 디스코드 메시지 모양과 최대한 같게 만들었다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `apps/frontend/src/features/admin-discord/message-templates.ts` | 타입·라벨(범위·분류·변수 유형·입력 방식·시스템 변수 종류), 목록(무한 스크롤 50개, 기수 또는 과정 필터)·단건·시스템 변수·미리보기 조회, 만들기·수정·삭제, `scopeTarget`·`canManageTemplate`(백엔드 범위 규칙과 같게, 버튼 숨김용)·`splitBody`(`{{`·`}}` 처리)·`discordTimestamp`('오늘 오후 3:42' · '어제 …' · '2026. 12. 5. …') |
| `.../components/message-templates-page.tsx`, `routes/_staff/admin/discord/message-templates.tsx` | `/admin/discord/message-templates?scope=&category=&bootcamp=&cohort=&q=&template=` 머리 [템플릿 추가], 과정·기수 선택(그 범위 템플릿만)·분류·검색, 범위 탭(전체 보기·공통·과정·기수 + 건수), 표(템플릿·범위·과정·기수·분류·변수 수·수정일) → 넓은 패널 |
| `.../components/template-sheet.tsx` | 패널(880px) 조회: 기본 정보·본문(**원문 \| 미리보기**, 처음엔 미리보기)·사용자 변수, 머리 [수정]·[삭제](범위 권한이 있을 때) |
| `.../components/template-form.tsx` | 추가·수정 폼: 기본 정보(범위는 추가 때만 — 쓸 수 있는 범위만, 과정·기수 선택), 본문(**편집 \| 미리보기**, 시스템·사용자 변수 칩을 누르면 커서 자리에 `{이름}`, n/2,000자), 사용자 변수(맨 위 점선 [변수 추가], 카드마다 이름·유형·입력 방식·기본값·선택지·설명, 20개까지), 입력 확인·저장 전 떠나면 확인 |
| `.../components/template-preview.tsx` | 본문 미리보기: 조건(미리볼 기수 — 템플릿 범위 안, 발송 시점, 사용자 변수 값 — 기본값으로 시작·저장 안 함) → 400ms 뒤 `POST message-previews` → 디스코드 메시지, 글자 수·초과 배지, 오류·값이 없는 변수(변수 이름 그대로 보인다는 안내)·확인할 것 |
| `.../components/discord-message.tsx`, `.../discord-markdown.ts` | 디스코드 메시지 모양: 봇 프로필(OZ 마크)·'OZ 봇'·[앱] 배지·시각, 직접 만든 디스코드 마크다운 해석(굵게·기울임·밑줄·취소선·스포일러(누르면 보임)·인라인 코드·코드 블록·`>`·`>>>` 인용·`#`~`###` 제목·`-#` 작은 글씨·목록(중첩·번호)·`[글자](주소)`·주소 링크(http·https만), 역할·채널·담당자·@everyone 멘션 알약) |
| `.../components/template-parts.tsx` | 범위 배지, 원문 보기(변수는 보라 칩), 사용자 변수 요약 |
| `apps/frontend/src/styles/index.css`, `tokens.md` | 디스코드 라이트·다크 색 `--discord-*`(앱 테마를 따름)·글자 `text-discord*` |
| `apps/frontend/src/components/panel.tsx` | `PanelSection`에 제목 줄 오른쪽 `actions`(본문 전환 버튼) |
| `apps/frontend/src/lib/utils.ts` | tailwind-merge에 디스코드 글자 크기를 알려 글자 색과 함께 남게 |
| `apps/frontend/src/features/staff/nav.ts` | 디스코드 모듈 메뉴 '메시지 템플릿'(`discord.message_template.read`) |
| 테스트 | `discord-markdown.test.ts`(꾸밈·꾸밈 아닌 것·멘션·링크·블록·경계), `message-templates.test.tsx`(목록·건수·필터 요청, 패널 원문·미리보기, 추가·수정·삭제, 선택지 검사, 범위 권한·조회 전용, 미리보기 요청·값 입력 후 다시 요청, 편집 중 미리보기) |

## 주요 결정
- F122 (사용자): 표 + 넓은 오른쪽 패널. 과정·기수를 고르면 그 과정·기수의 템플릿만. 본문은 큰 입력칸 + 변수 칩.
- F123 (사용자, F122 변경): 미리보기는 FD-3a에, 패널 위쪽 탭이 아니라 본문 섹션 머리에서 바로 전환(조회는 원문 | 미리보기 — 미리보기 먼저, 편집은 편집 | 미리보기). 디스코드 색을 앱 테마에 맞추고, 마크다운 해석은 새 의존성 없이 직접.
- 값이 없는 변수 안내는 보내는 조건이 아니라 미리보기에서 보이는 모습 기준으로 쓴다(사용자 피드백).

## 발견한 문제와 해결
- `text-discord-h1`과 `text-discord-header`를 `cn`으로 합치면 tailwind-merge가 같은 묶음으로 보고 하나를 지웠다 → 디스코드 글자 크기를 글자 크기 목록에 추가(테스트 추가).
- 색 토큰 `--color-discord-code`와 글자 토큰 `--text-discord-code`가 같은 이름이라 `text-discord-code`가 글자 색까지 바꿔 인라인 코드가 안 보였다 → 색 토큰을 `discord-code-bg`로 바꿈.

## 검증
- 프론트 lint·format·typecheck·단위 테스트(526)·build·E2E(60) 통과.
- 실제 백엔드에 연결한 화면 캡처(라이트·다크)로 사용자 확인·승인, CI(#264) 통과.

### 확인용 목데이터 (개발 DB `discord_message_templates`)
- 공통 3·과정 2·기수 2개. '헬스케어 개강 안내'(제목·인용·중첩 목록·링크·채널 멘션·선택지 변수), '주간 일정 안내'(번호 목록·취소선·인라인 코드·스포일러), '주간 운영만족도 설문'(값이 없는 변수 경고).

### Figma (`OZ 백오피스` 파일, F116 최종 디자인)
- Admin - 디스코드: 메시지 템플릿 목록·상세(본문 미리보기)·수정 중 미리보기·추가 — 1440 라이트·다크.

## 남은 작업
- FD-3b 본문 도우미(날짜 형식·계산, 역할·채널 멘션 고르기).

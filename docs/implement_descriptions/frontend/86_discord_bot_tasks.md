# 86. FD-4a 봇 작업 목록·상세 패널

- 상태: PR 진행 중
- 관련 PR: #PR
- 관련 결정: `docs/decisions.md` F126(목록 탭·넓은 패널, 쉬운 말 일정, 본문 디스코드 미리보기, 미리보기 조건은 본문이 쓰는 변수만), F125(FD-4 PR 분할), F123(본문 미리보기 먼저), F116(선 구현 → 피드백 → 최종 Figma), G28(목록 다음 실행·검색·건수), G29(담당자 변수 빈 값 → 이름 글자)
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-4
- 이전 기록: [85. FD-3b 메시지 템플릿 본문 도우미](85_discord_template_body_helpers.md), 백엔드 [156. 봇 작업 목록 보완 (DB-6c)](../backend/156_discord_bot_task_list.md), [157. 담당자 변수 빈 값 (DB-5e)](../backend/157_discord_staff_variable_fallback.md)

## 배경
디스코드 모듈의 세 번째 화면. 기수 서버 역할부여·예약 메시지와 수료생 서버 역할부여 작업을 보고 켜고 끄고 지운다. 등록·수정(FD-4b)과 대상 기수 관리·수동 실행(FD-4c)은 다음 PR이다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `features/admin-discord/bot-tasks.ts` | 타입·라벨(종류·대상 상태·기수 단계·실행 상태·실패 분류), Query(목록 무한 50개·단건·다음 실행·최근 실행 20개), 켜기/끄기·삭제 뮤테이션, `scheduleSummary`(cron → 매일·평일·주말·매주 요일·매월·매년·N분마다·매시·N시간마다·여러 시각, 못 풀면 '반복 일정') |
| `components/bot-tasks-page.tsx` | `/admin/discord/tasks?type=&active=&q=&task=&tab=`: 켜짐 세그먼트·검색, 종류 탭(전체 · 역할부여 · 예약 메시지 · 수료생 서버 + 건수), 표(작업·종류·일정·대상·대상 상태·다음 실행) |
| `components/bot-task-sheet.tsx` | 넓은 패널(880px) 탭 정보·대상·최근 실행. 머리 켜짐 스위치·[삭제](관리 권한만, 실행 중 409 문구). 정보: 기본 정보·일정(반복·다음 실행 5개)·메시지(채널·단계·종료일·작업 공통 값)·본문(미리보기 \| 원문) 또는 역할부여 결과 채널. 대상: 기수 카드(상태·꺼짐·다음 실행·마지막 실행·채널) 또는 서버 카드. 최근 실행: 시각·기수·dry run·실패 분류·수동/자동·상태 |
| `components/bot-task-parts.tsx` | 종류·실행 상태·대상 상태 배지 |
| `components/template-preview.tsx` | 봇 작업에서도 쓰게 `cohortIds`(대상 기수만)·`taskValues`·`targetValues`(저장된 값으로 시작)·`defaultAt`(다음 실행) 추가. 본문이 쓰는 변수에 따라 미리볼 기수·발송 시점만 보이고, 조건 줄은 이름 칸 180px · 입력 칸 384px 격자 |
| `body-helpers.ts` | `previewNeeds(body, system, user)`: 기수·발송 시점이 필요한지 |
| `features/staff/components/cohort-picker.tsx` | field 모양 폭을 바꾸는 `className` (기본 w-64 그대로) |
| `routes/_staff/admin/discord/tasks.tsx`, `features/staff/nav.ts` | 라우트, 디스코드 메뉴 '봇 작업'(서버와 메시지 템플릿 사이, `discord.task.read`) |

## 주요 결정
- F126 (사용자): 목록 탭은 전체 + 종류 3개, 상세는 넓은 패널 + 탭. 확인 중 요청으로 ① cron 식을 보이지 않고 쉬운 말로(비개발자 직원) ② 패널 본문을 디스코드 미리보기로 ③ 날짜·기수 변수를 쓰지 않으면 미리보기 조건을 숨기기 ④ 조건 줄을 깔끔하게 ⑤ 담당자 변수가 비면 이름 글자 그대로(백엔드 G29, #267).

## 발견한 문제와 해결
- 백엔드 미리보기는 기수가 있어야 본문을 바꿔 준다(`body: null`). 기수 칸을 숨겨도 첫 기수를 보내고, 볼 수 있는 기수가 없으면 본문을 그대로 보여 준다.
- 역할부여 대상 상태는 원본 규칙대로 모집 기간부터 개강 후 14일까지만 '진행'이라 개발 DB 기수(모두 지남)는 '종료'로 보인다(정상).

## 검증
- `lint`, `format:check`, `typecheck`, `npm test`(553), `build`, `e2e`(60) 통과.
- 컴포넌트 테스트: 탭 건수·표 내용·탭 필터 요청, 패널 탭(다음 실행·대상 카드·최근 실행), 메시지 본문 미리보기(대상 기수·저장 값·다음 실행, 기수만 보이고 발송 시점 숨김 → 원문), 켜기/끄기 PATCH·삭제 409 문구, 조회 권한만이면 버튼 없음. 단위: `scheduleSummary`·`previewNeeds` 경계값.
- 개발 DB 목데이터(작업 6개 · 대상 · 실행 이력 9건, 수료생 서버 연결 행 하나)로 라이트·다크 확인, Figma 'Admin - 디스코드' 라이트·다크 Section에 5화면씩 캡처.

## 남은 작업
- FD-4b 봇 작업 등록·수정 위저드, FD-4c 대상 기수 관리·수동 실행.

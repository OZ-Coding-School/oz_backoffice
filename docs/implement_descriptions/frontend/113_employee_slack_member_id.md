# 113. 직원 패널 Slack 멤버 ID (출결 T4)

- 상태: 완료
- 관련 PR: #315
- 관련 결정: `docs/decisions.md` T4·T27, 계획 `docs/implement_plans/attendance_frontend.md` §1(직원 패널 Slack 멤버 ID 줄)
- 백엔드: [backend/173](../backend/173_attendance_settings.md)(직원 Slack 멤버 ID API, #313)
- 이전 기록: [79. 학사·직원 패널의 디스코드 칸 (FD-0)](79_discord_admin_fields.md)

## 배경
출결 알림은 조교·매니저를 직원의 Slack 멤버 ID로 태그하고, AT-3c에서 출결 Slack 채널을 만들 때도 이 값으로 초대한다. 백엔드 API(`PATCH /admin/employees/{id}`의 `slack_member_id`)는 #313에 있었지만 화면에서 넣을 곳이 없었다. 계획은 FA-1에서 넣기로 했으나, 사용자 요청으로 AT-3c 전에 먼저 넣는다.

## 구현 내용
- `features/admin-employees/form.ts`
  - 폼에 `slack_member_id`를 더했다. `U`·`W`로 시작하는 영문·숫자(3~32자)만 받는다. 대소문자는 가리지 않는다.
  - 본문은 대문자로 바꿔 보낸다. 대소문자만 다르면 바뀌지 않은 것으로 보고, 비우면 `null`이다. 조직 관리 권한(`org.employee.manage`)이 있을 때만 보낸다.
- `features/admin-employees/components/employee-sheet.tsx`
  - '외부 연동 정보' 섹션의 디스코드 ID 아래에 'Slack 멤버 ID' 줄(조회 `—`, 수정은 같은 자리 입력 칸)을 더했다.
  - `?` 도움말: 출결 알림 태그·출결 Slack 채널 초대에 쓰이고, Slack 프로필 ⋯ → '멤버 ID 복사'로 얻는다.
  - 409 `employee_slack_id_taken`은 "다른 직원이 이미 쓰는 Slack 멤버 ID예요."로 보여 준다.

## 주요 결정
- 사용자 결정: 직원 패널 Slack 멤버 ID를 FA-1보다 먼저, AT-3c 전에 넣는다.
- 계획·기존 규칙을 따른 세부: 디스코드 ID(FD-0)와 같은 자리·같은 방식, 바뀐 칸만 보낸다.

## 검증
- `lint`, `format:check`, `typecheck`, `test`(658개), `build`, `e2e`(60개) 통과.
- 새 테스트: 본문 대문자·대소문자만 다를 때·비움·권한(`groups.test.ts`), 패널 형식 오류·대문자 저장·중복 안내(`employees.test.tsx`).
- 사용자 화면 확인 후 병합.
- 목데이터: 개발 DB 직원 1명(러닝 코치)의 Slack 멤버 ID를 예시 값 `U0EXAMPLE1`(실제 Slack 계정 아님)로 넣었다. 조직 설정 › 직원에서 그 직원을 열면 보인다.

## 남은 작업
- 출결 화면 FA-1에서 알림 담당의 Slack ID 없음 배지 → 이 패널 링크.
- Figma는 출결 화면을 모두 만든 뒤 한 번에.

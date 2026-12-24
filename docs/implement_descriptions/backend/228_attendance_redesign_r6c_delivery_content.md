# 228. 출결 재설계 R-6c: 히스토리 단건 응답에 보낸 알림 문구

- 상태: 완료
- 관련 PR: #381
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §7 R-6
- 이전 기록: [227 출결 재설계 R-6b: 히스토리 유형 10가지·알림·확인 필요](227_attendance_redesign_r6b_history_types.md)

## 배경

FR-3 Figma 초안을 보고 사용자가 히스토리 패널의 '보낸 알림'을 Slack·Discord 앱 메시지 모양 그대로 보여 주기로 했다(F172). R-6b 응답은 알림의 종류·상태·보낸 시각만 주므로, 화면 PR 앞에 실제 문구를 내려주는 백엔드 PR을 두었다(T96).

수강생 DM은 보낼 때 본문을 발송 행 `message.content`에 이미 남긴다. 운영진 Slack 알림은 보낸 내용을 저장하지 않았다.

## 구현 내용

### 도메인

- `history_record.py`: `SlackContent`(대체 글·블록·색 띠·태그 이름)를 두고, `HistoryDelivery`에 `slack`·`dm_content`를 더했다(단건 조회만 채움).
- `repositories.py`: `DeliveryStore.finish_alert`·`finish_update`가 보낸 Slack 메시지 `content`를 받는다.

### Slack 메시지 저장 (`alert_sender.py`, `deliveries.py`)

- 즉시 알림·종료 요약·미퇴실 공유를 보낼 때(성공·실패 모두 보내려던 메시지), 처리 줄로 고칠 때(성공만) 메시지를 발송 행 `message.slack`에 둔다. 다른 칸(`notice` 등)은 그대로다.
- 태그 이름(`mention_names`)은 보낸 때의 알림 담당 조교·매니저와 처리자다. 담당이 바뀌어도 보낸 모양 그대로 보여 준다.
- 저장하기 전에 보낸 알림은 `slack`이 없다.

### 조회 (`repositories.py`, `history_router.py`)

- 단건 조회(`GET …/attendance/histories/{id}`)만 `deliveries[].slack`(`text`·`blocks`·`color`·`mention_names`)과 `dm_content`를 준다. 목록은 응답이 커지지 않게 `null`.

## 주요 결정

- T96 (2026-12-24 사용자 결정): 보낸 문구를 히스토리 단건 응답에, Slack은 보내거나 처리 줄로 고칠 때마다 저장해 마지막으로 보낸 모양을 보여 준다.
- F172 (같은 날): FR-3 화면 확정(유형별 색, 알림·확인 필요 칸, 히스토리 패널의 Slack·Discord 메시지 모양).

## 검증

- 백엔드 `ruff`·`mypy`·`mypy tests`·`lint-imports`·`pytest` 전체 통과(1968).
  - 단위: 보낸 메시지·태그 이름 저장(보내기 실패도), 고치기 성공만 저장, 처리자 태그 이름.
  - 통합: `message.slack` 저장·고친 메시지로 바뀜, 원래 칸 유지.
  - API: 단건은 Slack 메시지·DM 본문, 목록은 `null`.
- 프론트 생성 타입 갱신, `typecheck`·`lint`·`format:check`·출결 vitest 통과.
- CI(#381) 통과.

## 남은 작업

- FR-3: 수강생 출결 상세 히스토리 표·히스토리 패널.

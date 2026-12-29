# 237. 휴가 신청 VA-3c-1: 승인된 휴가 날 출결 알림 끄기

- 상태: PR 진행 중
- 관련 PR: (PR 번호)
- 결정: [V17](../../decisions.md)
- 이전 기록: [233 VA-3a 운영진 처리 API](233_vacation_va3a_admin_api.md), [234 VA-3b-1 휴가 알림](234_vacation_va3b1_notices.md)

## 배경

휴가가 승인된 날에도 출결 감시는 그대로 돌아 QR 미스캔·ZEP 미입실·결석 처리 대상 같은 알림과 DM이 나갔다. 계획 VA-3c의 '휴가 날 출결 알림 끄기'를 먼저 백엔드로 만든다(V17 ④). 실시간 현황·수강생 출결 상세의 휴가 표시는 VA-3c-2.

## 구현 내용

- 승인된 휴가 날: 휴가 신청이 `APPROVED`이고 그 날(`vacation_days`)이 `ACTIVE`.
- 큐에 넣을 때 (`infrastructure/deliveries.py`): 아래 SQL에 `NOT EXISTS(승인된 휴가 날)` 조건(`_on_vacation(수강생, 날짜)`)을 넣었다.
  - 즉시 Slack 알림 `_ENQUEUE_ALERTS`, 히스토리 DM `_ENQUEUE_DMS`(경고 부여 확정·외출 처리 예정 포함)
  - 입실 점검 DM `_ENQUEUE_ENTRY_DMS`(날짜는 문구 값의 `day`)
  - 미퇴실 DM `_ENQUEUE_NO_CHECKOUT_DMS`, 미퇴실 공유의 대상 히스토리 `_ENQUEUE_NO_CHECKOUT_SHARE`(모두 휴가면 공유를 만들지 않는다)
- 보낼 때 다시 보기: 새 포트 `domain/repositories.ApprovedVacationDays.on_vacation(수강생들, 날짜)`와 구현 `infrastructure/vacations.TortoiseApprovedVacationDays`.
  - `AlertSender`(`vacations=` 선택 인자): 즉시 알림은 그 날이 휴가면 취소(이유 `vacation_day`, `domain/delivery.VACATION_DAY`). 종료 요약은 외출·결석 처리 대상·경고 처리 대기 줄에서 휴가 수강생을 빼고(모두 빠지면 특이사항 없음), 미퇴실 공유는 대상에서 빼고 아무도 없으면 기존대로 `no_targets` 취소.
  - `StudentDmSender`(`vacations=` 선택 인자): 입실 점검 DM은 `day`, 히스토리 DM은 히스토리 날짜로 보고 휴가면 `vacation_day` 취소. 운영진 [다시 보내기]도 같다.
  - 워커 `workers/tasks/attendance.py`가 두 발송기에 `TortoiseApprovedVacationDays()`를 넣는다.
- 히스토리 기록·이미 보낸 알림은 건드리지 않는다(V17 ②·③).

## 주요 결정

- V17: 승인된 휴가만, 즉시 알림·DM 전부 + 요약에서 빼기, 큐에 넣을 때와 보낼 때 두 번 확인, PR은 알림 끄기 먼저.

## 검증

- 단위: `test_alert_sender.py`(즉시 알림 취소·다른 날 휴가는 보냄·종료 요약/미퇴실 공유에서 빼기·모두 휴가면 특이사항 없음/취소), `test_dm_sender.py`(입실 점검·히스토리 DM 취소). 대역 `tests/fakes/attendance.FakeVacationDays`.
- 통합: `test_vacation_alert_suppression.py`(즉시 알림·DM은 승인된 그 날만 빠지고 승인 대기·다른 날은 그대로, 입실 점검 DM, 미퇴실 DM·공유, 모두 휴가면 공유 없음, 휴가 날 조회).
- ruff·mypy·lint-imports·pytest(통합 포함, 2,091 passed) 통과.

## 남은 작업

- VA-3c-2: 실시간 현황·수강생 출결 상세의 휴가 표시(Figma 초안 먼저), 발송 이력 화면의 취소 이유 `vacation_day` 문구.
- 워커 코드가 바뀌어 개발 환경은 `docker compose restart worker scheduler`가 필요하다.

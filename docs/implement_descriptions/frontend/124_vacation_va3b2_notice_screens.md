# 124. 휴가 신청 VA-3b-2 화면: 출결 설정·발송 이력의 휴가 알림

- 상태: 완료
- 관련 PR: #394
- 계획: [휴가 신청 구현계획](../../implement_plans/vacation.md) VA-3b-2
- 결정: decisions V16 (V15 이어서)
- 이전 기록: [123 FA-6 발송 이력](123_attendance_fa6_deliveries.md), 백엔드 [235 VA-3b-2 API](../backend/235_vacation_va3b2_notice_api.md)·[236 내용 칸 수정](../backend/236_delivery_preview_tilde_subtext.md)

## 배경

VA-3b-1로 휴가 알림(Slack 2종·수강생 DM 4종)이 출결 발송 큐로 나가고, VA-3b-2 백엔드(#392)로 미리보기·시험 발송·발송 이력이 휴가 종류를 다룬다. Figma `Admin - 출결` › 'VA-3b-2 휴가 알림 (초안)'(세부 알림 설정 Slack·DM 휴가 묶음, 발송 이력 두 탭)을 사용자가 확정했다(V16 ①).

## 구현 내용

- **출결 설정 › 알림 › 세부 알림 설정** `components/alerts-card.tsx`
  - Slack에 '휴가' 묶음을 넣었다: 휴가 신청(조교 + 매니저 · 수강생이 휴가를 신청할 때 · 처리하면 결과 줄로 고침), 휴가 취소(조교 + 매니저 · 수강생이 휴가를 취소할 때 · HRD-Net 취소 안내).
  - 수강생 DM에 '휴가' 묶음을 넣었다: 휴가 승인 · 휴가 반려 · 운영진 휴가 취소 · 휴가 취소 처리 완료.
  - 다른 종류와 같이 스위치(`slack_alert_kinds_off`·`dm_kinds_off`), 펼치면 서버 미리보기, 시험 발송이 된다. 요약은 Slack 8종·DM 15종 기준이다.
- **발송 이력** `deliveries.ts`·`labels.ts`·`components/delivery-sheet.tsx`
  - 종류 이름: Slack `VACATION_REQUESTED` 휴가 신청·`VACATION_CANCELED` 휴가 취소, DM `VACATION_APPROVED` 휴가 승인·`VACATION_REJECTED` 휴가 반려·`VACATION_STAFF_CANCELED` 운영진 휴가 취소·`VACATION_REFUNDED` 휴가 취소 처리 완료.
  - 배지 색(Figma): 신청·승인은 보라, 취소·반려·운영진 취소는 빨강, 취소 처리 완료는 파랑.
  - 수강생 DM 여부는 발송 종류(`STUDENT_DM`) 대신 **채널(`DISCORD`)**로 가린다(`isDmDelivery`). 그래서 휴가 DM도 종류 이름·'대상'·'수강생 Discord DM'으로 보인다.
  - 해당 인원(신청한 수강생)과 보내지 못한 휴가 알림의 보낼 예정이던 문구는 서버가 채워 준다(V16 ②③). 화면은 그대로 보인다.
- API 응답 형식이 바뀌지 않아 생성 타입은 그대로다.

## 검증

- 단위·컴포넌트 `settings.test.tsx`:
  - 세부 알림 요약 8·15종, DM 휴가 묶음 문구, 휴가 반려를 끄면 요약·저장 값이 바뀐다.
  - 휴가 신청 Slack 미리보기와 시험 발송 요청, 휴가 승인 DM 미리보기.
- 단위·컴포넌트 `deliveries.test.tsx`:
  - 휴가 종류 이름·색.
  - 휴가 DM 행 → 패널에서 '수강생 Discord DM'·'대상'·보낸 문구.
- lint·format:check·typecheck·test(708)·build·e2e(66) 통과, CI 통과.
- 사용자가 화면을 확인하고 병합을 컨펌했다.

## 확인용 목데이터 (개발 DB)

- 헬스케어 7기(`01a1bf6f-…`)에 휴가 신청 4건을 넣었다. 서명 키는 `mock/va3b2.png`이고, 하루 휴가 행은 없다.
- 실제 문구 함수로 만든 휴가 발송 7건을 넣었다(id `mock-va3b2-1`~`7`):
  - Slack 탭:
    - 강선영 휴가 신청: 전송 완료, 승인완료 줄
    - 강재우 휴가 신청: 전송 실패, 보낼 예정이던 문구
    - 구민준 휴가 신청: 반려됨 줄
    - 김도엽 휴가 취소: HRD 안내 포함
  - 수강생 DM 탭:
    - 강선영 휴가 승인
    - 구민준 휴가 반려: 전송 실패, Discord 연결 없음
    - 김도엽 운영진 휴가 취소
- 출결 › 발송 이력(`/admin/attendance/deliveries?cohort=01a1bf6f-940b-7387-9432-68cfa877c724`)에서 확인한다.
- 출결 설정 › 알림 › 세부 알림 설정에서 휴가 묶음 미리보기를 확인한다. 시험 발송은 누르지 않는다.

## 남은 작업

- VA-3c 출결 연결, FV-1·FV-2 화면(휴가 신청 화면이 생기면 [상세 보기] 주소 확정).

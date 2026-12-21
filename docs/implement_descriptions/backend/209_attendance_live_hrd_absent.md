# 209. 실시간 현황의 HRD-Net 미입실·결석

- 상태: PR 진행 중
- 관련 PR: (PR 번호)
- 관련 결정: `docs/decisions.md` **T72** (T69 ⑤ 보완)
- 이전 기록: [206](206_attendance_live_status.md)

## 배경
실시간 현황에서 HRD-Net 입실 QR을 찍지 않은 수강생이 ZEP 입실 기록만으로 '퇴실 전'으로 보였다. 정규 일정 1시간 전 ~ 종료까지 HRD-Net 입실이 없으면 결석이므로, 사용자가 HRD를 먼저 보도록 정했다.

## 구현 내용
- `domain/live_status.py`
  - 상태 `HRD_NOT_ENTERED`(수업 중 ZEP 입실 완료 + HRD 입실 없음)와 `HRD_ABSENT`(종료 뒤 HRD 입실 없음, 시작 시각은 일정 종료)를 더했다.
  - `StudentDay.hrd_known`이 참일 때만 쓴다. 모르면 지금처럼 ZEP 기준.
- `application/live_status.py`: `hrd_known` = 수강생 HRD 훈련생 ID가 있고, 그 기수의 오늘 HRD 조회 시각이 있을 때.
- `presentation/live_router.py`: 상태 설명.
- 화면 최소 반영: `features/admin-attendance/live.ts` 배지 'HRD 미입실'(경고)·'결석'(빨강)과 아래 줄 문구, 생성 타입.

## 주요 결정 (사용자)
- 종료 뒤 결석은 HRD 연결된 수강생만.
- 수업 중에는 'HRD 미입실' 상태로 보여 준다.

## 검증
- 단위:
  - 수업·점심 중 HRD 미입실.
  - HRD 입실이 있으면 ZEP 상태.
  - ZEP 입실 완료 전은 그대로.
  - 종료 뒤 결석(ZEP 기록이 있어도).
  - HRD 입실이 있으면 퇴실 전.
  - HRD를 모르면 ZEP 기준.
- 화면 단위: 아래 줄 문구.
- 전체: ruff·mypy·mypy tests·lint-imports·pytest 2036 통과. 프론트 lint·typecheck·출결 테스트 통과.

## 남은 작업
- 없음.

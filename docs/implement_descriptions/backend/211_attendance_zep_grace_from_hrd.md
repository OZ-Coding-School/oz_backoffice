# 211. ZEP 미입실 유예를 HRD 입실 QR 마감 기준으로

- 상태: 완료
- 관련 PR: (PR 번호)
- 관련 결정: `docs/decisions.md` **T73** (T19·T60 ② 변경)
- 이전 기록: [181](181_attendance_settings_schedule.md)

## 배경
실시간 현황 오늘 일정에 'ZEP 입실 마감 10:10'과 'HRD 지각 10:11'이 따로 붙어 있었다. 사용자가 ZEP 미입실 유예를 HRD 입실 QR 마감 뒤 분으로 바꾸자고 했다. 유예가 0분이면 HRD 입실 마감과 같다.

## 구현 내용
- `domain/enums.py`: `QR_GRACE_MINUTES = 10`(HRD 입실·퇴실 QR 기준)을 두고 `schedule.QR_GRACE`가 쓴다. `DEFAULT_LATE_GRACE_MINUTES`를 0으로 바꿨다.
- `domain/schedule.py`: `zep_grace_deadline = 시작 + 10분 + 유예`. 유예 0분이면 `zep_late_from == late_entry_from`이다.
- `domain/settings.py`: '종료는 HRD 입실 마감 + 유예보다 늦어야'로 검사한다.
- 마이그레이션 71: 기본값을 0으로 바꾸고, 저장된 기수 값을 모두 0으로 바꿨다(내리기는 +10).
- `presentation/settings_router.py`: 유예 설명. DBML 기본값·설명.
- 생성 타입 다시 생성. 표지·설정 도움말 문구는 FA-4(#356)에서 고친다.

## 주요 결정 (사용자)
- 기존 값·기본값 모두 0분(지금 마감 시각 유지).
- 표지는 'HRD 입실 마감 10:10'. ZEP 마감과 같은 시각이면 하나로 합친다.

## 검증
- 단위: 유예 0분이면 ZEP 입실 마감이 HRD 입실 마감과 같고, 5분이면 5분 뒤다. 기본값 0, 설정 검사 경계.
- 마이그레이션 71: 올리기 → `aerich migrate` 변경 없음 → 내리기 → 올리기. 개발 DB 두 기수가 0분이 됐다.
- DB CHECK `check_attendance_class_time`(시작 + 유예 < 종료)는 더 느슨해 그대로 두고, 도메인이 HRD 입실 마감 기준으로 검사한다.
- DBML 파서 통과. 전체 pytest 2037 통과.

## 남은 작업
- 없음.

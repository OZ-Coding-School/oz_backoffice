# 119. 출결 재설계 FR-2a: 실시간 현황 화면

- 상태: 완료
- 관련 PR: #376
- 계획: `docs/implement_plans/attendance_frontend.md` FR-2, [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §6
- 이전 기록: [116 출결 › 실시간 현황 (FA-3)](116_attendance_live.md), [118 FR-1 출결 설정 화면](118_attendance_fr1_settings.md)
- 백엔드: [222 R-5b](../backend/222_attendance_redesign_r5b_live_notes.md), [224 R-5d](../backend/224_attendance_redesign_r5d_live_status.md)

## 배경

출결 재설계(T80~T83)로 실시간 현황에 보여 줄 값이 바뀌었다.

- 휴식은 ZEP 퇴장·카메라 OFF 하나다.
- 1일 휴식 제한을 넘은 휴식이 불참이다.
- 확인 필요는 경고 결정 대기 · 외출/결석 처리 대상 · 전날 미퇴실이다.

FR-2는 화면별 PR 둘로 나눴다(F171). 이 PR이 FR-2a다. Figma 초안을 피드백으로 다듬다가 현재 상태를 HRD-Net 출결 상태와 ZEP 수강 상태로 나누기로 했고(T92), 백엔드 R-5d(#375)를 먼저 병합했다.

## 구현 내용

- `components/today-card.tsx`: 오늘 일정 막대
  - 지금 이후 구간을 흐리게 하지 않는다. 지금 시각은 막대 표지가 가리킨다(피드백).
  - 표지는 정상 입실 마감 · ZEP 점검 · 지금 · 퇴실 시작이다.
- `components/live-page.tsx`
  - 요약 칸
    - 휴식 중: "카메라 OFF n · ZEP 퇴장 n"
    - 미입실: "정상 입실 마감 HH:MM 지남"
    - 확인 필요: `needs_check` 수강생 수(명), 아래 줄은 "경고 n · 외출 n · 결석 n · 미퇴실 n"
  - 수강생 표 칸: 수강생 · **HRD-Net 출결** · **ZEP 수강** · ZEP · 카메라 · HRD-Net 입·퇴실 · ZEP 입실 완료 · **오늘 휴식 · 불참** · 특이사항.
  - 행은 위쪽 맞춤이고, 모든 칸이 같은 두 줄 격자다.
  - 오늘 휴식 · 불참 칸
    - 첫 줄은 "휴식 / 1일 제한분"과 작은 막대다. 제한을 넘으면 막대가 빨강이다.
    - 불참이 있으면 둘째 줄에 "불참 N분".
  - 확인 필요 탭과 건수는 `needs_check` 기준이다.
  - 표 아래 설명 문구를 휴식·불참·확인 필요 정의로 바꿨다.
- `live.ts`
  - `HRD_STATUS`·`hrdDetail`(HRD-Net 출결 배지·아래 줄)
  - `STATUS`·`statusDetail`(ZEP 수강 배지·아래 줄)
  - 특이사항 칩: 휴식 경고 n회 · 경고 결정 대기(보라) · 전날 미퇴실 · 외출 처리 대상 · 결석 처리 대상(빨강) · 연결 확인 칩
  - `filterStudents`는 `needs_check`로 거른다. `zepDeadline` 삭제.

## 주요 결정

- F171: FR-2를 화면별 두 PR로.
- T92: HRD-Net 출결 · ZEP 수강 두 상태, 표 기존 칸 유지.
- Figma 피드백: 일정 막대의 지금 이후 흐림 없앰, 표 텍스트 두 줄 격자 정렬.

## 검증

- `typecheck`·`lint`·`format:check`·`vitest` 전체·`build`·실시간 현황 E2E 통과.
- 개발 서버(로컬 백엔드 연결)에서 1440 라이트·다크 확인.
- 사용자 화면 확인 후 병합 (2026-12-23).

## 확인용 목데이터

개발 DB 헬스케어 7기(오늘 12/23)의 출결 기록을 지우고 새로 넣었다. 출결 › 실시간 현황에서 볼 수 있다.

- 휴식중: 카메라 OFF, ZEP 퇴장, 들어왔지만 카메라를 켜지 않음.
- 이달 경고 1회 + 오늘 경고 결정 대기, 경고 2회 + 외출 처리 대상 + 불참 12분.
- 조퇴 + 결석 처리 대상(불참 236분), 지각(ZEP 미입실), HRD 휴가.
- HRD·ZEP 미입실 + 전날 미퇴실, 일시 감시 제외(병가) 1명, 나머지는 수강중.

## 남은 작업

- FR-2b 수강생 출결 상세 (Figma 초안 → 피드백 → 구현).

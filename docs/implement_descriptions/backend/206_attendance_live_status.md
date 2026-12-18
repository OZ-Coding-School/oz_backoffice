# 206. 출결 실시간 현황 API (AT-14c)

- 상태: 완료
- 관련 PR: #352
- 관련 결정: `docs/decisions.md` **T69**, 화면 F170
- 이전 기록: [203](203_integration_status.md)

## 배경
FA-3 실시간 현황 화면(Figma `실시간 현황 (FA-3 1차 초안)`)이 확정됐다. 화면은 오늘 일정 막대·요약 5칸·수강생 표를 15초마다 다시 그린다. 지금 구간과 수강생 현재 상태를 화면이 판정하지 않도록, 저장된 값만 읽어 한 번에 돌려주는 API를 먼저 만든다(F168 ③, T64).

## 구현 내용
- `domain/live_status.py`
  - `live_phase`: 감시일 아님 · 감시 시작 전 · 수업 전 · 수업 · 점심 · 종료 ~ 퇴실 마감 · 퇴실 마감 뒤.
  - `student_status`: 구간별 현재 상태와 그때부터. 입실 완료는 그날 '수강 준비 완료' 히스토리.
    - 수업 전: 지금 ZEP 접속 + 카메라 ON이면 수강 준비 완료, 아니면 입실 전.
    - 수업 중: 입실 완료 전이면 ZEP 입실 마감부터 미입실. 입실 완료 뒤에는 미접속이거나 ZEP 퇴실 구간이 진행 중이면 ZEP 중도 퇴실, 카메라 OFF면 휴식 중, 아니면 수강 중.
    - 점심: 입실 완료면 점심.
    - HRD 퇴실이 있으면 수업 중(조퇴)이어도 퇴실.
    - 종료 뒤: 입실 완료·HRD 입실이 모두 없으면 종일 미참여, 아니면 퇴실 전.
    - 일시 감시 제외는 구간과 무관하게 제외.
  - `break_minutes`: 카메라 OFF 분 + 휴식으로 본 ZEP 퇴실 분. 진행 중 카메라 OFF는 지금까지(1분 작업이 아직 행을 만들지 않았으면 현재 상태의 카메라 OFF 시각부터).
  - `LiveDayData`: 조회 결과 묶음.
- `infrastructure/live_status.py` `TortoiseLiveStatusStore.day_data`: 기수 하나의 현재 상태·오늘 처음 입실/준비 히스토리·확인 대기(오늘·지난 날)·이달 휴식 구간·오늘 HRD 값을 쿼리 5번으로 읽는다.
  - `repositories.py`에 `presence_of`·`interval_of` 매퍼를 꺼냈다.
- `application/live_status.py` `AttendanceLiveService.live`:
  - 수강 중 수강생만(일시 감시 제외 포함) 이름순으로 돌려준다.
  - 요약을 계산한다.
  - `setup_warnings`는 저장된 값만 본다: Slack 토큰(드라이버 slack), ZEP 로그 채널, Slack 알림을 켰으면 과정 알림 채널·담당 조교·담당 Slack ID, 수강생 DM을 켰으면 기수 디스코드 서버.
- `presentation/live_router.py` `GET /admin/cohorts/{cohort_id}/attendance/live`(`attendance.monitor.read`, 기수 범위). 기준 시각은 "HH:MM", HRD 입실·퇴실도 "HH:MM".
- `openapi.json`·`schema.gen.ts` 갱신.

## 주요 결정 (사용자)
- API 하나로 한 번에 돌려준다.
- 수강 중 수강생만 담는다.
- 연동 경고는 저장된 값만 본다(T69).

## 검증
- 단위: 구간 경계(감시 시작·시작·점심·종료·퇴실 마감), 구간별 현재 상태, 진행 중 휴식 분(올림), 이달 경고(취소 제외), 연동 경고 조건, 감시일이 아닌 까닭.
- API: 응답 전체(일정 시각·경고·요약·수강생 상태·특이사항), 401·다른 기수 403.

## 남은 작업
- FA-3 화면(프론트엔드 PR).

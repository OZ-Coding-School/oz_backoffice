# 207. 수강생 출결 상세 API·히스토리 처리 개편 (AT-14d)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` **T70**
- 이전 기록: [206](206_attendance_live_status.md), [192](192_attendance_history_check.md), [193](193_attendance_correction.md), [195](195_attendance_slack_buttons.md)

## 배경
FA-4 수강생 출결 상세 화면(Figma `FA-4 수강생 출결 상세`)이 확정되면서 처리 흐름도 바뀌었다(T70).
- '출결 정정 요청' 단계를 없애고 조치 없음 · 휴식으로 처리 · 출결 정정 완료 세 가지로 처리한다.
- 확인 필요로 남은 히스토리는 과정 운영매니저가 처리한다.
- Slack 알림에서는 처리하지 않고 화면 링크만 준다.
화면 PR 앞에 필요한 백엔드 변경과 조회 API를 한 PR에 담는다(T64, F168 ③).

## 구현 내용
### 1. Slack 처리 버튼 삭제 (T70 ⑤)
- 삭제: `presentation/slack_interactions_router.py`, `application/slack_interactions.py`, `SlackInteractor`, Slack 클라이언트의 `open_view`·`post_ephemeral`, 조회 `staff_user_by_slack`.
- `domain/alerts.py`:
  - 처리 버튼·사유 창·값 파서를 지웠다.
  - 즉시 알림에는 [상세 보기 ↗] 링크(`history_url`)만 둔다. 주소는 `/admin/attendance/students/{id}?cohort=&date=&history=`.
- 아침 요약: [확인 필요 보기 ↗] `/admin/attendance/corrections?cohort=&tab=pending`.
- `docs/operations/external_setup.md` §9-1: Interactivity가 필요 없다고 고쳤다.

### 2. 히스토리 처리 개편 (T70 ①②③⑥)
- `CheckAction`:
  - `NO_ACTION` 조치 없음.
  - `BREAK` 휴식으로 처리. `warning`을 켜면 경고 1회를 붙인다.
  - `CANCEL_WARNING` 경고 취소. 1회 휴식 초과만.
- `CheckResult`에 `BREAK_TREATED`·`WARNING_CANCELED`를 더했다. `NO_CORRECTION`은 조치 없음, `CORRECTION_REQUESTED`는 출결 정정 완료로 쓴다.
- `domain/history_check.resolve`가 유형별 허용 처리를 검사한다.
  - 경고는 휴식으로 처리할 때만 붙인다(`attendance_warning_not_allowed`).
  - 경고 취소는 1회 휴식 초과만 할 수 있다(`attendance_check_action_not_allowed`).
  - 1회 휴식 초과를 조치 없음으로 처리하면 경고를 유지한다. 앞서 취소했으면 되살린다.
- 처리 요청 형식: `{action, warning, memo}`. 단건 조회와 처리 응답에 `process`(감사 로그의 히스토리 처리·출결 정정 만들기·고치기)를 더했다.
- Slack 처리 줄과 A-5 DM 문구를 새 이름으로 바꿨다. A-5는 확인 대기에서 조치 없음으로 처리했을 때만 보낸다.
- 마이그레이션 69: 히스토리 CHECK에 새 결과를 더했다. 되돌리면 새 결과는 `NO_CORRECTION`으로 바뀐다.

### 3. 출결 정정 (T70 ③④)
- 취소 API(`POST …/corrections/{id}/cancel`)와 A-16 취소 DM을 지웠다. 예전 취소 행(`CANCELED`)은 그대로 읽는다.
- 정정 만들기·고치기는 과정 담당자 중 직위 '운영 매니저'와 최고 관리자만 한다.
  - 판정은 `CorrectionService.can_correct`가 하고, 담당 배정으로 정한다.
  - 그 밖의 사용자는 403 `attendance_correction_manager_only`.
- `docs/attendance_student_dm_templates.md` A-16을 '없앰'으로 표시했다.

### 4. 수강생 출결 상세 조회 (AT-14d)
- `GET /admin/cohorts/{cohort_id}/attendance/students/{student_id}?month=YYYY-MM` (`attendance.monitor.read`)
  - 연결 정보와 이번 달 휴식 경고.
  - 그달 날마다 감시일 여부·사유, 공휴일 이름, HRD 출결, 확인 필요 수, 정정 표시(반영 대기 > 반영됨 > 미반영).
  - 오늘까지 요약: 수업일, HRD 출결 이름별 일수, 확인 필요(날짜 무관·오늘), 그달 휴식 경고, 입실 완료한 수업일의 하루 휴식 평균(반올림)·최대·제한, 정정 반영 대기·반영됨.
  - `viewer`: `can_check`(그 기수 `attendance.monitor.manage`)·`can_correct`(과정 운영매니저).
- `GET …/students/{student_id}/days/{date}`
  - 기준 시각, HRD 입실·퇴실·코드, ZEP 최초 입실·수강 준비 완료.
  - 하루 휴식 분·제한·횟수.
  - 하루 흐름 구간:
    - ZEP 접속: 입장 → 퇴장 히스토리.
    - 카메라 ON: 수강 준비 완료부터 휴식·ZEP 퇴실 구간을 뺀 나머지.
    - 휴식·ZEP 퇴실 구간.
  - 휴식 기록: 1회 제한 초과 분, 경고 순번·취소, 근거 히스토리.
- 히스토리·출결 정정 목록은 기존 목록 API에 `student_id`·`from`·`to`를 넘겨 쓴다.
- 주요 파일:
  - `domain/student_detail.py`: 계산.
  - `infrastructure/student_detail.py`: 쿼리 수 고정 조회.
  - `application/student_detail.py`
  - `presentation/student_detail_router.py`
  - 조회 `public_holiday_names`.

## 주요 결정 (사용자)
- 처리 선택지는 조치 없음 · 휴식으로 처리 · 출결 정정 완료 세 가지다. 휴식 처리에는 '경고 1회' 스위치를 둔다. 1회 휴식 초과에는 경고 취소를 따로 둔다.
- 조치 없음·휴식으로 처리·경고 취소는 조교 + 운영매니저가 한다. 출결 정정은 과정 운영매니저만 한다.
- Slack에는 상세 보기 링크만 둔다. 수신 API는 같은 PR에서 지운다.
- 미확인 항목은 FA-5 '확인 필요' 탭에서 모아 본다.
- 출결 정정은 취소하지 않는다.
- PR은 백엔드·화면 두 개로 나눈다.

## 검증
- 전체 백엔드 테스트 2027개 통과, ruff·mypy(src·tests)·lint-imports 통과.
- 단위 테스트:
  - 처리 선택지 허용·거부, 경고 유지·되살림·취소.
  - 휴식 합계·횟수, 경고 수, ZEP 접속·카메라 구간, 정정 표시 우선순위, HRD 이름별 일수, 평균 반올림.
- API 테스트:
  - 처리 이력, 정정 권한(관리 권한만 있으면 403·과정 운영매니저 201), 정정 DM.
  - 월 응답 전체(달력·요약·viewer), 다른 달, 잘못된 월, 하루 응답(구간·휴식 기록·공휴일), 401·403·404.
- 마이그레이션 69: 개발 DB에서 upgrade → migrate("No changes detected") → downgrade → upgrade를 확인했다.

## 남은 작업
- FA-4 화면(프론트엔드 PR).
- FA-5 출결 정정 화면의 '확인 필요' 탭.

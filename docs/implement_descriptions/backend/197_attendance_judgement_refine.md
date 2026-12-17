# 197. 출결 판정 보완 (AT-13c-1)

- 상태: PR 진행 중
- 관련 PR: #339
- 관련 결정: `docs/decisions.md` **T60** ①②④~⑦⑬, **T61** ①~⑨
- 계획: `docs/implement_plans/attendance_backend.md` AT-13c-1
- 이전 기록: [196](196_attendance_morning_summary.md)

## 배경
사용자가 수강생 DM 문구(`docs/attendance_student_dm_templates.md`)를 정리하면서 판정 규칙과 맞지 않는 곳이 드러났다. 지각 경계가 HRD와 다르고(초 단위), 수업 중 ZEP 퇴실·재입실이 늘 확인 필요였고, 카메라만 끈 채 끝나도 조기 퇴실이 되고, 결석 판단 근거(훈련 참여 시간)가 없었다. T60·T61로 판정을 먼저 고치고, DM은 다음 PR(AT-13c-2)에서 보낸다.

## 구현 내용
- **유형·결과** `domain/enums.py`
  - 히스토리 유형 셋을 더했다.
    - '중도 퇴실'(`MID_EXIT`): 수업 시간(점심 제외)의 ZEP 퇴장. 참고. 수업 시간 밖 퇴장은 지금처럼 '퇴실'이다.
    - 'ZEP 퇴실 제한 초과'(`EXIT_OVER_LIMIT`): 퇴실 구간이 1회 휴식 제한을 넘는 순간. 확인 필요, 구간마다 하나.
    - '훈련 참여 시간 절반 미만'(`LOW_PARTICIPATION`): 확인 필요, 하루 한 번.
  - 확인 결과 '조기 퇴실로 이어짐'(`EARLY_EXIT_FOLLOWED`)을 더했다.
  - 처리 선택 `BreakTreatment`(BREAK · BREAK_WITH_WARNING · NOT_BREAK)와 `WarningDecision`(KEEP · CANCEL)을 만들었다.
- **판정** `domain/state.py`, `domain/schedule.py`
  - 지각 경계는 분 단위다(`zep_late_from` = 유예 마감 + 1분). 10:10:59 준비는 정상이고 10:11:00부터 'ZEP 입실 지연'이다(T60 ②).
  - '1회 휴식 초과'는 그달 첫 번째도 확인 필요다(T61 ①). 경고 취소한 구간(`warning_canceled`)은 다시 경고하지 않는다.
  - ZEP 퇴실 구간이 제한을 넘으면 'ZEP 퇴실 제한 초과'를 만든다. 이미 있는 구간은 다시 만들지 않는다(`DayRecord.flagged_exits`). `due`에 넘는 시각을 넣었다.
  - 제한 안에 다시 들어오면 그 구간을 자동으로 휴식 처리하고 하루 총량을 다시 본다(T61 ③). 수업 종료·감시 제외로 닫힌 구간은 자동 휴식이 아니다.
  - '재입실'은 항상 참고다. 수업 시간의 퇴장은 '중도 퇴실'이다.
  - 조기 퇴실은 수업이 끝날 때 ZEP에서 나가 있고 수업 중 퇴실 구간이 있을 때만이다. 카메라만 끈 채 끝나면 휴식일 뿐이다(T60 ⑥). 이때 `Outcome.followed_exit`로 (구간, 종료 시각)을 넘긴다.
  - 미참여 시간 = 시작 ~ 준비 전(수업 시간 안) + 모든 휴식·퇴실 구간의 분(`DayRecord.closed_absent_minutes` + 진행 중 구간). 소정훈련시간의 절반보다 커지는 순간 '훈련 참여 시간 절반 미만'이다. 늦게 준비하는 순간에도 본다. 그날 준비되지 않은 수강생은 보지 않는다(T61 ⑦).
- **확인 규칙** `domain/history_check.py`
  - `check(..., treatment, warning)` → `CheckPlan(record, counted_as_break, warn)`.
  - 'ZEP 퇴실 제한 초과'는 돌아온 뒤 처리를 꼭 고른다(`attendance_break_treatment_required`, 돌아오기 전이면 `attendance_break_treatment_open`). 예전 확인 필요 '재입실'도 같은 선택을 쓴다.
  - '1회 휴식 초과'는 경고 유지·취소를 꼭 고른다(`attendance_warning_required`). 휴식에 넣지 않은 ZEP 퇴실 구간에는 경고를 둘 수 없다(`attendance_warning_exit_not_break`).
  - '조기 퇴실로 이어짐'은 다시 고를 수 없다(`attendance_history_followed`, 409).
  - `renumber`: 그달 경고가 남은 구간을 시작 시각 순으로 1부터 다시 매긴다(T61 ⑤).
- **저장소** `infrastructure/repositories.py`
  - 구간 upsert: 경고 취소한 구간은 순번을 비워 두고, 휴식 처리는 한 번 켜지면 ZEP 저장이 끄지 않는다.
  - 그날 기록에 미참여 분·제한 초과 구간을 읽는다.
  - `save_zep(..., followed_exit)`: 같은 구간의 확인 대기 'ZEP 퇴실 제한 초과'를 '조기 퇴실로 이어짐'으로 끝내고(확인한 사람 없음) 보낸 알림 고치기를 예약한다(T61 ⑥).
  - 히스토리 저장소: `set_warning`·`month_warnings`·`set_seqs`·`history_by_break`·`break_over_history_ids`.
- **확인 서비스** `application/history_check.py`
  - 경고 취소 → 휴식 처리 바꾸기 → 경고 매기기 순서로 저장한다(ZEP 퇴실 구간은 휴식일 때만 순번을 둘 수 있어서).
  - 경고가 바뀌면 그달 순번을 다시 매기고, 순번이 바뀐 '1회 휴식 초과' 알림을 고친다.
  - '휴식 + 경고'를 고르면 그 구간의 '1회 휴식 초과'를 만든다(제한에 닿은 시각). 그달 첫 번째면 같은 사람·사유로 확인 완료, 두 번째부터 확인 대기다(T61 ④).
  - 경고를 빼면 그 구간의 확인 대기 '1회 휴식 초과'를 같은 사람·사유로 끝낸다(T61 ⑨).
- **API** `presentation/history_router.py`: 확인 요청 `break_treatment`·`warning`(`counted_as_break` 대신), 구간 응답 `warning_canceled`. 프론트 `openapi.json`·`schema.gen.ts`를 다시 만들었다(화면은 아직 이 칸을 쓰지 않는다).
- **Slack** `domain/alerts.py`, `application/slack_interactions.py`
  - 즉시 알림 대상: ZEP 입실 지연 · 1회 휴식 초과 · 하루 휴식 초과 · ZEP 퇴실 제한 초과 · 훈련 참여 시간 절반 미만 · 조기 퇴실. 재입실은 뺐다.
  - 버튼은 유형별이다(T61 ⑧). 1회 휴식 초과 [경고 유지]·[경고 취소](휴식에 넣지 않은 ZEP 퇴실이면 [경고 취소]만), ZEP 퇴실 제한 초과 [휴식 처리]·[휴식 + 경고]·[휴식 아님], 그 밖 [정정 불필요]. 모두 [정정 처리 ↗]와 함께다. 그 유형에 없는 버튼 값은 본인에게만 안내한다.
  - 제목에 '(이번 달 N번째)'·'(경고 취소)'를, 처리 줄에 고른 처리와 '조기 퇴실로 이어짐'을 보인다.
- **마이그레이션 65** `attendance_judgement_refine`
  - `attendance_breaks.warning_canceled`(기본 false). CHECK: 순번은 1 이상, 카메라 OFF 또는 휴식으로 본 ZEP 퇴실만, 경고 취소면 순번 없음.
  - 히스토리 유형·확인 결과 CHECK에 새 값. 하루 한 번 유일에 '훈련 참여 시간 절반 미만', 구간 유일을 (구간, 유형)으로 1회 휴식 초과·ZEP 퇴실 제한 초과, 메시지 유일에 '중도 퇴실'.
  - downgrade는 새 유형 히스토리를 지우고 ZEP 퇴실 구간의 순번을 비운 뒤 예전 제약을 되살린다.
  - DBML도 같게 고쳤다.

## 주요 결정 (사용자 결정, T60·T61)
- 지각 경계는 HRD처럼 분 단위로 맞춘다.
- 결석 판단은 훈련 참여 시간 절반 미만으로 한다. 미참여 = 지각 + 카메라 OFF + ZEP 퇴실.
- 중도 퇴실과 조기 퇴실을 나눈다. 조기 퇴실은 중도 퇴실 뒤 돌아오지 않았을 때다.
- 재입실 기준은 1회 휴식 제한. 안이면 자동 휴식, 넘으면 확인 필요 + Slack, 처리는 휴식 처리 · 휴식 + 경고 1회 · 휴식에 넣지 않음(사유 필수).
- 1회 휴식 초과는 첫 번째도 확인 필요로 하고 경고 유지·취소를 고른다.
- 조기 퇴실이 생기면 같은 구간의 제한 초과는 자동 확인한다.
- 구현 세부(T61 ⑨로 기록): 휴식에 넣지 않은 ZEP 퇴실에는 경고 유지를 막고, 경고를 빼면 대기 중인 '1회 휴식 초과'를 함께 끝낸다.

## 발견한 문제와 해결
- 경고를 붙인 ZEP 퇴실 구간을 나중에 '휴식에 넣지 않음'으로 바꾼 뒤 그 구간의 '1회 휴식 초과'에서 경고 유지를 고르면 DB CHECK(순번은 휴식으로 본 ZEP 퇴실만) 위반으로 500이 날 수 있었다. 도메인이 먼저 막고(T61 ⑨), Slack도 [경고 취소]만 보인다.
- `aerich downgrade`는 y/N을 묻느라 멈춘다. 검증 때 `echo y |`로 넘겼다.

## 검증
- 전체 검사:
  - `ruff check`·`ruff format --check`
  - `mypy`·`mypy tests`
  - `lint-imports`(12 계약)
  - `pytest` 1,833개 통과(통합 포함)
- 프론트: `api:schema`·`api:gen`·`typecheck`·`format:check` 통과.
- 마이그레이션: 개발 DB `aerich upgrade` → `aerich migrate`("No changes detected") → `aerich downgrade -v 65` → `aerich upgrade`.
- DBML: `@dbml/core` `dbmlv2` 파서로 확인.
- 새·바꾼 테스트:
  - 상태 전이: 분 단위 지각, 첫 번째 1회 초과 확인 필요, 경고 취소 구간 재경고 없음, ZEP 퇴실 제한 초과(같으면 아님·한 번), 제한 안 재입실 자동 휴식·하루 총량 반영, 감시 제외로 닫힌 구간은 휴식 아님, 중도 퇴실·수업 밖 퇴실, 카메라 OFF 종료는 휴식만, 조기 퇴실 `followed_exit`, 훈련 참여 시간 절반 미만(같으면 아님·늦은 준비·휴식 합산).
  - 확인 규칙: 처리 선택·다시 고르기·필수·돌아오기 전·경고 유지/취소·휴식 아닌 ZEP 퇴실 경고 금지·순번 다시 매기기·조기 퇴실로 이어짐.
  - API: 휴식 처리 → 휴식 아님 → 휴식 + 경고(첫 번째 자동 완료), 두 번째 경고 대기·다른 구간 경고 취소로 순번 1·경고 빼면 대기 항목 완료·경고 유지 금지, 오류 코드.
  - Slack: 유형별 버튼·처리 줄·제목, [휴식 처리] 버튼 → 사유 창 → 휴식 처리, 유형에 없는 버튼 안내.
  - 통합: 경고 취소·휴식 처리 upsert 보존, 미참여 분·제한 초과 구간 읽기, 조기 퇴실 자동 확인 + 알림 고치기 예약, 경고 저장소 메서드, CHECK(경고 취소 + 순번, 휴식 아닌 ZEP 퇴실 순번)·유일 제약(새 유형).

## 남은 작업
- AT-13c-2 수강생 DM: 문구 확정(사용자 초안 A-1~A-16 확인), 미입실·복귀·경고 변경·정정 DM, `student_dm_enabled`, `external_setup.md` §9 정리.
- 화면(FA): 확인 창에 처리 선택·경고 유지/취소, 새 유형 이름.

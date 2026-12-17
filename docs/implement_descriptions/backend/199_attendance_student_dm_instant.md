# 199. 출결 수강생 즉시 DM (AT-13c-2a)

- 상태: PR 진행 중
- 관련 PR: #341
- 관련 결정: `docs/decisions.md` **T58** ⑦⑧⑩, **T60**, **T62** ③~⑦
- 계획: `docs/implement_plans/attendance_backend.md` AT-13c-2a
- 문구: `docs/attendance_student_dm_templates.md` (사용자가 확정한 DM 양식과 결정 정리)
- 이전 기록: [198](198_attendance_reentry_camera.md)

## 배경
출결 확인이 필요한 일이 생기면 운영진 Slack 알림(AT-13a·b)과 함께 수강생에게도 Discord DM으로 바로 알린다(T58 ⑦⑧). 문구는 사용자가 `docs/attendance_student_dm_templates.md`에 확정한 고정 문구를 쓰고, 기수 설정에서 문구를 고치던 예전 `dm_messages`는 없앤다(T62 ⑥). 처리 결과·정정 DM은 AT-13c-2b에서 한다.

## 구현 내용
- **설정** `attendance_settings.notify_discord` → `student_dm_enabled`(기본 꺼짐), `dm_messages`와 그 검사 삭제. 변경 이력 라벨 '수강생 DM'. 설정 점검·API·응답 칸 이름도 바꿨다.
- **고정 문구·값** `domain/student_dm.py`
  - 문구 10종(`DmTemplate`): 미입실·지각 입실·휴식 복귀·1회 휴식 초과 첫 번째/두 번째부터·하루 휴식 초과·참여 시간 절반 미만·조퇴 예정·결석 예정·중도 퇴실.
  - 판정 히스토리 → DM 종류(`DmKind`): ZEP 입실 지연·1회 휴식 초과·하루 휴식 초과·훈련 참여 시간 절반 미만·조기 퇴실·중도 퇴실. 휴식 복귀는 히스토리 없이 닫힌 구간으로, 미입실은 수강생 × 날짜로 만든다.
  - 값은 일이 생긴 시각 기준으로 보낼 때 그날 기록에서 채운다(남은 휴식·경과 시간·그달 경고 순번·휴식 합계·미참여/참여/소정 훈련 시간·퇴실 시각).
  - 1회 휴식 초과는 그달 경고 순번으로 첫 번째·두 번째부터 문구를 고르고, 경고가 취소됐으면 보내지 않는다. 조기 퇴실은 종료 시각의 참여 시간으로 조퇴·결석 예정을 고르고, 결석 예정인데 그날 '참여 시간 절반 미만' DM을 이미 만들었으면 보내지 않는다(T60 ⑤).
  - 참여 시간 절반 미만의 근거 목록은 묶음별(지각 입실·휴식·ZEP 중도 퇴실 후 재입실(처리 결과: 확인 대기·휴식 처리·휴식 처리 + 경고·휴식에 넣지 않음·정정 요청함)·ZEP 중도 퇴실 후 미입실), 빈 묶음은 뺀다(T62 ⑦).
- **휴식 복귀** `domain/state.py`: 카메라 ON으로 닫힌 카메라 OFF 휴식과, 제한 안에 돌아와 자동 휴식이 된 ZEP 퇴실 구간을 `Outcome.returned`로 돌려준다(T62 ③). 수업 시간이 지난 뒤 켠 카메라는 넣지 않는다.
- **히스토리 id**: 판정 초안(`HistoryDraft`)이 저장할 id를 갖고, `save_zep`이 유일 제약을 통과해 새로 만든 히스토리 id를 돌려준다. 새로 만든 히스토리만 DM을 만든다(하루 마감 히스토리는 저장할 때 id를 새로 만든다).
- **발송 큐** `attendance_deliveries`
  - 종류 `STUDENT_DM`(채널 DISCORD), `student_id` 칸(FK·`(student_id, created_at)` 인덱스). id는 `sha256(STUDENT_DM:{근거}:DISCORD)`라 같은 근거는 한 번만 들어간다. 근거·시각·만료는 `message` JSON.
  - CHECK: `STUDENT_DM`이면 수강생이 있고 DISCORD, 다른 종류는 수강생이 없다.
  - ZEP 수신·1분 작업이 수강생 DM을 켠 기수면 같은 트랜잭션에서 큐에 넣고, 발송 작업을 깨운다.
- **미입실 DM** `NoEntryPlanner`: 1분 작업 뒤, 수강생 DM을 켠 진행 중 기수의 감시일에 ZEP 지연 경계 분부터 5분 안이면 그날 '수강 준비 완료'가 없는 감시 대상 수강생을 큐에 넣는다. `{시각}`은 시작 + 유예, 5분 넘게 늦으면 보내지 않는다(T62 ④).
- **발송** `application/student_dm_sender.py` `StudentDmSender`(매분 발송 작업에서 Slack보다 먼저)
  - 그날 안이면 늦어도 보낸다. 날이 지났거나·DM을 껐거나·근거 히스토리를 운영진이 이미 처리했거나·미입실인데 그사이 준비했으면 취소(T62 ⑤).
  - 수강생 Discord ID가 없으면 실패로 기록만 한다(T58 ⑩). Discord 오류는 즉시 알림과 같은 규칙(429 다시·5xx 모름·그 밖 실패).
  - `DISCORD_DRIVER=console`이면 보내지 않고 로그만 남기고 보낸 것으로 기록한다.
- **시험 DM** `POST …/attendance/discord/test` 요청 `category` → `template`(10종). 그 기수 설정 기준 예시 값으로 채워 운영진 본인에게 `[시험]`을 붙여 보낸다(T62 ⑥).
- **마이그레이션 67**: 설정 칸 이름 바꾸기·`dm_messages` 삭제, 발송 큐 `student_id`·종류·CHECK. 되돌리면 `STUDENT_DM` 행을 지우고 `dm_messages`를 '-' 기본값으로 되살린다. DBML 반영.
- 문서: `docs/attendance_student_dm_templates.md`(사용자 작성 DM 양식) 함께 커밋, `docs/operations/external_setup.md` §9 정리(이벤트·버튼 주소 나눔, 직원 Slack 멤버 ID, 기수별 알림 스위치, 버튼·아침 요약·시험 DM 확인 방법, `attendance_days`는 HRD 값만).
- 프론트엔드 `openapi.json`·`schema.gen.ts` 다시 생성(화면은 FA에서).

## 주요 결정 (사용자)
- 휴식 복귀 DM은 카메라를 다시 켤 때와 제한 안 자동 휴식 재입실 때(T62 ③).
- 미입실 DM은 경계 분에 보내고 5분 넘게 늦으면 보내지 않음(T62 ④).
- 그 밖의 즉시 DM은 그날 안이면 늦어도 보내되 운영진이 이미 처리한 건은 빼고, 날이 지나면 취소(T62 ⑤).
- 설정은 `student_dm_enabled` 하나, 문구는 고정, 시험 DM은 10종(T62 ⑥).
- 참여 시간 절반 미만 근거 목록은 묶음별로 자세히, 재입실에는 처리 결과를 붙임(T62 ⑦).

## 발견한 문제와 해결
- 같은 하루 마감 초안을 여러 수강생에게 함께 쓰면 초안 id가 겹쳐 두 번째 수강생 히스토리가 빠졌다 → 하루 마감 저장은 id를 새로 만든다.
- 처음 CHECK는 다른 종류의 행에 수강생이 있어도 통과했다 → 통합 테스트로 찾아 '수강생이 있으면 `STUDENT_DM`'과 'DM은 DISCORD'로 나눴다.

## 검증
- 단위: 문구 10종이 예시 값으로 모두 채워짐, 트리거 키·발송 id, 새로 만든 히스토리만·복귀 구간, 미입실 5분 창, 종류별 값(지각 뒤 남은 휴식·1회 초과 순번·경고 취소·하루 합계·근거 묶음·처리 결과·조퇴/결석·이미 보낸 절반 미만), 휴식 복귀(`returned`), 발송(보냄·console·취소 사유별·그날 안 늦게·Discord ID 없음·Discord 오류), 미입실 넣기(감시 대상·준비함·창 밖·DM 꺼짐·공휴일·주말), ZEP 수신·1분 작업이 켠 기수만 넣음, 시험 DM.
- 통합: DM 큐 넣기·중복·잡기·끝내기, 즉시 알림과 섞이지 않음, CHECK가 실제로 막음, `save_zep`이 새로 만든 히스토리 id를 돌려줌.
- 마이그레이션 67 upgrade → migrate(No changes) → downgrade -v 67 → upgrade, DBML 파서 통과.
- `ruff check`·`ruff format --check`·`mypy`(416)·`mypy tests`(235)·`lint-imports`(12 kept)·`pytest` 1900 passed. 프론트 `typecheck`·`format:check` 통과.
- 실제 Discord DM 발송은 하지 않았다(로컬 `DISCORD_DRIVER=console`).

## 남은 작업
- AT-13c-2b 처리 결과·정정 DM, AT-14 조회·운영 경고.
- 실제 Discord DM 확인은 운영 봇·서버 준비 뒤.

# 189. 출결 감시 켜기 삭제·수신 때 감시 조건 확인 (AT-10b)

- 상태: 완료
- 관련 PR: #331
- 관련 결정: `docs/decisions.md` **T53** (T15·T19·T52 ②③ 변경)
- 계획: `docs/implement_plans/attendance_backend.md` AT-10b
- 이전 기록: [188](188_attendance_zep_receive.md)

## 배경
AT-11(1분 작업)을 시작하며 출결 설계를 다시 정했다(T53). 출결은 HRD-Net 값이 기준이고 ZEP 이벤트는 참고 히스토리로 남긴다. 기수마다 운영진이 감시를 켜고 끄던 방식(AT-3a)은 없애고, 학사 기수 상태로 감시 여부를 정한다. 이 PR은 그중 **감시 켜기 삭제와 수신 조건**만 한다. 기록 테이블 재구성과 수강생 현재 상태 테이블은 AT-10c에서 한다.

처음에는 매일 00:10 작업이 기수·수강생의 감시 대상 날짜 칸을 정하는 방식으로 만들었다. 병합 전에 다시 논의해, 수강생 현재 상태를 DB에 두기로 하면서(T53 ⑥) 감시 대상을 미리 정할 필요가 없어져 그 부분을 걷어냈다(T53 ②).

## 구현 내용
- **마이그레이션 60** (`60_…_attendance_monitor_switch.py`)
  - `attendance_settings`에서 `status`(+ `check_attendance_status`)·`monitoring_enabled`·`activated_at`를 지운다.
  - 내리면 지운 칸을 기본값과 CHECK로 되살린다.
- **설정** `domain/settings.py`·`application/settings_service.py`·`presentation/settings_router.py`
  - 운영 상태·`started`·`stopped`·`with_status`·`AttendanceStatus`를 지웠다.
  - 시작·중지·상태 변경 API(`POST …/attendance/start|stop|status`)를 지웠다.
  - 발송을 켜는 데 감시 중일 필요가 없어졌다(`attendance_not_monitoring` 삭제). 발송과 감시의 관계는 AT-13에서 정한다.
  - 변경 이력은 예전 `start`·`stop`·`status` 기록도 그대로 보여 준다.
  - 쓰는 곳이 없어진 `AttendanceConnectionService.slack_ready`를 지웠다.
- **ZEP 수신** `application/zep_ingest.py`·`domain/zep_ingest.py`·`infrastructure/zep_state.py`
  - 이벤트를 받을 때마다 감시 조건을 본다. 기수는 그 채널을 ZEP 로그 채널로 쓰고(`list_by_channel`), 학사 기수 상태가 진행 중이며(`ongoing_cohort_ids`), 그날이 감시일이어야 한다. 수강생은 수강 중·일시 감시 제외 기간 아님·ZEP 닉네임이 맞아야 한다.
  - 조건을 채우지 않으면 버린다(`not_watched`·`unknown_nickname`).
  - Redis 상태에서 `activated_at`을 뺐다(`StoredState` 삭제). Redis 상태가 없을 때는 그날 ZEP 값이 없으면 처음부터 지켜본 상태로, 있으면 상태를 모름으로 시작한다. 이 규칙은 AT-10c에서 현재 상태 테이블로 바뀐다.
- 문서: DBML(`AttendanceStatus` enum과 세 칸 삭제), decisions T53, 계획(AT-10b·AT-10c·AT-11, 표·Redis·작업), 운영 문서.

## 주요 결정 (사용자 결정, T53)
1. 감시 켜기·끄기를 없앤다. 알림 스위치는 AT-13에서 정한다.
2. 감시 대상을 미리 정하지 않는다. ZEP 이벤트를 받을 때마다 기수(진행 중·ZEP 로그 채널·감시일)와 수강생(수강 중·일시 제외 아님) 조건을 확인한다. 날짜가 넘어가면 조건을 채운 기수는 자연히 대상이 된다.
3. 수강생 현재 상태(ZEP 접속·카메라·바뀐 시각·마지막 이벤트 `ts`)는 새 테이블 `attendance_presences`에 두고, 2의 조건을 채울 때만 기록한다(AT-10c). Redis 상태 복원과 '상태 모름' 판단이 필요 없어진다.
4. 수업 중에 하차·일시 제외된 수강생은 1분 작업이 발견한 시각에 진행 중 구간을 닫고 현재 상태 행을 지운다(AT-11).
5. 상태를 모르는 수강생에게는 ZEP 새로고침 안내를 보낸다(세부는 AT-13).
6. 마이그레이션 60은 develop에 병합되기 전이라 새 마이그레이션을 만들지 않고 60을 직접 고쳤다.
7. HRD 조회는 ZEP 감시와 상관없이 진행 중 기수의 수업일마다 한다. AT-8b 그대로다.

## 구현하며 정한 세부 (결정 범위 안)
- 기수가 진행 중인지는 이벤트마다 학사의 진행 중 기수 목록으로 본다. 채널을 쓰는 기수가 없으면 조회하지 않는다.
- 수강생 조건은 AT-10 이전과 같은 연결 목록 기준(`monitored`)을 쓴다.

## 검증
- `ruff check .`·`ruff format --check .`·`mypy`·`mypy tests`·`lint-imports`·`pytest`(통합 포함 1,680개)를 통과했다.
- 마이그레이션 60은 개발 DB에서 downgrade(고치기 전) → 파일 수정 → upgrade → migrate("No changes detected") → downgrade → upgrade로 확인했다. DBML은 `@dbml/core` 11로 검증했다.
- 단위 테스트 `test_zep_ingest.py`: 진행 중이 아닌 기수·휴일·휴강일 무시, 하차·일시 제외·닉네임 없는 수강생 무시, ZEP 값 유무로 시작 상태, Redis를 잃었을 때 다시 만들기. `test_settings_domain.py`: 발송과 감시 무관.
- 통합 테스트: 채널로 기수 설정 찾기.
- API 테스트: 시작·중지·상태 변경 404, 발송 켜기 저장, ZEP 수신 전체 흐름(진행 중 기수).
- OpenAPI 스키마·프론트 타입을 다시 만들었다(프론트 타입 검사 통과).

## 남은 작업
- AT-10c: `attendance_days`를 HRD 칸만 남기고, `attendance_histories`·`attendance_presences`를 만들고, 수신의 Redis 상태 저장·복원·'상태 모름' 처리와 최종 출결 계산을 지운다.
- AT-11: 1분 작업이 하차·일시 제외된 수강생의 진행 중 구간을 닫고 현재 상태 행을 지운다.
- AT-13: 상태를 모르는 수강생에게 ZEP 새로고침 안내.

# 226. 출결 재설계 R-6a: 입실 점검·외출 처리 예정 DM을 히스토리 없이

- 상태: 완료
- 관련 PR: #379
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §7 R-6
- 이전 기록: [225 출결 재설계 R-5e: 휴식 기록의 불참 시작·경고 순번·DM 보낸 시각](225_attendance_redesign_r5e_break_details.md)

## 배경

히스토리 유형과 저장 흐름을 시각화해 본 뒤 사용자가 히스토리를 10가지로 다시 정리하자고 했다(T94).

- 입실 점검(QR 미스캔·ZEP 미입실·카메라 OFF)은 히스토리에서 빼고, DM만 보내 발송 이력에서 본다.
- 외출 처리 대상은 따로 두지 않고, 1회 휴식 제한 초과 항목의 조치(그달 2번째 경고부터)에 합친다.

R-6은 PR 셋(R-6a → R-6b → FR-3)이다. 이 PR은 두 DM의 근거를 히스토리 밖으로 옮기고, 네 유형을 없앤다.

## 구현 내용

### 도메인

- `enums.py`: `HistoryType`에서 `QR_MISSING`·`ZEP_ABSENT`·`CAMERA_OFF`·`OUTING_TARGET`을 없앴다. 하루 한 번 유형은 수강 준비 완료·1일 휴식 제한 초과·결석 처리 대상·미퇴실. 묶음(`HistoryGroup`)은 R-6b에서 없앤다.
- `notices.py`
  - `ENTRY_CHECK_DMS`(입실 점검 DM 3종)와 `WARNING_DMS`(경고 부여 확정·외출 처리 예정)를 둔다.
  - `day_values()`는 히스토리 없이 그날 일정·시각만으로 문구 값을 만든다. `notice_values()`는 이것을 바탕으로 한다.
- `delivery.py`: `DmJob.history_id`는 없을 수 있고 `day`·`at`을 받는다. `entry_dm_id(kind, student_id, day)`는 `STUDENT_DM:ENTRY:{종류}:{수강생}:{날짜}:DISCORD`의 sha256.

### 발송 큐 (`infrastructure/deliveries.py`)

- `enqueue_entry_dms(cohort_id, day, found, at, now)`: 입실 점검에서 찾은 수강생·종류를 한 번에 넣는다. DM 스위치·종류 스위치를 따르고, 같은 수강생·날짜·종류는 한 번만. `history_id`는 비우고 `message`에 `notice`·`day`·`at`을 둔다.
- `entry_dm_students(cohort_id, day, kind)`: 그날 그 종류 DM을 받은 수강생. ZEP 점검이 QR 미스캔 DM을 받은 수강생을 알 때 쓴다(예전에는 QR 미스캔 히스토리).
- 외출 처리 예정 DM은 1회 휴식 제한 초과 히스토리에 붙인다. 그날 경고 처리로 그달 2번째 이상 경고가 된 휴식 중 그날 처음 것 하나(수강생·날짜마다 한 번). 발송 id는 히스토리 DM id + `:OUTING_TARGET`.
- `claim_dm`은 `message`의 `day`·`at`도 읽는다.

### 외출 처리 대상 계산 (`infrastructure/outing.py`)

- `outing_breaks_sql(day)`: 그달 1일 ~ 그날의 경고 처리 휴식에 수강생별 순번(`decided_at`, `id` 순)을 붙인다. 순번 2 이상이 외출 처리 대상.
- 종료 요약(`repositories.py`의 외출 처리 대상 행)·실시간 현황(`live_status.py`)·외출 DM이 모두 이것을 쓴다. 경고 결정 서비스는 더 이상 외출 히스토리를 만들지 않는다(`WarningStore.add_outing_target` 삭제).

### 서비스

- `entry_check.py`: 히스토리 저장소 대신 `EntryDmQueue`를 받아 찾은 수강생을 DM으로만 넣는다. 결과 `created`는 새 DM 수.
- `dm_sender.py`: 히스토리가 없는 DM은 입실 점검 종류만 보내고, 문구 값은 `load_day_values`(그날 일정·`at`)로 만든다. 날짜 확인은 `day` 기준. 경고 DM 둘은 휴식이 경고 처리일 때만.

### 마이그레이션 78

- 없앤 네 유형의 히스토리를 가리키던 발송 행은 `history_id`를 비우고 `message`에 `day`·`at`을 옮긴 뒤 히스토리를 지운다(발송 이력은 남는다).
- 히스토리 유형 CHECK와 하루 한 번 부분 유니크 인덱스를 새 유형으로 바꾼다. downgrade는 CHECK·인덱스만 되돌린다.

### 프론트엔드 (타입 맞추기만)

- `openapi.json`·`schema.gen.ts`를 다시 만들고, 히스토리 유형 이름 표에서 네 유형을 뺐다.

## 주요 결정

- T94 (2026-12-23 사용자 결정): 히스토리 10가지, 입실 점검은 발송 이력에만, 외출 처리 대상은 1회 초과 조치에 합침, PR은 R-6a → R-6b → FR-3.

## 검증

- 백엔드 `ruff`·`mypy`·`mypy tests`·`lint-imports`·`pytest` 전체 통과.
  - 단위: 입실 점검이 DM으로만 들어가는지·ZEP 점검의 QR DM 확인, 히스토리 없는 DM 발송·취소, 외출 DM은 경고 처리 휴식일 때만, 입실 점검 문구 값.
  - 통합: 입실 점검 DM 넣기(스위치·중복)·조회·잡기, 외출 DM은 그달 2번째 경고의 그날 처음 휴식에만, 종료 요약 외출 처리 대상.
  - API: 실시간 현황 외출 처리 대상, 경고 결정이 외출 히스토리를 만들지 않음.
- 마이그레이션: 개발 DB에서 upgrade → `aerich migrate` "No changes detected" → downgrade → upgrade.
- DBML 파서 검증 통과.
- 프론트 `typecheck`·`lint`·`format:check`·`vitest`·`build` 통과.
- CI(#379) 백엔드·프론트·E2E 통과.

## 남은 작업

- R-6b: 유형 10개(HRD 입실·퇴실, ZEP 입실 완료, 휴식 근거), ZEP 입장·퇴장 없앰, 감시 제외 종료 미기록, 묶음 없앰, 히스토리 응답에 알림·확인 필요.
- FR-3: 수강생 출결 상세 히스토리 표·하루 흐름.

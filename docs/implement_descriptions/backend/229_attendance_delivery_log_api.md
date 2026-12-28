# 229. 출결 발송 이력 API (FA-6 백엔드)

- 상태: 완료
- 관련 PR: #383
- 계획: [출결 프론트엔드 구현계획](../../implement_plans/attendance_frontend.md) FA-6, [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §7
- 이전 기록: [228 출결 재설계 R-6c: 히스토리 단건 응답에 보낸 알림 문구](228_attendance_redesign_r6c_delivery_content.md)

## 배경

FA-6 발송 이력 Figma 초안(`Admin - 출결` › FA-6 발송 이력)을 사용자가 확정했다(T97). 화면에는 발송 큐(`attendance_deliveries`)를 탭·상태·검색으로 보는 목록, 보낸 문구·상태 이력을 보는 패널, 전송 실패·확인 필요 건의 확인 처리가 필요하다. 지금까지는 발송 큐를 보는 API가 없었다.

초안을 보며 발송 결과 분류도 바꿨다(T97, 2026-12-28): '확인 필요'(UNCERTAIN)는 워커가 죽은 것으로 의심될 때만 두고, 응답을 받지 못한 요청은 모두 실패로 본다.

## 구현 내용

### 발송 결과 분류 (`domain/delivery.py`)

- `failure_outcome`: 429는 지금처럼 1분 뒤 4번까지, 그 밖의 오류(연결 실패·시간 초과·응답 중 끊김·이상한 응답·5xx·채널 없음 등)는 모두 `FAILED`. 예전에는 연결 실패·이상한 응답·5xx가 `UNCERTAIN`, 시간 초과가 `FAILED`였다.
- `UNCERTAIN`은 보내는 중 30초 lease가 지나도 결과가 없을 때(`lease_expired`)만 생긴다.
- 자동으로 다시 보내지 않는 것은 그대로다.

### 다시 보내기 준비

- 발송 잡(`AlertJob`·`DmJob`·`SummaryJob`)에 `manual`(= `manual_retries > 0`)을 더했다. 운영진이 [다시 보내기]한 건은 날이 지났어도(`day_passed`), 요약·미퇴실 DM의 마지막 시각이 지났어도(`too_late`) 보낸다. 알림 스위치·채널·근거 히스토리 규칙은 같다(스위치를 껐으면 취소).
- 하루 단위 요약(종료 요약·전날 미퇴실 공유)은 보낼 때 요약에 든 수강생을 발송 행 `message.student_ids`에 남긴다(목록 '해당 인원'·이름 검색). 이전에 보낸 요약은 없다(`people: null`).

### 조회·확인 처리 (`delivery_log.py` 도메인·서비스·저장소, `delivery_router.py`)

| API | 권한 | 내용 |
| --- | --- | --- |
| `GET /admin/cohorts/{id}/attendance/deliveries?tab=SLACK\|DM&status=ALL\|SENT\|FAILED\|CANCELLED&q=&cursor=&limit=` | `attendance.delivery.read` | 만든 시각 최신순, 커서 `(만든 시각, id)`. 전송 대기·전송중은 빼고, `FAILED` 필터는 확인 필요 포함. `counts`(이 탭의 상태별)·`tab_counts`(탭별)는 검색어만 따른다 |
| `GET …/deliveries/{delivery_id}` | `attendance.delivery.read` | 목록 칸 + 보낸 Slack 메시지·DM 본문·상태 이력·근거 히스토리(유형·날짜·시각)·마지막 확인 처리(처리자 이름) |
| `POST …/deliveries/{delivery_id}/review {action: DELIVERED\|RESEND}` | `attendance.delivery.manage` | 전송 실패·확인 필요만. `DELIVERED` → 전송 완료(`review_decision` DELIVERED), `RESEND` → 전송 대기·시도 수 0·`manual_retries` + 1(최대 3)·발송 작업 바로 깨움. `audit_logs` `attendance.delivery.delivered|resend` |

- 목록 항목: 종류(`kind`·`notice`)·상태·사유 코드·보낸 시각·날짜(`day`)·사람(`people`: 수강생별 발송은 그 수강생, 요약은 든 수강생)·한 줄 문구(`preview`: Slack 블록·DM 본문에서 꾸밈·태그·링크·제목을 빼고 ` · `로 이어 200자)·`manual_retries`·`reviewable`·`can_resend`.
- Slack 즉시 알림 행에는 수강생 칸이 없어 근거 히스토리의 수강생을 쓴다(`coalesce(d.student_id, h.student_id)`).
- 검색: 이름이 맞는 수강생(기수 명단에서 찾음)의 발송, 요약에 든 수강생, DM 본문·Slack 메시지 ILIKE(`%`·`_`는 글자 그대로).
- 오류: `attendance_delivery_not_found`(404), `attendance_delivery_not_reviewable`(409, 확인 처리 대상이 아니거나 그사이 상태가 바뀜), `attendance_delivery_resend_limit`(409).

## 주요 결정

- T97(2026-12-24·28 사용자 결정): 두 탭·칸 이름(해당 인원·대상·재시도)·상태 이름(전송 대기·전송중·전송 완료·전송 실패·확인 필요·취소됨)·필터·검색·확인 처리·영구 보관·실패 분류.
- 정렬은 기존 인덱스 `(cohort_id, created_at)`를 쓰려고 만든 시각 기준으로 했다(새 마이그레이션 없음).
- 다시 보내기는 같은 발송 행을 전송 대기로 돌린다(새 행을 만들지 않음). 상태 이력에 `manual_retry`가 남는다.

## 검증

- `ruff check`·`ruff format --check`·`mypy`·`mypy tests`·`lint-imports`
- `pytest` 전체 1,987개 통과 (새 테스트: `tests/unit/attendance/test_delivery_log.py`, `tests/api/test_attendance_deliveries.py`, 발송 작업의 수동 재발송·요약 수강생 기록)

- CI(#383) 백엔드·프론트엔드 검사·E2E 모두 통과.

## 남은 작업

- FA-6 화면 PR(탭 통일 PR F173 뒤).

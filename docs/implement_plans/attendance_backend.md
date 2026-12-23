# 출결 관리(Auto_monitor 이전) 백엔드 상세 구현계획

> 상태: **다시 설계** (2026-12-15, T35~T44): ZEP 감시 이전에 그치지 않고 **HRD-Net 출결 API + ZEP 이벤트**로 실시간 출결 현황·일자별 출결/휴식 히스토리·운영진 확인 항목 처리를 만든다. AT-1~AT-5a는 그대로 쓰고, AT-5b 판정과 `zep_daily_logs`는 다시 만든다(T35). 남은 작업은 AT-6~AT-14(T44, HRD 먼저)
> **다시 설계 (2026-12-15, T53)**: 출결은 **HRD-Net 값이 기준**이고 ZEP 이벤트는 그날의 **참고 히스토리**(확인 필요 표시)로 남긴다. 운영진이 확인하고 필요하면 HRD-Net에 직권 정정을 요청한 뒤 **출결 정정 기록**을 남기고, 반영은 다시 조회로 맞춘다. 감시 켜기·끄기를 없애고 ZEP 이벤트를 받을 때마다 감시 조건(진행 중 + ZEP 로그 채널 기수의 감시일, 수강 중 수강생)을 확인한다. 수강생 현재 상태는 DB `attendance_presences`에 둔다. 최종 출결 계산(T41·T51 ⑧)은 없앤다. PR은 AT-10b(감시 켜기 삭제·수신 조건) → AT-10c(기록 테이블 재구성) → AT-11 → AT-12(확인·정정 기록) → AT-13 → AT-14
> 결정: `docs/decisions.md` §2-2 **T1~T53** (다르면 decisions가 우선. T19~T24·T26·T34②는 T35~T44로 바뀜)
> 기준 설계: 노션 「HRD-Net API, Zep 입퇴실 및 카메라 On/Off 로그 기반 출결관리 체계」, 규정 「출결 및 제적 관리 체계 도입을 위한 통합 규정」(출석 처리·휴식 규정), API 「HRD-NET 수강생 출결 API 정보」(인증키는 기록하지 않는다)
> 원본: `prev_tools/Auto_monitor-main` 클라우드판(발송·Slack·Discord 부분만 참고)
> 화면 계획: `docs/implement_plans/attendance_frontend.md`
> 이전 계획(2026-12-02 엔진 포팅, 2026-12-10 `zep_daily_logs` 판정)은 git 이력에 있다

---

## 0. 범위

### 포함
- **HRD 연동**: 수강생 출결 상태 API로 수강생 연결(HRD 훈련생 ID), 월별 출결 API를 5분마다 조회해 일자 행에 HRD 입실·퇴실·출결 코드 반영, 다음 날 다시 조회 (T38)
- **ZEP 수집**: Slack Events API → `POST /integrations/slack/events` (T17), 닉네임 → 수강생(T33)
- **수강생 종합 상태(실시간)**: 미입실·입실 완료·수강중·휴식중·퇴실 완료·미퇴실 (T35)
- **휴식 기록**: 카메라 OFF 휴식·ZEP 퇴실 구간, 1회 제한 경고·월 2회째 외출 처리 필요, 하루 총량(규정 계산) (T39)
- **확인 항목**: 유형별 생성, 운영진 처리(결과·사유·메모), HRD 반영 체크와 다음 날 재조회 (T40)
- **최종 출결**: HRD 결과 + 확인 항목 처리 결과 → 최종 출결·판별 사유 배열 (T41)
- **알림**: 수강생 Discord DM(자동 판단·처리 결과·휴식 내역), Slack 운영진 알림(AT-13에서 다시 정함) (T42)
- 기수 출결 설정(T37)·과정 알림 채널·채널 만들기(T27·T30)·변경 이력·설정 점검(T29)·수강생 연결(T31·T33) — 이미 만든 것
- 현황·출결 히스토리·휴식 히스토리 조회, 운영 경고, 정리 작업, 전환 절차 문서

### 제외
- HRD 출결 수정(HRD는 읽기만, 직권 처리는 운영진이 HRD에서 한다) (T35·T40)
- 재입실 유예, 확인/조치 구분, 행정 처리 기준 설정 (T37)
- 사전 공지 휴식·사전 공유 외출 자동 제외(확인 항목에서 처리) (T39)
- 제적 규정, 지각·외출·조퇴 3회 = 결석 1일 같은 기간 누적 환산(필요하면 히스토리 화면 때 따로 결정)
- Slack 채널 이력 읽기·재생(T17), 원본 엔진 포팅(T2), Firestore 가져오기(T25), 로컬 앱 기능(T1)

---

## 1. 기존 구현 보호 원칙 (반드시 지킨다, T13)

멘토링·디스코드 등 기존 **기능 동작**을 바꾸지 않는다. 출결에 필요한 **스키마 변경은 한다.** PR마다 아래를 확인한다.

1. **새 컨텍스트 `app/contexts/attendance/`에 담는다.** 기존 컨텍스트의 동작·검증·응답 필드는 바꾸지 않는다. 다른 컨텍스트 데이터는 그 컨텍스트의 공개 조회 함수(application)를 읽기 전용으로 쓰거나 `app/composition`에서 조합한다(`lint-imports` 유지).
2. **기존 테이블 변경은 새 칸만**: `bootcamps.attendance_slack_channel_id`(AT-3a), 이미 있는 `students` 출결 칸·`employees.slack_member_id`(AT-1), `students`의 HRD 훈련생 ID(AT-7, T43). 새 칸은 NULL 허용, 명단 동기화(A10·A19)는 출결 칸을 덮어쓰지 않는다. 기존 API 응답에는 새 필드만 더한다.
3. **출결 테이블은 운영 데이터가 없어 새 마이그레이션으로 고친다**(T24·T43). 커밋된 마이그레이션(43·55·56)은 고치지 않는다.
4. **권한은 카탈로그에 이미 있는 8개**(T9)를 그대로 쓰고 설명 문구만 새 기능에 맞춘다. 권한 코드·직위 권한은 건드리지 않는다.
5. **공휴일은 `public_holidays`를 읽기만** 한다(T7).
6. **알림 발송은 출결 전용 큐**(`attendance_deliveries`)를 쓴다. 메일·SMS·멘토링 알림·디스코드 작업 흐름은 바꾸지 않는다.
7. **워커 작업은 새 모듈 `app/workers/tasks/attendance.py`**(compose의 worker·scheduler 명령에 추가). 기존 정기 작업 시각과 겹치지 않게 정리 작업 시각을 고른다.
8. 공용 부품(`core/*`, `shared/*`, `integrations/*`)을 고치면 기존 호출부 동작이 그대로인지 테스트로 확인하고 PR 본문에 적는다.
9. 매 PR에서 **기존 테스트 전체**가 고치지 않은 채 통과해야 한다.

---

## 2. 공통 규약

### 2.1 API
- 기수 단위: `/api/v1/admin/cohorts/{cohort_id}/attendance/...`
- 과정 단위: `/api/v1/admin/bootcamps/{bootcamp_id}/attendance/...` (과정 알림 채널)
- 기수 무관: `/api/v1/admin/attendance/...` (연결 상태·Slack/Discord 디렉터리, AT-2)
- 외부(인증 없음, Slack 서명 ±300초 + 팀 ID): `POST /api/v1/integrations/slack/events`(ZEP 로그, T17), `POST /api/v1/integrations/slack/interactions`(Slack 버튼을 쓰기로 하면, AT-13)
- 응답·오류·페이지는 기존 규약. 외부 ID(Slack·Discord·HRD 훈련생 ID)는 문자열. 시각은 `timestamptz`, 날짜는 KST `date`, 하루 중 시각은 자정부터 지난 분(`smallint`).

### 2.2 권한 (T9, 코드 그대로)
| 코드 | 조회 | 관리 |
| --- | --- | --- |
| `attendance.monitor` | 실시간 현황·출결 히스토리·휴식 히스토리·확인 항목·운영 경고 | 감시 시작·중지 |
| `attendance.settings` | 출결 설정·변경 이력·과정 알림 채널·봇 연결 상태 | 설정 수정, 운영 상태 전환, 과정 알림 채널, 채널 만들기 |
| `attendance.roster` | 수강생 ZEP·Discord 연결 | ZEP 닉네임, Discord ID, 일시 감시 제외, 시험 DM (HRD 훈련생 ID는 명단 동기화가 채워 보여 주기만, T50) |
| `attendance.delivery` | 발송 이력 | 발송 확인 처리·다시 보내기, **확인 항목 처리·HRD 반영 체크**(T22와 같은 권한) |
- 모두 기수에 속한 권한(담당 범위). 관리는 조회를 포함(A86), 최고 관리자는 모두.

### 2.3 외부 연동
| 연동 | 위치 | 환경 변수 |
| --- | --- | --- |
| Slack Web API·서명 검증 (AT-2) | `integrations/slack/` | `SLACK_DRIVER`, `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET`, `SLACK_WORKSPACE_ID` |
| Discord REST v10 (DM, AT-2) | `integrations/discord/` | `DISCORD_DRIVER`, `DISCORD_BOT_TOKEN` |
| **HRD-Net 출결 API (AT-7)** | `integrations/hrd/` | `HRD_DRIVER`(console·http), `HRD_API_KEY` |
- HRD 주소: `https://hrd.work24.go.kr/jsp/HRDP/HRDPO00/HRDPOA60/HRDPOA60_4.jsp` (GET, `returnType=JSON`, `outType=2`, `srchTrprId` = `hrd_net_bootcamps.hrd_net_id`, `srchTrprDegr` = `hrd_net_bootcamp_cohorts.cohort_number`). 공식 문서 `https://hrd.work24.go.kr/hrdp/ap/papco/PAPCO0701T.do`.
  - 수강생 출결 상태: `returnJSON.trneList[]` — `trneeCstmrId`(숫자 → 문자열로 저장), `trneeCstmrNm`, `lifyeaMd`(YYYYMMDD), `trneeSttusNm`, `trneeTracseSe`, 훈련·출석·결석·휴가·공가 일수
  - 월별 출결: `srchTorgId=student_detail`, `atendMo=YYYYMM` → `returnJSON.atabList[]` — `trneeCstmrId`, `cstmrNm`, `atendDe`(YYYYMMDD), `atendSttusCd`(01 출석·02 결석·03 지각·04 외출·05 조퇴·99 중도탈락미출석, **휴가는 코드 없음**), `atendSttusNm`, `lpsilTime`·`levromTime`(`HHMM`, `"0000"`은 없음)
  - 인증키는 문서·코드·로그에 남기지 않는다. 요청 URL을 로그에 남길 때 `authKey`를 지운다.
- Slack 앱 스코프·이벤트 구독은 그대로(`external_setup.md` §9). HRD 키 발급·설정은 `external_setup.md`에 절을 더한다(AT-7).

### 2.4 Redis
| 키 | 내용 | 수명 |
| --- | --- | --- |
| `oz:attendance:student:{cohort_id}:{student_id}` (해시) | 날짜, 상태 앎 여부, ZEP 접속·카메라, 입실 완료 시각, 진행 중 휴식/ZEP 퇴실 구간 ID, 마지막 `message_ts`, 보낸 알림 표시 | 2일 TTL |
| `oz:attendance:due` (정렬 집합) | 다음에 확인할 시각(1회 제한·하루 총량 도달, 미입실 유예 끝, 종료) | 처리하면 지움 |
| `oz:attendance:lock:{cohort_id}:{student_id}` | 수강생별 잠금 | 10초 |
| `oz:attendance:hrd:{cohort_id}` (해시) | 마지막 HRD 조회 시각·결과·오류 | 2일 TTL |
| `oz:attendance:worker`, `oz:attendance:ingest` | 작업·수신 상태(기존) | - |
- AT-10c부터 수강생 상태(ZEP 접속·카메라·바뀐 시각·마지막 이벤트 `ts`)는 Redis가 아니라 DB `attendance_presences`에 둔다(T53 ⑥). 위 수강생 해시와 '상태 모름'·Redis를 잃었을 때 다시 만들기는 AT-10c에서 없앤다.
- 감시 대상은 미리 정하지 않고 ZEP 이벤트를 받을 때마다 기수·수강생 조건을 확인한다(T53 ②).

### 2.5 백그라운드 작업 (taskiq)
| 작업 | 주기 | 내용 |
| --- | --- | --- |
| `attendance.hrd_poll` | 5분 | 진행 중 기수, 시작 1시간 전 ~ 자정 + 10분: 이번 달 월별 출결 조회 → 일자 행 HRD 칸 갱신(바뀐 것만), 상태 재계산 (T38) |
| `attendance.hrd_recheck` | 매일(시각은 AT-8에서) | 어제 날짜 다시 조회(규정 13), HRD 반영 체크한 확인 항목의 다음 날 재조회·불일치 표시(T40) |
| `attendance.tick` | 1분 | `due` 처리(휴식 제한·총량 도달, 미입실 유예 끝), 종료·퇴실 마감 뒤 확인 항목 생성, 하루 마감, 발송 |
| `attendance.cleanup` | 매일 04:30 KST | 발송 이력 보관 기간 삭제. 일자·휴식·확인 항목은 영구 |

### 2.6 멱등·동시성
- 같은 수강생의 ZEP 이벤트·1분 작업·HRD 반영은 수강생 잠금 안에서 하나씩. 마지막 반영 `message_ts`보다 이르거나 같은 이벤트는 버린다.
- 일자 행은 (student_id, attend_date) UNIQUE, HRD 반영은 upsert. 확인 항목은 (유형, 일자 행, 근거) 기준으로 한 번만 만든다.
- 설정은 `revision` 낙관적 잠금(409). 발송 키는 결정적 해시 PK + `ON CONFLICT DO NOTHING`(기존).

---

## 3. 데이터 모델

### 3.1 그대로 쓰는 것
| 필요한 것 | 쓰는 곳 |
| --- | --- |
| 기수·과정·담당 범위·HRD 과정/회차 | `cohorts`, `bootcamps`, `hrd_net_bootcamps`(`hrd_net_id`), `hrd_net_bootcamp_cohorts`(`cohort_number`), 담당 배정 |
| 수강생·감시 제외 | `students`(수강 상태, `zep_nickname`·출처, `discord_user_id`, 일시 감시 제외) |
| 담당자 Slack 태그 | `employees.slack_member_id` |
| 공휴일 | `public_holidays` (읽기만) |
| 설정 변경 이력·처리 기록 | `audit_logs` |
| 발송 큐 | `attendance_deliveries`(즉시 알림은 히스토리 연결 `history_id`, 보낸 메시지 고치기 예약 칸, AT-13a) |

### 3.2 바꾸는 것
| 대상 | 변경 | PR |
| --- | --- | --- |
| `attendance_settings` | 지움 `daily_break_limit_minutes`·`admin_basis`·`reentry_wait_minutes`, 더함 퇴실 마감(기본 종료 + 60분), `break_limit_minutes` CHECK 10~30, `entry_minute`·`exit_minute`은 정규 일정 시작·종료 (T37) | AT-6 |
| `students` | 더함 HRD 훈련생 ID(`varchar null`, 기수 안 유일) (T43)·생년월일(`date null`, Airtable 원천) (T46) | AT-7a |
| `zep_daily_logs` | **삭제** (T43), 발송 큐 `zep_daily_log_id`도 (T48) | AT-8a |
| `attendance_days` | **새로** (§3.3) | AT-8a |
| `attendance_breaks` | **새로** (§3.4) | AT-8a |
| `attendance_issues` | **새로** (§3.5) | AT-8a |
| `attendance_settings` | 지움 `status`·`monitoring_enabled`·`activated_at` (T53) | AT-10b |
| `attendance_days` | **HRD 일별 출결만** 남김(ZEP 근거·휴식 누계·최종 출결 칸 삭제, T53) | AT-10c |
| `attendance_issues` | **`attendance_histories`로** — ZEP 참고 히스토리 + 확인 필요·확인 상태, 기수·수강생·날짜 참조 (T53) | AT-10c |
| `attendance_breaks` | 기수·수강생·날짜 참조 (T53) | AT-10c |
| `attendance_presences` | **새로** — 수강생당 한 행, ZEP 접속·카메라·바뀐 시각·마지막 이벤트 `ts` (T53 ⑥) | AT-10c |
| 출결 정정 기록 | **새로** (T53, 이름은 AT-12에서) | AT-12 |
| `attendance_deliveries` | 연결 칸을 일자·휴식·히스토리로, 종류 정리 | AT-13 |
- 칸 이름·인덱스는 그 PR에서 확정하고 `docs/database_schema_v2.dbml`도 같은 커밋에서 고친다(`@dbml/core` 검증).

> §3.3~3.5는 AT-8a 구조다. T53에 따라 AT-10c에서 `attendance_days`는 HRD 칸만, 확인 항목은 `attendance_histories`(최초 입실·퇴실·재입실·조기 퇴실·1회/일일 휴식 제한 초과 등, 확인 필요 유형은 확인 대기 → 확인 완료: 정정 불필요 / 정정 요청함·확인한 사람·시각·메모)로 바꾸고, AT-12에서 출결 정정 기록(근거 히스토리 하나 이상, 다시 조회 때 반영 비교)을 더한다.

### 3.3 `attendance_days` (수강생 × 날짜)
| 칸 | 내용 |
| --- | --- |
| `cohort_id`, `student_id`, `attend_date` | UNIQUE(student_id, attend_date), 인덱스 (cohort_id, attend_date) |
| HRD | 입실 시각·퇴실 시각(분, 없으면 NULL), 출결 코드·이름(휴가는 코드 NULL), 처음·마지막 조회 시각, 다음 날 재조회 시각 |
| ZEP | 최초 입실 시각, 입실 후 카메라 ON 시각(= 입실 완료 근거) |
| 휴식 | 하루 총량(규정 계산, 분), 카메라 OFF 휴식 누계, 휴식으로 처리된 분 |
| 최종 | 최종 출결 `text[]`(정상 출석·외출·지각·조퇴·결석·휴가·확인 필요), 판별 사유 `text[]`, 마감 시각 |

### 3.4 `attendance_breaks` (휴식·ZEP 퇴실 구간 한 번 = 한 행)
| 칸 | 내용 |
| --- | --- |
| `day_id` | FK `attendance_days` |
| `kind` | `CAMERA_OFF`(휴식) · `ZEP_EXIT`(ZEP 퇴실 구간, 한도 계산 제외) |
| 시작·끝·분 | 구간 안(시작 ~ 종료, 점심 제외) 분, 진행 중이면 끝 NULL |
| 근거 | 시작·끝 Slack 메시지 ts·원문 (T28) |
| 경고 | 1회 제한 초과 여부, 그달 몇 번째 초과인지(경고 / 외출 처리 필요), 하루 총량 초과 여부 |

### 3.5 `attendance_issues` (확인 항목)
| 칸 | 내용 |
| --- | --- |
| `day_id`, `break_id`(null) | 근거 |
| `type` | ZEP 입실 지연 · 휴식 경고 · 휴식 외출 처리 필요(월 2회째) · 하루 총량 초과 · ZEP 재입실 · 조기 퇴실(카메라 꺼진 채 종료 포함) · 늦은 퇴실 · 미퇴실 · 종일 미참여 |
| `status` | `OPEN`(확인 필요) · `RESOLVED`(처리 완료) |
| 처리 | 결과(외출·지각·조퇴·결석·휴식 처리·해당없음), 사유(네트워크 장애·ZEP 오류·장비 문제·정전·HRD 장애·사전 공유·기타), 메모(기타면 필수), 처리자·시각, '휴식으로 처리된 분' |
| HRD 반영 | 체크한 사람·시각, 다음 날 재조회 결과(일치·불일치) |

---

## 4. 판정 규칙 (T36·T39·T40·T41, `contexts/attendance/domain/`)

순수 모듈로 만들고 경계값을 단위 테스트로 고정한다. AT-5a의 `zep_log.py`·`nickname.py`는 그대로, `schedule.py`는 AT-6에서 고친다.

### 4.1 시각 (AT-6, `schedule.py`)
- 감시 시작 = 일정 시작 − 1시간(T36). 휴식 구간 = 일정 시작 ~ 종료 − 점심(T39).
- 지각 처리 마감 = 점심을 뺀 남은 훈련시간이 소정훈련시간의 50% 이하가 되는 시각(규정의 4단계 계산, 예: 09:00~18:00·점심 1시간 → 13:00).
- QR 판정: 시작 + 10분 59초까지 정상, 지각 처리 마감 전까지 지각. 퇴실 QR은 종료 − 10분부터 정상, 퇴실 마감 뒤 늦은 퇴실.
- 하루 휴식 총량 = 소정훈련시간(시간) × 10분, 지각 입실자는 남은 훈련시간(시간 단위 버림) × 10분. 지각 입실자의 기준 시각은 **입실 완료 시각**, 정상 입실자는 소정훈련시간을 시간 단위로 반올림(T45).

### 4.2 상태 (AT-9, `state.py`, T51)
- ZEP 이벤트(입장·퇴장·카메라 ON·OFF)와 시간(1분 작업)으로 수강생 하루 상태를 바꾼다. HRD 값(QR)은 쓰지 않는다: 휴식·ZEP 입실 지연·하루 휴식 총량 기준은 **ZEP 입실 + 카메라 ON 시각**(T51 ②③, T45 ③의 '입실 완료 시각'을 바꿈).
- 휴식: ZEP 입실 + 카메라 ON 뒤 휴식 구간 안에서 카메라 OFF ~ ON. 점심 시작에서 멈추고 점심 끝에 꺼져 있으면 다시 센다. 분은 올림.
- 카메라를 끈 채 퇴장하면 휴식을 퇴장에서 끊고, 다시 들어왔는데 카메라가 꺼져 있으면 새 휴식(1회 제한은 휴식마다, T51 ④).
- ZEP 퇴실 구간: 퇴장 ~ 다시 입장. 휴식 한도에 넣지 않는다. 수업 시간(시작 ~ 종료, 점심 제외)에 걸친 경우만 행을 만들고 다시 들어오면 'ZEP 재입실'(T51 ⑤), 돌아오지 않고 종료되면 '조기 퇴실'.
- 결과는 저장할 휴식 행(만들 때·표시가 바뀔 때·닫을 때만), 새 확인 항목, 일자 행 값, 다음 확인 시각 `due`.

### 4.3 확인 항목·최종 출결 (AT-9, `judgement.py`)
| 확인 항목 | 생기는 때 |
| --- | --- |
| ZEP 입실 지연 | 시작 + 미입실 유예 뒤에 입실 완료 |
| 휴식 경고 / 외출 처리 필요 | 카메라 OFF 휴식이 1회 제한을 넘는 순간(그달 첫 번째 경고, 두 번째부터 외출 처리 필요) |
| 하루 총량 초과 | 카메라 OFF 휴식 + 처리된 분이 하루 총량을 넘는 순간 |
| ZEP 재입실 | 수업 중 퇴장 후 다시 입장 |
| 조기 퇴실 | 종료 때 ZEP 퇴장 상태 또는 카메라 꺼진 채 |
| 늦은 퇴실 · 미퇴실 | HRD 퇴실이 퇴실 마감 뒤 · 자정까지 퇴실 없음 |
| 종일 미참여 | QR 체크인은 했는데 종일 ZEP 미접속 또는 카메라를 한 번도 안 켬 |
- **T53으로 바뀜**: 최종 출결 계산·판별 사유는 없애고 출결은 HRD 값을 따른다. 아래 항목은 히스토리 유형으로 남는다(AT-10c에서 유형·확인 필요 여부를 정한다).
- 하루 마감(늦은 퇴실·미퇴실·종일 미참여)은 다음 날 00:10 마지막 HRD 조회 뒤에 한다. 06:00 재조회·다시 동기화·확인 항목 처리 때 최종 출결을 다시 계산한다(T51 ⑦).
- 최종 출결: 미처리 확인 항목이 있으면 '확인 필요'. 아니면 HRD 코드의 출결 + 처리 결과(외출·지각·조퇴·결석)를 합친다 — 결석이 있으면 결석 하나, 정상은 다른 값이 있으면 뺀다, 휴식 처리·해당없음은 넣지 않는다(T51 ⑧). 판별 사유 배열을 함께 남긴다(T41).
- HRD 훈련생 ID가 없는 수강생은 ZEP + 카메라 ON만으로 판정하고 사유 'HRD 미연결', HRD 기반 확인 항목은 만들지 않는다(T51 ①). 그날 HRD 행이 없으면 처리 결과, 없으면 '확인 필요'. HRD 코드 99(중도탈락)인 날은 판별하지 않는다(확인 항목 없음, 최종 출결 비움, T51 ⑥).
- 상태를 모르면(감시를 수업 중에 켠 날, Redis 손실) 첫 이벤트로 접속·카메라 상태만 알고 'ZEP 입실 지연'은 판정하지 않는다.

---

## 5. PR 계획 (T44)

🔒는 실제 확인에 외부 준비물이 필요한 PR(테스트는 가짜 어댑터).

### AT-6. 설정 칸 정리·시각 계산
- 마이그레이션: §3.2 `attendance_settings` + 모델·DBML, 설정 API·변경 이력 요약·설정 점검·DM 문구 구분(지울 칸 반영)
- `schedule.py`: 감시 시작(시작 − 1시간), 휴식 구간(시작 ~ 종료 − 점심), 지각 처리 마감, QR 판정 구간, 하루 총량(규정 계산)
- 정한 것(T45): 퇴실 마감은 종료 뒤 분(`checkout_deadline_minutes`, 기본 60), 지각 입실자 총량은 입실 완료 시각 기준, 기본 일정 10:00~18:50·점심 11:50~12:50, AT-5b 판정 모듈은 지금 지움
- 테스트: 계산 경계값(점심이 마감 계산에 걸치는 경우, 버림), 마이그레이션 왕복

### AT-7a. 생년월일·HRD 훈련생 ID 칸 (T46)
- 마이그레이션 58: `students.birth_date`(Airtable `생년월일`, 명단 동기화가 채움)·`hrd_trainee_id`(기수 안에서 유일)
- 수강생 상세 API에 생년월일
- 테스트: 레코드 해석(형식·빈 값, `source_fields`에서 뺌), 동기화 생성·갱신, 유일 제약

### AT-7b. HRD 클라이언트·수강생 연결 (T47, 구현 기록 183)
- `integrations/hrd/`: 수강생 출결 상태·월별 출결 조회, console 드라이버(고정 데이터), http 드라이버(타임아웃·오류 변환), 응답 파서(휴가 코드 없음, `"0000"`)
- 수강생 연결: 이름 + 생년월일로 찾아 `hrd_trainee_id`에 저장, 못 찾음·여럿은 목록으로 보여 주고 수동 연결. API는 수강생 연결 화면 범위(`attendance.roster`)
- 개발용 CLI로 실제 호출(키는 `.env`) → **당일 값 반영 시점 확인**을 기록에 남긴다
- 정한 것(T47): [HRD 연결] 버튼 + 매일 03:30 진행 중 기수, 못 맞춘 수강생은 응답·연결 목록 상태로 보여 주고 HRD 목록에서 수동 연결
- 실제 호출 확인(2026-12-15): 요청 주소는 실제 API로 302를 보내고 `returnJSON`은 JSON 문자열. 당일 입실·퇴실 시각은 바로 반영되지만 **출결 코드는 퇴실 전까지 `02`(결석)**, 일찍 나가면 `05`(조퇴) → 당일 판단은 입실·퇴실 시각으로, 확정 코드는 다음 날 재조회로(AT-8·AT-9)
- 테스트: respx로 응답 고정, 파서 경계, 연결 규칙

### AT-7c. HRD 훈련생 ID를 Airtable `고유 ID`로 (T50, 구현 기록 186)
- 명단 동기화가 `고유 ID`를 `students.hrd_trainee_id`에 저장(형식 오류·같은 기수 중복은 비우고 매핑 실패에 남김)
- AT-7b의 이름 + 생년월일 자동 연결·버튼·매일 03:30 작업·수동 연결·훈련생 목록 API 삭제, `hrd-check`는 저장된 ID와 HRD 일치 수를 보여 줌
- 테스트: 레코드 해석, 동기화 저장·맞바꾸기·중복·원천 삭제 수강생과 겹침

### AT-8a. 기록 테이블 3개 (T48, 구현 기록 184)
- 마이그레이션 59: `zep_daily_logs` 삭제(발송 큐의 `zep_daily_log_id`도), `attendance_days`·`attendance_breaks`·`attendance_issues`(§3.3~3.5)
- 테스트: 제약(값·관계·부분 유니크·복합 FK), 마이그레이션 왕복

### AT-8b. HRD 조회 작업 (T49, 구현 기록 185)
- `attendance.hrd.poll`(5분)·`attendance.hrd.recheck`(매일 06:00): 일자 행 HRD 칸 upsert, 바뀐 것만 갱신
- 날짜별 다시 동기화 `POST …/attendance/hrd/sync`(`attendance.monitor.manage`)
- 정한 것(T49): 진행 중 기수 전부의 감시일, 감시 시작 ~ 다음 날 00:10, 연결 안 된 HRD 행은 건수만, 재조회는 반영 체크한 확인 항목의 일치·불일치
- 테스트: upsert 멱등, 다음 날 덮어쓰기, 감시일 아님

### AT-9. 판정 도메인 다시 만들기 (T51, 구현 기록 187)
- AT-5b의 `state.py`·`judgement.py`를 §4.2·§4.3으로 다시 쓴다(입력 형식·`due` 방식·테스트 틀은 이어서 쓴다). 월 경고 횟수는 입력으로 받는다
- 테스트: 상태 전이 전 경로, 휴식·점심·구간 밖 걸침, 확인 항목 유형별, 최종 출결 조합

### AT-10. ZEP 수신 연결 🔒 (T52, 구현 기록 188)
- `POST /integrations/slack/events`: 서명·팀·채널·`bot_id`·subtype 필터 → 파서 → 닉네임 → 감시 중·감시일 확인 → 수강생 잠금 → 상태 전이 → 일자·휴식·확인 항목 저장(한 트랜잭션) → Redis 갱신(커밋 후)
- `external_setup.md` §9 Slack 앱 설정 정리
- 테스트: 서명 401·팀 403·`url_verification`, 재시도 중복, 무시 조건, 순서·중복, 이벤트별 저장
- 정한 것(T52): 감시일 0시부터 모든 이벤트, Redis 상태가 없으면 감시 시작이 그날 0시 이전이고 ZEP 값이 없을 때만 처음부터(아니면 모름 + 기록에서 누계), 다시 켜면 모름, 진행 중으로 남은 구간은 마지막으로 알던 때에 닫음(진행 중 구간 행은 분이 바뀔 때마다 저장)

### AT-10b. 감시 켜기 삭제·수신 때 감시 조건 확인 (T53, #331, 구현 기록 189)
- 감시 켜기·끄기 삭제: 운영 상태·시작/중지/상태 변경 API, `monitoring_enabled`·`activated_at`(마이그레이션 60)
- ZEP 수신은 이벤트마다 기수(그 채널·진행 중·감시일)와 수강생(수강 중·일시 제외 아님·닉네임) 조건을 확인
- Redis 상태가 없으면 그날 ZEP 값이 없을 때 처음부터(T52 ② 대신, AT-10c에서 현재 상태 테이블로 바뀜)
- 테스트: 진행 중이 아닌 기수·하차 수강생 무시, 채널로 설정 찾기

### AT-10c. 기록 테이블 재구성 (T53·T54, #332, 구현 기록 190)
- 마이그레이션 61: `attendance_issues` 삭제, `attendance_days`는 HRD 칸만, `attendance_breaks`는 기수·수강생·날짜 참조 + `counted_as_break`(재입실 휴식 처리), 새 `attendance_histories`(유형·확인 필요·확인 상태)·`attendance_presences`(수강생당 한 행), 기존 기록 행 삭제
- 도메인: `state.py` 현재 상태 + 그날 기록(`DayRecord`) → 현재 상태·구간 행·히스토리·`due`, `judgement.py`는 하루 마감 히스토리만(최종 출결 계산 삭제), `domain/zep_ingest.py`(상태 다시 만들기) 삭제
- ZEP 수신: 수강생 잠금 안에서 DB 현재 상태·그날 기록을 읽어 반영하고 한 트랜잭션으로 저장, Redis는 잠금·`due`만
- HRD: 재조회는 어제(감시일이면)만, 'HRD 반영' 일치·불일치 삭제(응답 `recheck_match`·`recheck_mismatch` 삭제)
- 정한 것(T54): 히스토리 유형, 확인 필요는 출결 영향 유형만, 1회 휴식 초과는 한 유형(그달 2번째부터 확인 필요), 휴식 처리는 재입실만, 현재 상태 칸 최소, 기존 기록 행 삭제
- 테스트: 상태 전이(입실·휴식·제한·퇴장·재입실·수업 종료·날짜 넘김), 제약(값·확인 상태 관계·부분 유니크·복합 FK), 저장소 왕복·멱등, 수신 API

### AT-11. 1분 작업 ✅ (#333, 구현 기록 191, T55)
- `attendance.tick`(매분, Redis 단일 실행 잠금 — 못 잡으면 그 회차 건너뜀)
  - 감시 제외 정리(T55 ①): 현재 상태 행이 감시 조건에 맞지 않으면 진행 중 구간을 지금 닫고(`close_now`) 현재 상태 행·`due` 삭제. 앞선 날 `due`가 남아 있으면 그날을 먼저 마저 처리
  - `due` 처리: 확인 시각의 날 일정으로 지금까지 처리(1회 제한·하루 총량 도달, 진행 중 구간 행, 수업 종료·조기 퇴실, 밤을 넘긴 준비). 그사이 ZEP 수신이 `due`를 미뤘으면 건너뜀. 감시일이 아닌 날은 기록 없이 다음 날 0시로 미룸
- '수강 준비 완료'(READY) 히스토리(T55 ⑥): 마이그레이션 62, 카메라를 켠 채면 `due`에 다음 날 0시
- 하루 마감(T55 ②~④): HRD 조회 작업이 지난 날을 받으면 이어서 그날 감시 대상 수강생의 미퇴실·늦은 퇴실·종일 미참여(최초 입실·수강 준비 완료 기준)를 더함. [다시 동기화] 응답은 그대로
- 테스트: `FixedClock`으로 하루 전체 시나리오(수신 + 1분 작업), 단일 실행 락, 감시 제외 정리, 하루 마감

### AT-12. 히스토리 확인·출결 정정 기록 (T56, PR 둘)
#### AT-12a. 히스토리 확인 ✅ (#334, 구현 기록 192)
- `GET /admin/cohorts/{id}/attendance/histories?from=&to=&student_id=&type=&check=pending|done|reference&cursor=&limit=` 최신순(일이 생긴 시각), 확인 상태별 `counts`, 근거 구간 함께. `GET …/histories/{history_id}`
- `POST …/histories/{history_id}/check` `{memo, counted_as_break}`: '정정 불필요'로 확인, 다시 고르기 허용, 정정 기록에 묶인 히스토리는 409, 휴식 처리는 퇴실 구간이 있었던 재입실만 → 하루 총량 다시 봐서 '하루 휴식 초과' 추가, 감사 로그 `attendance.history.check`
- 권한 `attendance.monitor.read|manage` (설명 문구만 고침)
- 테스트: 확인 규칙·하루 총량 경계, 목록 조건·커서·건수, 권한

#### AT-12b. 출결 정정 기록 ✅ (#335, T57: 그날이 지난 뒤 받은 값과만 비교, HRD 미연결도 만들고 `hrd_linked`로 안내, 반영됨은 그대로, 30일은 처음 요청부터)
- 새 테이블(근거 히스토리 연결 포함)·마이그레이션, 만들기(근거 히스토리 '정정 요청함' 확인 완료)·반영 전 수정·취소(근거는 확인 대기로)·메모, 목록·단건
- HRD를 받을 때마다 그날 정정과 비교 → 반영됨, 06:00 재조회가 반영 대기 정정 날짜도 다시 받음, 요청 뒤 30일이면 미반영
- 테스트: 상태 전이, 같은 수강생·날짜 반영 대기 하나, 반영 비교(코드·시각), 30일, 권한

### AT-13. 알림 (T58, PR 셋) ✅
#### AT-13a. 발송 큐 정리·발송 워커·Slack 즉시 알림·메시지 갱신 ✅ (#336, T58 ⑫⑬: 그날 안이면 늦어도 보냄, 이미 처리됐으면 처리 줄과 함께, 발송 이력은 AT-14)
- `attendance_deliveries` 정리(히스토리 연결, 종류), 기수 설정 스위치 Slack·DM 따로·`dm_messages` 삭제, 발송 워커(상태 머신, 재시도, 불확실)
- 수업 중 확인 필요 히스토리가 생기면 과정 알림 채널로 즉시(조교 태그, [정정 처리] 링크), 화면에서 확인·정정하면 메시지에 처리 줄, 히스토리 확인 사유 필수
- 테스트: 발송 키 중복 없음, 상태 머신, 태그 대상, 메시지 갱신
- 실제: 기수 설정 `slack_alerts_enabled`(`notifications_enabled`·`notify_slack` 대신, `notify_discord`·`dm_messages`는 AT-13c), 마이그레이션 64, 매분 `attendance.deliveries.send` + ZEP 수신·1분 작업·화면 처리 뒤 바로 깨움, [정정 처리] 링크는 `/admin/attendance/corrections?cohort=&history=`(FA 화면 주소)
#### AT-13b. Slack 버튼·아침 요약 (T59, PR 둘: AT-13b-1 버튼·사유 창 #337 → AT-13b-2 아침 요약 #338) ✅
- `POST /integrations/slack/interactions`: [정정 불필요]·[휴식으로 처리] → 사유 창 → 확인 완료, 누른 사람 권한(직원 Slack ID + 그 기수 `attendance.monitor.manage`)
- 매일 08:00 기수별 요약(알림 켠 기수·전날 감시일만, 전날 확인 대기 수강생별 + 최근 7일 지난 미확인 건수, 버튼 없이 화면 링크, 항상 조교 + 매니저 태그)
#### AT-13c. 판정 보완·수강생 DM (T60·T61·T62, PR 넷: AT-13c-1 판정 보완 → AT-13c-1b 재입실 기준 → AT-13c-2a 즉시 DM → AT-13c-2b 처리 결과·정정 DM) ✅
##### AT-13c-1. 판정 보완 ✅ (#339)
- 지각 경계 분 단위(시작 + 유예 + 1분부터), 1회 휴식 초과는 그달 첫 번째도 확인 필요(경고 유지·취소), 새 유형 중도 퇴실·ZEP 퇴실 제한 초과·훈련 참여 시간 절반 미만, 재입실은 참고
- 제한 안 재입실은 자동 휴식, 제한 초과는 휴식 처리 · 휴식 + 경고 · 휴식에 넣지 않음(돌아온 뒤), 경고 순번 다시 매기기·`warning_canceled`, 조기 퇴실은 ZEP 퇴실 뒤 미복귀일 때만이고 같은 구간 제한 초과는 자동 확인('조기 퇴실로 이어짐')
- 확인 API `break_treatment`·`warning`(`counted_as_break` 대신), Slack 버튼 유형별, 마이그레이션 65
##### AT-13c-1b. 재입실 기준 (T62 ①②) ✅ (#340)
- ZEP 퇴실 구간은 재입실 뒤 처음 카메라를 켤 때 끝남(현재 상태 `away_since`·`away_message_*`, 마이그레이션 66), 재입실 뒤 카메라 OFF는 따로 휴식이 아님, 카메라를 켜기 전 다시 나가도 같은 구간, 재입실했어도 종료까지 카메라를 켜지 않으면 조기 퇴실
##### AT-13c-2a. 수강생 즉시 DM (T62 ③~⑦) ✅ (#341)
- 설정 `student_dm_enabled`(`notify_discord`·`dm_messages` 없앰), 발송 큐 DM 종류, 고정 문구, 미입실(경계 분 + 5분 안)·지각·휴식 복귀·1회 초과 첫 번째/두 번째부터·하루 초과·참여 시간 절반 미만(근거 목록)·조퇴/결석 예정·중도 퇴실, 그날 안·처리된 히스토리 제외, 실패는 기록만, 시험 DM 10종, `external_setup.md` §9 정리
##### AT-13c-2b. 처리 결과·정정 DM (T60 ⑧~⑪·T63, PR 둘) ✅
- **AT-13c-2b-1 처리 결과 DM** — ✅ (#342): 'ZEP 퇴실 제한 초과' 휴식 처리(10번)·휴식 + 경고(A-4), 경고 취소(A-3, 휴식 + 경고에서 경고가 빠질 때 포함), 정정 불필요(A-5, '예정' DM을 받은 히스토리만·처음 확인 때 한 번), 다시 고를 때마다, 처리한 그날 안, 보낸 문구 기록, 시험 DM에 4종
- **AT-13c-2b-2 정정 DM** — ✅ (#343): 만들 때(A-6~A-14 공통 형식, 근거 여럿이면 한 통)·요청 출결이 바뀐 수정(A-15)·취소(A-16), 처리한 그날 안, 시험 DM에 정정 문구

### AT-14. 현황·히스토리 조회·운영 경고·전환 절차
> T64: 미리 한꺼번에 만들지 않고 그 API를 쓰는 화면 PR(`attendance_frontend.md` FA-2~FA-6) 바로 앞에 백엔드 PR로 하나씩 끼운다. 아래는 T53 이전에 쓴 목록이라 세부는 그 화면 PR을 시작할 때 다시 정한다.
#### AT-14a. 출결 설정 화면 보완 (T65, FA-1 앞) ✅ (#346)
- 설정 조회 응답 `day_guide`(하루 기준 시각)·`channel_suggestions`(추천 채널 이름), `POST …/attendance/settings/preview` 고친 값의 하루 기준 시각(저장 안 함)
#### AT-14b. 설정 › 외부 연결 (T66, FA-2 앞) ✅ (#348)
- 새 테이블 `integration_statuses`(연결마다 마지막 성공·실패, 마이그레이션 68), 클라이언트 6종(Slack·Discord·HRD·Google·Airtable·공공데이터포털)이 연결 문제만 실패로 보고, 작업 진입점이 '무엇을 하다가'를 붙임, API·워커가 모아 백그라운드 저장(성공은 1분에 한 번)
- 연결 점검 6종(가벼운 읽기 호출, 1분 재사용), `GET /admin/integrations`·`POST /admin/integrations/check` 최고 관리자만
#### AT-14c. 실시간 현황 (T69, FA-3 앞) ✅ (#352)
- `GET /admin/cohorts/{id}/attendance/live`(`attendance.monitor.read`): 오늘 일정(감시일·사유·지금 구간·기준 시각·마지막 ZEP 로그·HRD 조회 시각), 저장된 값만 본 연동 경고, 요약, 수강 중 수강생의 구간별 현재 상태·ZEP·카메라·HRD 입실/퇴실·ZEP 입실 완료·오늘 휴식·특이사항
- 도메인 `live_status.py`(구간·현재 상태·휴식 분), 조회 `TortoiseLiveStatusStore`(기수 하나를 쿼리 몇 번으로)
#### AT-14d. 수강생 출결 상세·히스토리 처리 개편 (T70, FA-4 앞) ✅ (#354)
- Slack 처리 버튼·사유 창·`POST /integrations/slack/interactions` 삭제, 즉시 알림 [상세 보기 ↗]·아침 요약 [확인 필요 보기 ↗] 링크
- 히스토리 처리 `action` NO_ACTION·BREAK(+ `warning`)·CANCEL_WARNING, 결과 '휴식으로 처리'·'경고 취소' 추가(마이그레이션 69), 단건·처리 응답에 감사 로그 처리 이력 `process`
- 출결 정정 취소 API·A-16 DM 삭제, 정정 만들기·고치기는 과정 운영매니저·최고 관리자만
- `GET …/attendance/students/{id}?month=`(연결 정보·달력·요약·`viewer`), `GET …/attendance/students/{id}/days/{date}`(기준 시각·HRD·ZEP·휴식·하루 흐름 구간·휴식 기록)
- 보완(T72, 구현 기록 209): 실시간 현황은 HRD 값을 아는 수강생의 HRD 입실이 없으면 수업 중 'HRD 미입실', 종료 뒤 '결석'
- 보완(T71, 구현 기록 208): 정정 요청 출결은 코드 여러 개 `requested_codes`(출석·결석은 혼자만, HRD 코드가 그중 하나면 반영됨), 요청 시각·메모 칸 삭제(마이그레이션 70)

- `GET …/attendance/status`: 수강생별 종합 상태·HRD QR 상태와 시각·ZEP 상태·카메라·진행 중 휴식 경과·오늘 휴식 누계/총량·이달 경고·미처리 확인 항목 수, 요약
- `GET …/attendance/days?from=&to=&student_id=`: 출결 히스토리(최종 출결·HRD·사유), `GET …/attendance/breaks?date=&student_id=`: 휴식 히스토리
- `GET …/attendance/operations`: 운영 경고(ZEP 수신 없음, HRD 조회 실패·키 없음, HRD 미연결 수강생, 담당·채널 없음, 발송 문제, 작업 지연)
- `attendance.cleanup`, `docs/operations/attendance_cutover.md`
- 테스트: 담당 범위, 경고 조건

---

### AT-15. 출결 재설계 (T80~T83, 계획 `attendance_redesign.md`)
공식 출결은 HRD 그대로, ZEP는 휴식·불참 계산과 알림 근거. AT-9~AT-14의 판정·처리·정정 규칙을 대체한다.
- **R-1 기능 걷어내기**: 출결 정정 기록(테이블·API·반영 비교·정정 DM), 히스토리 확인 처리(`/check`·확인 상태·처리 결과 DM), 08:00 아침 요약, 퇴실 마감·ZEP 미입실 유예·지각 유예 설정 삭제(마이그레이션)
- **R-2 판정**: 휴식 통합(퇴장·카메라 OFF)·구간(정상 입실 마감·QR 입실 중 늦은 때 ~ 종료, 점심 제외)·1일 제한(소정 × 10분, 지각은 남은 시간)·불참·결석 처리 대상·24시간 상태, 히스토리 유형 재편(마이그레이션, 기존 기록 삭제)
- **R-3 즉시 알림**: 새 DM·Slack 문구, 입실 점검 두 번(마감 − 5분 HRD, 마감 + 1분 ZEP), 1회 초과 Slack 버튼([제재 없음]·[경고 처리], 그달 안)·경고 확정·외출 예정, 1일 초과, 복귀 3종, 결석 대상, 종류별 스위치
- **R-4 요약**: 종료 1분 뒤 특이사항 정리, 다음 날 09:00 미퇴실 DM·공유
- **R-5 설정·조회**: 설정 preview·이전 기수 복사, 실시간 현황·수강생 상세 보완, 날짜 메모 CRUD

## 6. 선행 준비물 (외부)
- [x] **HRD-Net 인증키** → `apps/backend/.env`의 `HRD_API_KEY` (사용자가 넣는다, 문서·커밋 금지), 당일 반영 시점 확인 (AT-7b: 입실·퇴실 시각은 당일 반영, 코드는 퇴실 전 `02`)
- [ ] Slack 앱(개발용·운영용), Event Subscriptions·Interactivity, 채널에 봇 초대 (AT-10)
- [ ] Discord 봇(T10 공유), 기수 서버 초대 (AT-13)
- [ ] 수강생 ZEP 닉네임 안내(`과정코드_기수(2자리)_이름`, T33)
- [ ] 전환 일정(기존 Firebase 중지 시점)

## 7. 리스크
- **HRD 당일 반영이 늦으면** 실시간 현황의 QR 상태가 비어 입실 완료를 판단할 수 없다 → AT-7b 확인(2026-12-15): 입실·퇴실 시각은 당일 조회에 나온다. 다만 당일 출결 코드는 퇴실 전까지 `02`(결석)라 그대로 믿지 않는다
- HRD 호출 제한·장애 → 5분 주기·지수 대기, 운영 경고
- HRD 훈련생 ID가 Airtable `고유 ID`에 없거나 틀림 → 명단 동기화 매핑 실패로 보여 주고 Airtable에서 고침(T50)
- Slack 재시도(최대 5분)를 넘긴 ZEP 메시지는 다시 받을 수 없다 → 운영 경고, 상태를 모르면 판정 보류
- 순서 뒤바뀜 → 수강생 잠금 + 이른 것 버림

## 8. 진행 체크리스트
- [x] AT-1 출결 모델·마이그레이션·권한 코드 (#229, 구현 기록 backend/130)
- [x] AT-2 Slack·Discord 어댑터와 연결 상태 (#230, 구현 기록 backend/131)
- [x] AT-3a 테이블 정리·감시 설정·시작/중지·알림 담당·과정 알림 채널 (#313, 구현 기록 backend/173)
- [x] AT-3b 변경 이력·설정 점검 (#314)
- [x] AT-3c Slack 채널 만들기 (#316)
- [x] AT-4a 수강생 연결 목록·수정 (#317)
- [x] AT-4b 디스코드 서버 멤버·시험 DM (#318)
- [x] AT-4c ZEP 닉네임 자동 채우기 (#319)
- [x] AT-5a 파서·닉네임 조회·감시 구간 (#320, 구현 기록 179)
- [x] AT-5b 상태 전이·판정 (#321, 구현 기록 180 — AT-9에서 다시 만듦, T35)
- [x] AT-6 설정 칸 정리·시각 계산 (#323, 구현 기록 181)
- [x] AT-7a 생년월일·HRD 훈련생 ID 칸 (#324, 구현 기록 182)
- [x] AT-7b HRD 클라이언트·수강생 연결 (#325, 구현 기록 183 — 연결은 AT-7c에서 바꿈, T50)
- [x] AT-7c HRD 훈련생 ID를 Airtable `고유 ID`로 (#328, 구현 기록 186)
- [x] AT-8a 기록 테이블 3개 (#326, 구현 기록 184)
- [x] AT-8b HRD 조회 작업 (#327, 구현 기록 185)
- [x] AT-9 판정 도메인 다시 만들기 (#329, 구현 기록 187)
- [x] AT-10 ZEP 수신 연결 🔒 (#330, 구현 기록 188 — 실제 Slack 수신 확인은 개발용 앱·터널 준비 뒤)
- [x] AT-10b 감시 켜기 삭제·수신 때 감시 조건 확인 (#331, 구현 기록 189)
- [x] AT-10c 기록 테이블 재구성 (#332, 구현 기록 190)
- [x] AT-11 1분 작업 (#333, 구현 기록 191)
- [x] AT-12 히스토리 확인·출결 정정 기록 — [x] AT-12a 히스토리 확인 (#334, 구현 기록 192) · [x] AT-12b 출결 정정 기록 (#335, 구현 기록 193, T57)
- [x] AT-13 알림 — [x] AT-13a 발송 큐·Slack 즉시 알림 (#336) · [x] AT-13b Slack 버튼·아침 요약 ([x] b-1 버튼 #337 · [x] b-2 요약 #338) · [x] AT-13c 판정 보완·수강생 DM ([x] c-1 판정 보완 #339 · [x] c-1b 재입실 기준 #340 · [x] c-2a 즉시 DM #341 · [x] c-2b 처리 결과·정정 DM ([x] b-1 처리 결과 #342 · [x] b-2 정정 #343))
- [ ] AT-14 현황·히스토리 조회·운영 경고·전환 절차 — [x] AT-14a 설정 화면 보완 (#346, 구현 기록 202) · [x] AT-14b 외부 연결 (#348, 구현 기록 203) · [x] AT-14c 실시간 현황 (#352, 구현 기록 206) · [x] AT-14d 수강생 출결 상세·처리 개편 (#354, 구현 기록 207)
- [ ] AT-15 출결 재설계 (T80~T83) — [x] R-1 기능 걷어내기 (#366) · [x] R-2 판정 (#367) · [x] R-3 즉시 알림([x] R-3a 자동 DM·Slack·종류별 스위치 (#368) · [x] R-3b 버튼·경고 확정·외출 (#369)) · [x] R-4 요약 (#370) · [x] R-5 설정·조회([x] R-5a 설정 (#371) · [x] R-5b 조회·메모 (#372) · [x] R-5c 알림 미리보기·시험 발송 (#373) · [ ] R-5d 실시간 현황 두 상태)

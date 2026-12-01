# 129. 기수 운영시간 폐지, 금지 시간대를 날 종류별로 (A131·F114)

- 상태: 완료
- 관련 PR: #225
- 관련 결정: `docs/decisions.md` A131, F114 (A34·A37 변경)
- 이전 기록: [128. 기본 지급 시간 설정 폐기 (A130)](128_remove_default_grant.md)

## 배경
금지 시간대가 평일에만 적용되고, 신청 가능 시간은 따로 기수 운영시간(평일·주말/공휴일)으로 정했다. 사용자가 운영시간을 없애고, 야간(00~10시)·정규 강의·기수 일정을 모두 금지 시간대로 빼도록 하자고 했다. 금지 시간대는 기간 안에서 매일·평일·주말/공휴일 중 하나에 적용한다. 설정 화면도 금지 시간대를 기본 규칙 아래로 옮겨 잘 보이게 했다. API가 바뀌어 화면도 같은 PR에 넣었다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/domain/settings.py` | 운영시간(`OperatingHours`) 삭제, `BlockDays`(EVERYDAY·WEEKDAY·WEEKEND_HOLIDAY), 금지 시간대는 분(`start_minute`·`end_minute`, 30분 단위, 1440 = 24:00)·적용 날, 겹침 판정 삭제, `minute_of`·`minute_label` |
| `mentoring/domain/availability.py` | 하루 24시간에서 적용 날이 맞는 금지 시간대를 뺀다(평일 = 영업일) |
| `mentoring/application/settings_service.py` | 겹침 거부 삭제 |
| `mentoring/infrastructure/models/settings.py`, `repositories.py` | 설정의 운영시간 칸 삭제, 금지 시간대 칸 |
| `migrations/models/42_…_block_days_no_hours.py` | 금지 시간대: 겹침 EXCLUDE·시각 CHECK 삭제, 기존 TIME을 분으로 바꿔 `days='WEEKDAY'`로(예전과 같은 동작), 분·적용 날 CHECK. 설정의 운영시간 칸·CHECK 삭제. 되돌리면 운영시간은 기본값, 24:00은 23:59로 |
| `mentoring/presentation/settings_router.py` | 설정 응답에서 `weekday_hours`·`weekend_hours` 삭제, 금지 시간대 `start_time`·`end_time`은 "HH:MM"(24:00까지)·`days` 필수, `weekdays_only` 삭제 |
| `docs/database_schema_v2.dbml` | 칸·CHECK |
| 프론트 `features/admin-mentoring/*` | 설정의 운영시간 카드와 요약 줄 삭제. 금지 시간대를 기본 규칙 아래 넓은 카드로(줄마다 적용 날 배지·시간·0~24시 막대·기간·사유, 머리에 [금지 시간대 추가]). '한눈에 보기'에 금지 시간대 개수·목록. 패널에 적용 날 세그먼트, 끝 24:00, 새 금지 시간대는 기수 기간으로 미리 채움 |
| 프론트 `features/admin-academy/*` | 기수 패널의 평일·주말 운영시간 줄 삭제 |
| 테스트 | 백엔드: 가능 시간(하루 전체·자정 넘어 합침·적용 날·기간·겹침·24:00), 금지 시간대 검증·적용 날, DB 제약, API(적용 날·24:00·겹침 허용·운영시간 없음), 기존 신청 테스트는 금지 시간대로 10~19시만 열어 같은 조건. 프론트: 설정 저장 본문, 금지 시간대 추가(기수 기간·주말·공휴일·22:00~24:00)·지우기 |

## 주요 결정
- A131·F114. 화면 확인 중 금지 시간대 카드를 기본 규칙 아래로 옮기고 한눈에 보기에 넣었다.

## 발견한 문제와 해결
- 마이그레이션 규칙(데이터를 옮기지 않음)과 달리 기존 금지 시간대의 TIME을 분으로 바꾸는 UPDATE를 넣었다. 형식만 바꾸고 동작(평일)은 그대로라 개발 데이터를 지키려고 그렇게 했다.

## 검증
- 백엔드: ruff, mypy(src·tests), lint-imports, pytest 995개 통과. DBML 파서 통과. 마이그레이션 upgrade → migrate(변경 없음) → downgrade -v 42 → upgrade(개발 DB 금지 시간대 3개 보존).
- 프론트: lint, format:check, typecheck, vitest 481개(UTC·Asia/Seoul), build, E2E 60개 통과. 멘토링 설정 1440 라이트·다크 화면 확인. CI 통과.
- 사용자가 로컬에서 확인 후 병합.

## 남은 작업
- 운영진 Figma 마무리.

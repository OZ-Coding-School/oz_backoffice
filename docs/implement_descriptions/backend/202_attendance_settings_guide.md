# 202. 출결 설정 화면 보완: 하루 기준 시각·추천 채널 이름 (AT-14a)

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 관련 결정: `docs/decisions.md` **T65** (T64 ①, T27·T36·T39·T45)
- 계획: `docs/implement_plans/attendance_backend.md` AT-14a, `attendance_frontend.md` FA-1
- 이전 기록: [201](201_attendance_dm_correction.md)

## 배경
출결 화면은 Figma 초안을 먼저 확정하고 그 화면에 필요한 API를 백엔드 PR로 먼저 넣는다(F168, T64). FA-1 출결 설정 화면의 '하루 흐름'은 설정으로 계산한 기준 시각을 보여 주고, 저장 전에 값을 고칠 때도 바로 바뀌어야 한다. 계산 규칙(지각 처리 마감·1일 휴식 제한 등)은 백엔드 `DaySchedule`에만 있어 화면이 같은 규칙을 다시 만들지 않도록 백엔드가 계산해 준다. 채널 고르기의 '추천' 이름도 이름 규칙이 있는 백엔드가 준다.

## 구현 내용
- **하루 기준 시각** `domain/schedule.py` `DayGuide.of(settings)`: 감시 시작·ZEP 입실 지연 시작·지각 시작·지각 처리 마감·정상 퇴실 시작·퇴실 마감(자정부터 분, 24:00까지)과 소정훈련시간·1일 휴식 제한(정상 입실 기준). `DaySchedule`을 계산용 날짜 하나로 만들어 그대로 쓴다.
- **채널 이름 규칙** `domain/channel_names.py`로 옮김(채널 만들기와 추천 이름이 함께 씀).
- **서비스** `AttendanceSettingsService`: 조회 결과에 추천 이름(과정 코드가 없으면 null), `preview(cohort_id, values)`는 저장된 설정(없으면 기본값)에 고친 값을 얹어 같은 검증 후 계산만 한다.
- **API** `presentation/settings_router.py`
  - `GET …/attendance/settings` 응답에 `day_guide`(시각은 "HH:MM")·`channel_suggestions`(`zep_log`·`bootcamp_alert`).
  - `POST /admin/cohorts/{cohort_id}/attendance/settings/preview`: 저장 요청과 같은 칸(revision 제외) → `day_guide`와 같은 모양. 조회 권한(`attendance.settings.read`), 잘못된 값은 422 `invalid_attendance_settings`.
- 마이그레이션 없음. 프론트엔드 `openapi.json`·`schema.gen.ts` 다시 생성.

## 주요 결정 (사용자)
- 계산은 백엔드 미리 계산 API(화면은 입력이 멈추면 호출), 추천 채널 이름은 조회 응답에, '오늘 감시일' 배지는 없앰, '하루 휴식 총량' → '1일 휴식 제한'(T65).
- 채널 고르기는 봇이 들어간 채널만 검색 + 추천을 맨 위(화면에서 `is_member`로 거름).

## 검증
- 단위: 기본값 하루 기준 시각(09:00·10:11·14:55·18:40·19:50, 470분·80분), 점심 직전에 딱 맞는 지각 처리 마감 당김, 0시·24:00 경계.
- API: 조회 응답 계산값·추천 이름, 미리 계산(저장 안 됨), 잘못된 값 422, 권한(401·200·다른 기수 403).

## 남은 작업
- FA-1 출결 설정 화면.

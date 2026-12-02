# 130. 출결 모델·마이그레이션·권한 코드 (AT-1)

- 상태: 완료
- 관련 PR: #229
- 관련 결정: `docs/decisions.md` T3·T4·T9·T13·T14
- 계획: `docs/implement_plans/attendance_backend.md` AT-1
- 이전 기록: [129. 기수 운영시간 폐지, 금지 시간대를 날 종류별로 (A131·F114)](129_block_days_no_hours.md)

## 배경
Auto_monitor(ZEP 출결 감시) 이전의 첫 PR. 새 `attendance` 컨텍스트와 테이블, 기존 테이블에 필요한 칸, 출결 권한 코드를 만든다. 기존 기능 동작은 바꾸지 않고(T13) 기존 스키마를 최대한 쓴다(T14).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/attendance/domain/enums.py` | 운영 상태·Discord 방식·발송 종류·채널·상태 enum, 원본 기본값(평일 10:00~18:50, 점심 11:50~12:50, 카메라 ON 확인 3분, 기준 20분 고정, Discord 재발송 60분·안내 문구), 제한(채널 5·제외 닉네임 300), 매니저 직위 이름 '운영 매니저'(T4) |
| `contexts/attendance/infrastructure/models/` | 새 테이블 5개: `attendance_settings`(채널·휴강일·제외 닉네임은 배열 칸, 시각은 분), `attendance_inbox_events`, `attendance_cohort_states`(이력 복구 진행은 `history` JSONB), `attendance_daily_reports`, `attendance_deliveries`(상태 이력은 `transitions` JSONB) |
| `academy/infrastructure/models.py` | `students`에 `zep_nickname`·`discord_user_id`(기수 안에서 유일)·`attendance_paused_from`·`attendance_paused_until`·`attendance_pause_reason` (T3) |
| `organization/infrastructure/models.py` | `employees.slack_member_id`(UNIQUE, NULL 허용) (T4) |
| `migrations/models/43_…_attendance_models.py` | 위 테이블·칸 + raw SQL: enum 값·배열 길이·수업/점심 시각·요일·분·revision CHECK, 일시 제외 기간 CHECK, 채널 배열 GIN 인덱스(웹훅 라우팅) |
| `core/database.py`, `pyproject.toml` | 모델 모듈 등록, import-linter 계약에 attendance 추가(다른 컨텍스트가 attendance 내부를 import하지 않음) |
| `access/domain/catalog.py` | 권한 8개(`attendance.monitor·settings·roster·delivery` × 조회·관리, 모두 기수 담당 범위, area '출결 감시'), 개발 시드 묶음: 조교는 현황·연결·발송 관리 + 설정 조회, 운영 매니저·러닝 코치·팀리드는 8개 전부 |
| `docs/database_schema_v2.dbml` | 출결 감시 절, `students`·`employees` 칸, enum 5개 |

## 주요 결정
- T13·T14: 새 칸은 모두 NULL 허용이라 기존 데이터에 영향이 없다. 수강생·직원 저장(`save`·`save_many`)은 기존 필드 목록만 써서 새 칸을 덮어쓰지 않는다(테스트로 확인).
- 개발 시드 권한 묶음 (사용자 결정): 조교는 운영, 매니저 이상은 전부.
- 알림 담당 계산 함수는 쓰는 곳(AT-3)으로 옮겼다 (사용자 결정).
- 설정·엔진 상태 행은 멘토링 설정과 같이 `id` + 기수 1:1 칸으로 둔다(기존 모델 패턴). 수집 대기 이벤트·엔진 상태는 기수 삭제 때 함께 지우고(CASCADE), 설정·집계·발송은 RESTRICT.

## 발견한 문제와 해결
- 권한 개수를 고정으로 검사하던 기존 테스트 2개(`test_catalog.py`, `test_position_permissions.py`)의 기대값을 43 → 51로 바꿨다. 기존 권한의 검사는 그대로 두고 출결 권한 검사를 더했다.
- 개발 DB에서 `seed-dev-org`를 실행했더니 부서 이름이 바뀌어 있어(B2G교육운영본부) 빈 부서·팀('교육운영본부 › 교육 1팀')이 새로 만들어졌다. 방금 만든 빈 행 두 개를 지워 원래대로 돌렸다. 기존 직위에는 이미 권한이 있어 시드가 출결 권한을 넣지 않는다.

## 검증
- ruff, mypy(src·tests), lint-imports(11 계약), pytest 1026개 통과(통합 포함). 새 통합 테스트 `tests/integration/attendance/test_attendance_models.py`.
- 마이그레이션 왕복: upgrade → migrate "No changes detected" → downgrade -v 43 → upgrade.
- DBML `@dbml/core` 검증(테이블 51개). OpenAPI 변경 없음. CI 통과 후 병합(백엔드 PR).

## 남은 작업
- AT-2 Slack·Discord 어댑터와 연결 상태.

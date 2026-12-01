# 128. 기본 지급 시간 설정 폐기 (A130)

- 상태: 완료
- 관련 PR: #224
- 관련 결정: `docs/decisions.md` A130 (A126 폐기, A34·A40 변경)
- 이전 기록: [127. 채팅 안내에 예약 요약 (BE-8d, A128 보완)](127_chat_notice_summary.md)

## 배경
기본 지급 시간 자동 지급(A126)을 하기로 했다가, 사용자가 자동 지급과 기본 지급 시간 설정을 모두 없애고 시간은 항상 운영진이 정해 지급하기로 했다. 지급 API의 시간을 비우면 기본값을 쓰던 동작도 없앤다. API 칸이 없어지면 프론트 타입이 바뀌어 화면도 같은 PR에서 고쳤다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/domain/settings.py` | 설정에서 기본 지급 시간 칸·규칙 삭제 |
| `mentoring/infrastructure/models/settings.py`, `repositories.py` | 칸 삭제 |
| `migrations/models/41_…_drop_default_grant.py` | `default_1on1_minutes`·`default_team_minutes` 삭제(그 CHECK도 함께). 되돌리면 0으로 다시 만들고 CHECK를 건다 |
| `mentoring/application/balance_service.py`, `presentation/balance_router.py` | 지급 `minutes` 필수, 기본값 조회(`_default_minutes`) 삭제 → 설정이 없어도 지급 가능 |
| `mentoring/presentation/settings_router.py` | 설정 요청·응답에서 칸 삭제 |
| `docs/database_schema_v2.dbml` | 칸·CHECK 삭제 |
| 프론트 `features/admin-mentoring/*` | 멘토링 설정의 '기본 지급 시간' 줄·'한눈에 보기' 줄 삭제, 지급 패널 시간 필수(1시간 이상)·안내 문구, 계좌 탭·팀·1:1 목록의 기본값 전달 삭제, 생성 타입 |
| 테스트 | 백엔드: 설정 규칙·DB 제약에서 기본 지급 케이스 삭제, 지급은 시간 필수(422)·설정 없이 지급. 프론트: 설정 저장, 1:1·팀 지급(시간 필수 → 입력 후 지급), E2E 팀 지급 |

## 주요 결정
- A130.

## 발견한 문제와 해결
- 없음.

## 검증
- 백엔드: ruff, mypy(src·tests), lint-imports, pytest 995개 통과. DBML 파서 통과. 마이그레이션 upgrade → migrate(변경 없음) → downgrade -v 41 → upgrade.
- 프론트: lint, format:check, typecheck, vitest 481개(UTC·Asia/Seoul), build, E2E 60개 통과. CI 통과.
- 사용자가 로컬에서 확인 후 병합.

## 남은 작업
- 금지 시간대 수정(사용자 검토 후).

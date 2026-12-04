# 158. 역할부여 작업 실행 허용 누락 수정

- 상태: PR 진행 중
- 관련 PR: #PR
- 관련 결정: `docs/decisions.md` G15(실행 동시성), G21·G22(역할부여 실행기 DB-11)
- 계획: `docs/implement_plans/discord_frontend.md` FD-4c 확인 중 발견
- 이전 기록: [149. 기수 서버 역할부여 실행기 (DB-11a)](149_discord_role_automation.md), [150. 수료생 서버 역할부여 (DB-11b)](150_discord_alumni_role_automation.md)

## 배경
FD-4c(대상 기수 관리·수동 실행) 화면을 개발 서버에서 확인하다가, 역할부여 작업의 수동 실행이 `task_type_not_supported`(아직 실행할 수 없는 작업 종류)로 막히는 것을 발견했다. DB-11a·11b에서 워커(`app.workers.tasks.discord`)에 기수 서버·수료생 서버 역할부여 실행기를 연결했지만, 실행할 수 있는 종류 목록 `RUNNABLE`(`executions.py`)에는 예약 메시지만 남아 있었다. 이 목록은 수동 실행 요청 검사(API)와 정기 실행 회차 만들기(스케줄러) 모두에 쓰여, 역할부여 작업은 수동으로도 정기로도 실행되지 않았다. 테스트는 각자 실행 가능 목록을 따로 넣어서 이 누락을 잡지 못했다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/discord/application/executions.py` | `RUNNABLE`에 (역할부여, 기수 서버)·(역할부여, 수료생 서버) 추가, 워커의 실행기 목록과 같아야 한다는 주석 |
| `tests/unit/discord/test_runnable.py` | 실행기가 있는 세 종류가 모두 `RUNNABLE`에 있는지 확인하는 회귀 테스트 |

## 주요 결정
- 없음 (DB-11 계획대로 역할부여를 실행 가능 종류에 더한다. 기존 코드 주석 "역할부여는 DB-11에서 더한다"의 누락).

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1360) 통과.

## 남은 작업
- 운영 전환(`docs/operations/discord_cutover.md`)에서 역할부여 작업은 끈 채 등록 → dry run 확인 → 켜기 순서를 그대로 따른다(이번 수정으로 dry run이 가능해짐).

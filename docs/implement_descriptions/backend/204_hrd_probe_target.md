# 204. HRD-Net 연결 점검: 회차가 없는 기수는 건너뛰기

- 상태: PR 진행 중
- 관련 PR: (작성 후 기록)
- 관련 결정: `docs/decisions.md` **T67** (T66 ⑥ 보완)
- 이전 기록: [203](203_integration_status.md)

## 배경
설정 › 외부 연결 화면(FA-2)에서 HRD-Net이 '오류 · 조회 실패'로 보였다. 로그에는 HRD 호출이 302 → 200으로 정상 응답했는데, 점검 대상인 진행 중 기수 중 가장 최근에 시작한 기수(개발 DB의 1인창업 8기, HRD 회차 8)에 대해 HRD가 `returnJSON`으로 `["해당 회차는 존재하지 않습니다."]`를 보냈다. 클라이언트는 이를 형식 오류(`HrdUnavailableError`)로 보아 점검이 실패했다. 같은 때 다른 진행 중 기수(BX 4기·UD 2기·헬스케어 8기·게임개발 9기 등)는 정상 조회됐다.

## 구현 내용
- `integrations/hrd/client.py`: `returnJSON`이 문자열 배열(안내 문구)이면 `HrdCourseNotFoundError`(`HrdUnavailableError`의 하위 예외, 코드 `hrd_course_not_found`)를 던진다. 하위 예외라 출결 조회 작업 등 기존 처리(503)는 그대로다.
- `composition/integration_probes.py`: `_hrd_target()` → `_hrd_targets()`(진행 중 기수 전부, 최근 시작 순). `HrdProbe.check`가 차례로 조회해 처음 성공한 기수를 확인한 기수로 보여 주고, 회차 없음이면 다음 기수로 넘어간다. 그 밖의 조회 실패는 바로 `request_failed`, 모두 회차 없음이면 `warning`·`course_not_found`.
- `tests/conftest.py`: 테스트 설정에 `hrd_driver="console"`·`hrd_api_key=""`를 고정했다. 로컬 `.env`의 `HRD_DRIVER=http`가 compose 환경 변수로 들어와 HRD 테스트 3개가 실제 드라이버로 돌던 문제(CI에는 영향 없음).

## 주요 결정 (사용자)
- 점검할 때 진행 중인 과정의 최근 기수를 쓰고, 회차가 없으면 다음 기수로(T67).

## 발견한 문제와 해결
- 공공데이터포털(특일 정보) 점검 실패는 코드 문제가 아니다. `apis.data.go.kr`·`www.data.go.kr`이 컨테이너와 호스트 모두에서 연결 시간 초과(ConnectTimeout)였고 DNS·다른 사이트는 정상이었다. 화면의 '오류 · 응답 없음'이 맞다.
- 개발 DB의 1인창업 8기는 HRD 회차 8이 HRD에 없다. HRD 연결 정보(회차 번호)를 확인해야 출결 HRD 조회도 된다.

## 검증
- 단위: 안내 문구 배열 → `HrdCourseNotFoundError`(503 하위 예외).
- 통합(respx): 최근 기수가 회차 없음이면 다음 기수로 넘어가 연결됨·확인한 기수, 5xx면 첫 기수에서 바로 오류, 모두 회차 없음이면 `course_not_found`, 진행 중 기수가 없으면 `no_target`.
- 개발 서버에서 실제 HRD로 점검: 연결됨.
- 전체: ruff·mypy·mypy tests·lint-imports·pytest 2009 통과.

## 남은 작업
- 프론트엔드 사유 문구 `course_not_found`는 FA-2 화면 PR(#349)에 추가한다.

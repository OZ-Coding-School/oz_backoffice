# 203. 설정 › 외부 연결: 연결 상태·최근 성공/실패 (AT-14b)

- 상태: PR 진행 중
- 관련 PR: (PR 번호 기록 예정)
- 관련 결정: `docs/decisions.md` **T66** (T5·T64 ①)
- 계획: `docs/implement_plans/attendance_backend.md` AT-14b, `attendance_frontend.md` FA-2
- 이전 기록: [202](202_attendance_settings_guide.md)

## 배경
FA-2 '외부 연결' 화면(Figma 2차 초안 확정)은 앱이 쓰는 외부 연결 6개의 상태와 최근 성공·실패를 한곳에서 보여 준다. 지금은 Airtable 명단 동기화·Discord 실행·출결 발송처럼 일부만 작업 기록에 실패가 남고, HRD-Net·공휴일·Gmail·Meet은 로그에만 남는다. 연결별로 마지막 성공·실패를 남기고, 화면을 열 때 연결마다 가벼운 읽기 호출로 상태를 확인한다.

## 구현 내용
- **보고 기반** `core/integration_status.py`: `report_success`·`report_failure`(받는 쪽이 없으면 아무것도 안 함), 작업 설명 `integration_activity(...)`·작업용 데코레이터 `with_activity(...)`, 연결 문제 판정 `http_failure`(401·403·429·5xx, Discord는 403 제외)·`exception_failure`(시간 초과·네트워크).
- **클라이언트 보고** (연결 문제만 실패)
  - Slack `call()`: `invalid_auth`·`token_revoked`·`ratelimited`·`network_error`·`timeout`·5xx 등만. 시간 초과를 `timeout`으로 나눔.
  - Discord `request()`: 401·429·5xx·네트워크(원래 예외 `DiscordApiError(status=0)` 그대로 올림). 경로는 숫자 ID를 `{id}`로.
  - HRD-Net·공공데이터포털(200 + `resultCode` 오류는 `result_NN`)·Airtable(`first_record_id` 추가).
  - Google `integrations/google/status.py`: `RefreshError` → `delegation_failed`, HTTP·gRPC 상태 코드, `ReportingApi`로 Meet·Workspace Events 호출을 감싸고 Drive·Gmail은 직접 보고.
- **작업 설명**: 출결 조회·재조회·발송, 디스코드 봇 작업·서버 템플릿 적용, Meet 공간·이벤트·구독·녹화 정리, 공휴일 동기화, 메일 보내기, 명단 동기화(`@with_activity`), Slack 이벤트 수신(`ZEP 로그 받음 · 출결`).
- **system 컨텍스트** `contexts/system/`
  - 테이블 `integration_statuses`(마이그레이션 68): 연결마다 한 행, `kind` CHECK 6종. 리포지토리는 `INSERT … ON CONFLICT … WHERE`로 더 나중 값만 남김(API·워커가 함께 씀).
  - `BufferedIntegrationRecorder`: 보고를 메모리에 연결별 마지막 것만 모으고 5초마다 저장. 실패는 바로, 성공은 연결마다 1분에 한 번. 저장 실패는 다음 차례에 다시. 앱 lifespan·워커 시작/종료에 끼움.
  - `IntegrationOverviewService`: 점검 6종을 동시에 실행(`연결 점검`), 1분 재사용·[다시 점검]은 새로. 예상 못한 예외는 `check_failed` 오류 상태.
  - 점검 `composition/integration_probes.py`: Slack `auth.test`(워크스페이스 일치), Discord 봇·서버 수, HRD 진행 중 기수 하나의 훈련생 목록, Google 위임 범위별 토큰(메일·Meet·Drive), Airtable 첫 레코드, 공공데이터포털 올해 조회 + 받은 해. console·fixed 드라이버는 시험 모드(운영 환경이면 미설정), 환경 변수는 빠진 이름만.
  - API `GET /admin/integrations`·`POST /admin/integrations/check`(최고 관리자만).
- import-linter: system 컨텍스트 계층 규칙과 '다른 컨텍스트는 system 내부를 import하지 않는다' 계약 추가.
- 프론트엔드 `openapi.json`·`schema.gen.ts` 다시 생성.

## 주요 결정 (사용자)
- 카드 6개, Google 로그인 OAuth·S3·SMS 제외, 최고 관리자만, 연결별 한 행 저장, 연결 문제만 실패, 바로 점검 + 기록(T66).

## 검증
- 단위: 보고(받는 쪽 없음·작업 설명·자르기·`with_activity`), 연결 문제 판정, 받는 쪽(연결별 마지막·실패 바로·성공 1분·저장 실패 재시도·종료 때 남은 것), 조회 서비스(순서·저장값·1분 재사용·다시 점검·예외), 클라이언트별 보고(Slack 대상 오류 제외·시간 초과, Discord 403 제외·네트워크, HRD·공공데이터포털 `result_30`·Airtable 422 제외, Google 코드·`ReportingApi`).
- 통합: 더 나중 값만 남는 upsert, `kind` CHECK.
- API: 401, 최고 관리자가 아닌 운영진 403, 응답 모양·1분 재사용·`/check`.
- 마이그레이션 68: upgrade → migrate "No changes detected" → downgrade -v 68 → upgrade.
- 개발 서버에서 최고 관리자로 실제 호출(Slack·Discord 연결됨, HRD 시험 모드, Google 메일 위임 성공).
- 전체: ruff·mypy·mypy tests·lint-imports(13 계약)·pytest 2004 통과.

## 남은 작업
- FA-2 설정 › 외부 연결 화면.

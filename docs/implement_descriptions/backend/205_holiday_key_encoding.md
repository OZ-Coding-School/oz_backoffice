# 205. 공공데이터포털 인코딩 키도 받기

- 상태: PR 진행 중
- 관련 PR: (작성 후 기록)
- 관련 결정: `docs/decisions.md` **T68** (A95·B16 보완)
- 이전 기록: [204](204_hrd_probe_target.md)

## 배경
설정 › 외부 연결 화면에서 공공데이터포털(특일 정보)이 처음에는 연결 시간 초과였다(사무실 망에서 data.go.kr 접속 불가). 핫스팟으로 바꾸자 403이 났다. 응답은 `SERVICE_KEY_IS_NOT_REGISTERED_ERROR`(등록되지 않은 서비스키)였다. `.env`의 `HOLIDAY_API_KEY`가 `%`가 든 **인코딩 키**였는데, httpx가 쿼리를 다시 인코딩해 `%`가 `%25`로 바뀐 것이 원인이다. 같은 키를 디코딩해 보내면 200 정상이었다.

## 구현 내용
- `integrations/data_go_kr/holidays.py`: `DataGoKrHolidayClient`가 키에 `%`가 있으면 `urllib.parse.unquote`로 디코딩해 둔다. 디코딩 키는 그대로 쓴다.
- `.env.example`·`docs/operations/external_setup.md`·`production_notes.md`: Decoding·Encoding 어느 키든 된다고 적었다.

## 주요 결정 (사용자)
- `.env`만 바꾸지 않고 코드가 두 키를 모두 받는다(T68).

## 검증
- 단위: 디코딩 키·인코딩 키 모두 같은 `serviceKey`로 한 번만 인코딩돼 나가고 `%25`가 없다.
- 개발 서버에서 실제 공공데이터포털로 점검: 연결됨.
- 전체: ruff·mypy·mypy tests·lint-imports·pytest 2011 통과.

## 남은 작업
- 없음.

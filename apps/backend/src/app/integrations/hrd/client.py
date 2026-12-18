"""HRD-Net 수강생 출결 API(`HRDPOA60_4.jsp`) 어댑터 (decisions T38·T46·T47).

- 수강생 출결 상태 정보: 과정 ID(`srchTrprId`)·회차(`srchTrprDegr`) → 훈련생 목록
  (훈련생 ID `trneeCstmrId`·이름·생년월일 `lifyeaMd`(YYYYMMDD)·상태).
- 수강생 월별 출결정보(`srchTorgId=student_detail`, `atendMo=YYYYMM`) → 날짜별 출결
  (코드 01 출석·02 결석·03 지각·04 외출·05 조퇴·99 중도탈락미출석, 휴가는 코드 없이 이름만,
  입실·퇴실 `HHMM`이고 `"0000"`이면 없음).
- 인증키는 쿼리 파라미터로 보낸다. 로그에 남지 않게 `app.core.logging`이 httpx 로그에서 가린다.
- 요청 주소는 실제 API 주소로 302를 보내므로 따라간다. 응답의 `returnJSON`은 JSON 문자열이다.
- 응답이 JSON이 아니거나 형식이 다르면 `HrdUnavailableError`(503). 과정·회차가 HRD에 없으면
  `returnJSON`이 안내 문구 배열(`["해당 회차는 존재하지 않습니다."]`)로 오며, 이때는 하위 예외
  `HrdCourseNotFoundError`로 구분한다(연결 점검이 다음 기수로 넘어간다).
"""

import json
import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from app.core.integration_status import exception_failure, report_failure, report_success
from app.shared.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)

URL = "https://hrd.work24.go.kr/jsp/HRDP/HRDPO00/HRDPOA60/HRDPOA60_4.jsp"
TIMEOUT = 15.0


class HrdUnavailableError(ServiceUnavailableError):
    default_code = "hrd_unavailable"


class HrdCourseNotFoundError(HrdUnavailableError):
    """HRD가 응답했지만 그 과정·회차가 없다 (`returnJSON`이 안내 문구 배열)."""

    default_code = "hrd_course_not_found"


def _failed() -> HrdUnavailableError:
    return HrdUnavailableError(
        "HRD-Net 출결 정보를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요."
    )


@dataclass(frozen=True, slots=True)
class HrdTrainee:
    trainee_id: str  # trneeCstmrId (숫자로 오지만 문자열로 다룬다)
    name: str
    birth_date: date | None
    status_name: str  # 훈련중·중도탈락·정상수료…


@dataclass(frozen=True, slots=True)
class HrdAttendance:
    trainee_id: str
    name: str
    day: date
    code: str | None  # 01~05·99, 휴가는 None
    status_name: str  # 출석·결석·지각·외출·조퇴·중도탈락미출석·휴가
    entry_minute: int | None  # 입실 QR (자정부터 분), "0000"·없음은 None
    exit_minute: int | None  # 퇴실 QR


def _ymd(value: Any) -> date | None:
    text = str(value or "").strip()
    if len(text) != 8 or not text.isdigit():
        return None
    try:
        return date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    except ValueError:
        return None


def parse_hhmm(value: Any) -> int | None:
    """`"0952"` → 592분. `"0000"`·빈 값·형식이 틀린 값은 None."""
    text = str(value or "").strip()
    if len(text) != 4 or not text.isdigit() or text == "0000":
        return None
    hour, minute = int(text[:2]), int(text[2:])
    if hour > 23 or minute > 59:
        return None
    return hour * 60 + minute


def _body(payload: Any) -> dict[str, Any]:
    """`returnJSON`은 JSON 문자열로 온다(객체로 와도 받는다)."""
    body = payload.get("returnJSON") if isinstance(payload, dict) else None
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            raise _failed() from None
    if isinstance(body, list) and body and all(isinstance(item, str) for item in body):
        raise HrdCourseNotFoundError(
            "HRD-Net에서 과정·회차를 찾지 못했습니다. HRD 과정 ID와 회차를 확인해 주세요."
        )
    if not isinstance(body, dict):
        raise _failed()
    return body


def _rows(body: dict[str, Any], key: str) -> list[dict[str, Any]]:
    rows = body.get(key) or []
    if not isinstance(rows, list):
        raise _failed()
    return [row for row in rows if isinstance(row, dict)]


def parse_trainees(payload: Any) -> list[HrdTrainee]:
    """수강생 출결 상태 정보 응답 → 훈련생. 훈련생 ID나 이름이 없는 행은 뺀다."""
    trainees = []
    for row in _rows(_body(payload), "trneList"):
        trainee_id = str(row.get("trneeCstmrId") or "").strip()
        name = str(row.get("trneeCstmrNm") or "").strip()
        if not trainee_id or not name:
            continue
        trainees.append(
            HrdTrainee(
                trainee_id=trainee_id,
                name=name,
                birth_date=_ymd(row.get("lifyeaMd")),
                status_name=str(row.get("trneeSttusNm") or "").strip(),
            )
        )
    return trainees


def parse_attendance(payload: Any) -> list[HrdAttendance]:
    """월별 출결정보 응답 → 날짜별 출결. 훈련생 ID나 날짜가 없는 행은 뺀다."""
    records = []
    for row in _rows(_body(payload), "atabList"):
        trainee_id = str(row.get("trneeCstmrId") or "").strip()
        day = _ymd(row.get("atendDe"))
        if not trainee_id or day is None:
            continue
        code = str(row.get("atendSttusCd") or "").strip() or None
        records.append(
            HrdAttendance(
                trainee_id=trainee_id,
                name=str(row.get("cstmrNm") or "").strip(),
                day=day,
                code=code,
                status_name=str(row.get("atendSttusNm") or "").strip(),
                entry_minute=parse_hhmm(row.get("lpsilTime")),
                exit_minute=parse_hhmm(row.get("levromTime")),
            )
        )
    return records


class HrdClient:
    def __init__(self, api_key: str, http: httpx.AsyncClient) -> None:
        self._key = api_key
        self._http = http

    async def trainees(self, course_id: str, degree: int) -> list[HrdTrainee]:
        return parse_trainees(await self._get(course_id, degree, {}))

    async def monthly_attendance(
        self, course_id: str, degree: int, year: int, month: int
    ) -> list[HrdAttendance]:
        extra = {"srchTorgId": "student_detail", "atendMo": f"{year:04d}{month:02d}"}
        return parse_attendance(await self._get(course_id, degree, extra))

    async def _get(self, course_id: str, degree: int, extra: dict[str, str]) -> Any:
        params = {
            "returnType": "JSON",
            "outType": "2",
            "authKey": self._key,
            "srchTrprId": course_id,
            "srchTrprDegr": str(degree),
            **extra,
        }
        try:
            # 이 주소는 실제 API(`/hrdp/api/apipo/…`)로 302를 보낸다
            response = await self._http.get(
                URL, params=params, timeout=TIMEOUT, follow_redirects=True
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as e:
            # 예외 메시지에는 URL(인증키)이 들어 있을 수 있어 종류만 남긴다
            logger.warning(
                "HRD-Net API 호출 실패 (%s %s회차): %s", course_id, degree, type(e).__name__
            )
            report_failure("hrd", "HRD-Net 출결 조회", _failure_code(e))
            raise _failed() from None
        report_success("hrd", "HRD-Net 출결 조회")
        return payload


def _failure_code(exc: Exception) -> str:
    """HRD-Net은 실패가 모두 연결 문제다(인증키가 틀리면 JSON이 아닌 쪽으로 넘어간다)."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"http_{exc.response.status_code}"
    if isinstance(exc, ValueError):
        return "invalid_response"
    return exception_failure(exc)


# 개발·테스트용 고정 자료 (HRD_DRIVER=console). 실제 사람이 아니다
CONSOLE_TRAINEES: tuple[HrdTrainee, ...] = (
    HrdTrainee("100000000001", "김오즈", date(2000, 1, 1), "훈련중"),
    HrdTrainee("100000000002", "이오즈", date(1999, 5, 5), "훈련중"),
    HrdTrainee("100000000003", "박오즈", None, "중도탈락"),
)


class ConsoleHrdClient:
    """외부 호출 없이 고정 자료를 준다. 월별 출결은 비어 있다."""

    async def trainees(self, course_id: str, degree: int) -> list[HrdTrainee]:
        return list(CONSOLE_TRAINEES)

    async def monthly_attendance(
        self, course_id: str, degree: int, year: int, month: int
    ) -> list[HrdAttendance]:
        return []

"""수강생 휴가 신청 API (VA-2, decisions V2~V8·V13). 실제 DB, 파일 저장소는 가짜."""

import io
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from PIL import Image

from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.domain.enums import EnrollmentStatus
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.infrastructure.models import VacationRequestModel
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.clock import FixedClock
from app.core.config import Settings
from app.core.security import JWTService
from app.shared.time import KST
from tests.factories.academy import create_cohort, make_student
from tests.factories.educator import create_user
from tests.fakes.educator import FakeFileStorage

pytestmark = pytest.mark.api

BASE = "/api/v1/me/vacations"
# 기수 2026-11-01 ~ 2027-04-30 → 단위기간은 매월 1일 ~ 말일. 2027-01-05(화) 기준 생긴 휴가 2개
NOW = datetime(2027, 1, 5, 10, 0, tzinfo=KST)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def _png(size: tuple[int, int] = (120, 60)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA", size, (0, 0, 0, 0)).save(buffer, "PNG")
    return buffer.getvalue()


async def _student(cohort: Cohort, **overrides: object) -> User:
    user = await create_user()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    student = make_student(
        cohort_id=cohort.id, user_id=user.id, name="김오즈", birth_date=date(1999, 3, 7)
    )
    for key, value in overrides.items():
        setattr(student, key, value)
    await TortoiseStudentRepository().add(student)
    return user


@pytest.fixture
def storage(app: FastAPI) -> FakeFileStorage:
    app.state.clock = FixedClock(NOW)
    fake = FakeFileStorage()
    app.state.storage = fake
    return fake


async def _submit(
    client: AsyncClient,
    headers: dict[str, str],
    cohort: Cohort,
    start: str,
    end: str,
    *,
    reason: str | None = None,
    signature: bytes | None = None,
) -> tuple[int, dict[str, Any]]:
    data = {"cohort_id": str(cohort.id), "start_date": start, "end_date": end}
    if reason is not None:
        data["reason"] = reason
    response = await client.post(
        BASE,
        headers=headers,
        data=data,
        files={"signature": ("sign.png", signature or _png(), "image/png")},
    )
    return response.status_code, response.json()


async def test_summary_submit_and_files(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await create_cohort("VA", cohort_number=3)
    user = await _student(cohort)
    headers = bearer(settings, user)

    summary = (await client.get(f"{BASE}/summary?cohort_id={cohort.id}", headers=headers)).json()
    # 11·12·1·2·3월 단위기간이 끝나며 생기는 5개 (4월 단위기간은 기수 종료일에 끝난다)
    assert (summary["total_count"], summary["earned_count"], summary["remaining_count"]) == (
        5,
        2,
        5,
    )
    assert summary["periods"][0] == {"number": 1, "start": "2026-11-01", "end": "2026-11-30"}
    assert (summary["approved_count"], summary["unused_count"]) == (0, 2)
    assert summary["next_earn_date"] == "2027-02-01"
    states = {d["date"]: d["state"] for d in summary["selectable_days"]}
    assert states["2027-01-04"] == "AVAILABLE"  # 어제부터
    assert "2027-01-03" not in states  # 일요일·지난 날은 없음
    assert states["2027-01-29"] == "AVAILABLE"

    code, body = await _submit(client, headers, cohort, "2027-01-05", "2027-01-06", reason=" 병원 ")
    assert code == 201, body
    assert (body["status"], body["day_count"], body["reason"]) == ("PENDING", 2, "병원")
    assert [d["date"] for d in body["days"]] == ["2027-01-05", "2027-01-06"]
    row = await VacationRequestModel.get(id=body["id"])
    pdf, pdf_type = storage.objects[row.pdf_key or ""]
    assert pdf.startswith(b"%PDF-")
    assert pdf_type == "application/pdf"
    assert storage.objects[row.signature_image_key][1] == "image/png"

    after = (await client.get(f"{BASE}/summary?cohort_id={cohort.id}", headers=headers)).json()
    assert (after["used_count"], after["pending_count"], after["remaining_count"]) == (2, 2, 3)
    assert (after["approved_count"], after["unused_count"]) == (0, 0)
    states = {d["date"]: d["state"] for d in after["selectable_days"]}
    assert states["2027-01-05"] == "OCCUPIED"
    assert states["2027-01-07"] == "NOT_EARNED"  # 1월에 쓸 수 있는 2개를 다 씀
    assert states["2027-02-01"] == "AVAILABLE"

    link = await client.post(f"{BASE}/{body['id']}/pdf-link", headers=headers)
    assert link.status_code == 200
    assert row.pdf_key in link.json()["url"]
    assert "20270105_HRD" in link.json()["url"]  # HRD 과정 이름으로 파일 이름


async def test_submit_rules(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await create_cohort("VB")
    headers = bearer(settings, await _student(cohort))
    assert (await _submit(client, headers, cohort, "2027-01-05", "2027-01-05"))[0] == 201

    async def error(start: str, end: str, **kwargs: Any) -> tuple[int, str]:
        code, body = await _submit(client, headers, cohort, start, end, **kwargs)
        return code, body["error"]["code"]

    assert await error("2027-01-05", "2027-01-05") == (409, "vacation_overlap")
    assert await error("2027-01-06", "2027-01-07") == (422, "vacation_not_earned")
    assert await error("2027-01-01", "2027-01-04") == (422, "vacation_start_too_early")
    assert await error("2027-01-06", "2027-01-06", signature=b"GIF89a") == (
        422,
        "vacation_signature_invalid",
    )
    assert await error("2027-01-06", "2027-01-06", signature=b"\x89PNG" + b"0" * 512_000) == (
        422,
        "vacation_signature_too_large",
    )
    assert await error("2027-01-06", "2027-01-06", reason="가" * 201) == (
        422,
        "vacation_reason_too_long",
    )
    # 실패한 신청은 파일을 남기지 않는다 (처음 신청 하나의 서명·PDF만)
    assert len(storage.objects) == 2


async def test_form_values(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await create_cohort("VF", cohort_number=3)
    headers = bearer(settings, await _student(cohort))
    response = await client.get(f"{BASE}/form?cohort_id={cohort.id}", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert (body["name"], body["birth_date"], body["written_on"]) == (
        "김오즈",
        "1999-03-07",
        "2027-01-05",
    )
    assert body["course_name"].startswith("HRD")  # HRD 과정 이름
    assert isinstance(body["cohort_number"], int)
    assert body["default_reason"] == "개인 사정으로 인한 휴가"
    other = await create_cohort("VG")
    denied = await client.get(f"{BASE}/form?cohort_id={other.id}", headers=headers)
    assert (denied.status_code, denied.json()["error"]["code"]) == (403, "vacation_not_enrolled")
    assert (await client.get(f"{BASE}/form?cohort_id={cohort.id}")).status_code == 401


async def test_check_range_without_saving(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await create_cohort("VH")
    headers = bearer(settings, await _student(cohort))

    async def check(start: str, end: str) -> tuple[int, dict[str, Any]]:
        response = await client.post(
            f"{BASE}/check",
            headers=headers,
            json={"cohort_id": str(cohort.id), "start_date": start, "end_date": end},
        )
        return response.status_code, response.json()

    # 금(1/8) ~ 월(1/11): 주말은 빼고 이틀
    assert await check("2027-01-08", "2027-01-11") == (
        200,
        {"days": ["2027-01-08", "2027-01-11"], "day_count": 2},
    )
    assert await VacationRequestModel.all().count() == 0
    assert storage.objects == {}
    code, body = await check("2027-01-05", "2027-01-07")
    assert (code, body["error"]["code"]) == (422, "vacation_not_earned")
    code, body = await check("2027-01-09", "2027-01-10")
    assert (code, body["error"]["code"]) == (422, "vacation_no_training_day")
    assert (await _submit(client, headers, cohort, "2027-01-05", "2027-01-05"))[0] == 201
    code, body = await check("2027-01-05", "2027-01-06")
    assert (code, body["error"]["code"]) == (409, "vacation_overlap")


async def test_only_enrolled_student_can_submit(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await create_cohort("VC")
    other = await create_cohort("VD")
    headers = bearer(settings, await _student(cohort, status=EnrollmentStatus.DROPPED))
    for target in (cohort, other):
        code, _ = await _submit(client, headers, target, "2027-01-05", "2027-01-05")
        assert code == 403
        summary = await client.get(f"{BASE}/summary?cohort_id={target.id}", headers=headers)
        assert summary.status_code == 403
    assert (await client.get(f"{BASE}/summary?cohort_id={cohort.id}")).status_code == 401
    assert storage.objects == {}


async def test_list_cursor_and_owner_only(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await create_cohort("VE")
    user = await _student(cohort)
    headers = bearer(settings, user)
    ids = []
    for day in ("2027-01-05", "2027-01-06"):
        ids.append((await _submit(client, headers, cohort, day, day))[1]["id"])
    await client.post(f"{BASE}/{ids[0]}/cancel", headers=headers, json={"dates": ["2027-01-05"]})
    ids.append((await _submit(client, headers, cohort, "2027-01-05", "2027-01-05"))[1]["id"])

    first = (await client.get(f"{BASE}?cohort_id={cohort.id}&limit=2", headers=headers)).json()
    assert [i["id"] for i in first["items"]] == [ids[2], ids[1]]  # 최신순
    second = (
        await client.get(
            f"{BASE}?cohort_id={cohort.id}&limit=2&cursor={first['next_cursor']}", headers=headers
        )
    ).json()
    assert ([i["id"] for i in second["items"]], second["next_cursor"]) == ([ids[0]], None)

    stranger = await _student(cohort)
    other = bearer(settings, stranger)
    assert (await client.get(f"{BASE}/{ids[1]}", headers=other)).status_code == 404
    assert (
        await client.post(f"{BASE}/{ids[1]}/cancel", headers=other, json={"dates": ["2027-01-06"]})
    ).status_code == 404
    assert (await client.post(f"{BASE}/{ids[1]}/pdf-link", headers=other)).status_code == 404
    assert (await client.get(f"{BASE}?cohort_id={cohort.id}", headers=other)).json()["items"] == []


async def test_cancel_until_that_day(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await create_cohort("VF")
    user = await _student(cohort)
    headers = bearer(settings, user)
    code, body = await _submit(client, headers, cohort, "2027-01-04", "2027-01-05")  # 어제부터
    assert code == 201, body
    cancel = f"{BASE}/{body['id']}/cancel"

    late = await client.post(cancel, headers=headers, json={"dates": ["2027-01-04"]})
    assert late.json()["error"]["code"] == "vacation_cancel_too_late"
    weekend = await client.post(cancel, headers=headers, json={"dates": ["2027-01-09"]})
    assert weekend.json()["error"]["code"] == "vacation_day_not_active"
    today = await client.post(cancel, headers=headers, json={"dates": ["2027-01-05"]})
    assert today.status_code == 200
    assert today.json()["active_day_count"] == 1


async def test_cancel_refund_and_hrd(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await create_cohort("VG")
    user = await _student(cohort)
    headers = bearer(settings, user)
    request_id = (await _submit(client, headers, cohort, "2027-01-05", "2027-01-06"))[1]["id"]
    cancel = f"{BASE}/{request_id}/cancel"

    canceled = await client.post(cancel, headers=headers, json={"dates": ["2027-01-06"]})
    assert canceled.status_code == 200, canceled.text
    body = canceled.json()
    assert (body["status"], body["active_day_count"]) == ("PENDING", 1)
    assert body["cancellations"][0]["dates"] == ["2027-01-06"]
    assert body["cancellations"][0]["refund_pending"] is False
    summary = (await client.get(f"{BASE}/summary?cohort_id={cohort.id}", headers=headers)).json()
    assert (summary["used_count"], summary["refund_pending_count"]) == (1, 0)

    # 승인·HRD 처리 완료된 신청의 날을 취소하면 반납 대기 (운영진 처리는 VA-3)
    await VacationRequestModel.filter(id=request_id).update(
        status="APPROVED", decided_at=NOW, hrd_processed_at=NOW
    )
    done = (await client.post(cancel, headers=headers, json={"dates": ["2027-01-05"]})).json()
    assert (done["status"], done["active_day_count"]) == ("CANCELED", 0)
    assert done["cancellations"][1]["requires_hrd"] is True
    summary = (await client.get(f"{BASE}/summary?cohort_id={cohort.id}", headers=headers)).json()
    assert (summary["used_count"], summary["refund_pending_count"]) == (0, 1)
    assert summary["remaining_count"] == 4
    states = {d["date"]: d["state"] for d in summary["selectable_days"]}
    assert states["2027-01-05"] == "AVAILABLE"  # 날짜는 비었다

    again = await client.post(cancel, headers=headers, json={"dates": ["2027-01-05"]})
    assert again.json()["error"]["code"] == "vacation_not_cancelable"

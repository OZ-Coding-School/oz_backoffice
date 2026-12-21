"""출결 정정 기록 테이블 제약과 저장소 (AT-12b, decisions T56·T57, 마이그레이션 63)."""

import dataclasses
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.correction import (
    Correction,
    CorrectionQuery,
    CorrectionRequest,
    CorrectionStatus,
)
from app.contexts.attendance.domain.enums import CheckStatus, HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.infrastructure.models import (
    AttendanceCorrectionHistoryModel,
    AttendanceCorrectionModel,
    AttendanceHistoryModel,
)
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseCorrectionStore,
    TortoiseHistoryStore,
)
from app.shared.errors import ConflictError
from app.shared.ids import new_id
from tests.factories.academy import create_cohort, make_student
from tests.factories.organization import create_employee

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 11, 1, 0, tzinfo=UTC)


async def _owner() -> tuple[uuid.UUID, uuid.UUID]:
    cohort_id = (await create_cohort()).id
    student = make_student(cohort_id=cohort_id)
    await TortoiseStudentRepository().add(student)
    return cohort_id, student.id


async def _history(owner: tuple[uuid.UUID, uuid.UUID], day: date = DAY) -> uuid.UUID:
    row = await AttendanceHistoryModel.create(
        cohort_id=owner[0],
        student_id=owner[1],
        attend_date=day,
        type=HistoryType.REENTRY,  # 하루 여러 번 생길 수 있는 유형
        occurred_at=NOW,
        needs_check=True,
        check_status=CheckStatus.PENDING,
    )
    return row.id


def _correction(
    owner: tuple[uuid.UUID, uuid.UUID], history_ids: tuple[uuid.UUID, ...], **values: Any
) -> Correction:
    base: dict[str, Any] = {
        "id": new_id(),
        "cohort_id": owner[0],
        "student_id": owner[1],
        "attend_date": DAY,
        "request": CorrectionRequest(("03", "05"), "병원"),
        "status": CorrectionStatus.PENDING,
        "requested_by": None,
        "requested_at": NOW,
        "history_ids": history_ids,
    }
    base.update(values)
    return Correction(**base)


async def _row(owner: tuple[uuid.UUID, uuid.UUID], **overrides: Any) -> AttendanceCorrectionModel:
    values: dict[str, Any] = {
        "cohort_id": owner[0],
        "student_id": owner[1],
        "attend_date": DAY,
        "status": CorrectionStatus.PENDING,
        "requested_codes": ["05"],
        "reason": "병원",
        "requested_at": NOW,
    }
    values.update(overrides)
    return await AttendanceCorrectionModel.create(**values)


@pytest.mark.parametrize(
    "overrides",
    [
        {"requested_codes": []},
        {"requested_codes": ["99"]},
        {"requested_codes": ["03", "99"]},
        {"requested_codes": ["01", "03"]},
        {"requested_codes": ["02", "05"]},
        {"reason": "  "},
        {"status": CorrectionStatus.REFLECTED},  # 반영 시각 없음
        {"reflected_at": NOW},  # 반영 대기인데 반영 시각
        {"reflected_hrd_status_code": "05"},
        {"status": CorrectionStatus.CANCELED},  # 닫은 시각 없음
        {"closed_at": NOW},
    ],
)
async def test_checks(overrides: dict[str, Any]) -> None:
    owner = await _owner()
    with pytest.raises(IntegrityError):
        await _row(owner, **overrides)


async def test_status_values() -> None:
    row = await _row(await _owner())
    with pytest.raises(IntegrityError):
        await connections.get("default").execute_query(
            "UPDATE attendance_corrections SET status = 'DONE' WHERE id = $1", [row.id]
        )


async def test_canceled_by_only_when_canceled() -> None:
    owner = await _owner()
    user_id = (await create_employee()).user_id
    with pytest.raises(IntegrityError):
        await _row(
            owner, status=CorrectionStatus.NOT_REFLECTED, closed_at=NOW, canceled_by_id=user_id
        )
    await _row(owner, status=CorrectionStatus.CANCELED, closed_at=NOW, canceled_by_id=user_id)


async def test_one_pending_per_student_and_day() -> None:
    owner = await _owner()
    await _row(owner)
    with pytest.raises(IntegrityError):
        await _row(owner)
    await _row(owner, attend_date=DAY - timedelta(days=1))
    await _row(owner, status=CorrectionStatus.CANCELED, closed_at=NOW)
    await _row(owner, status=CorrectionStatus.REFLECTED, reflected_at=NOW)


async def test_round_trip_and_evidence_links() -> None:
    owner = await _owner()
    first, second = await _history(owner), await _history(owner)
    store = TortoiseCorrectionStore()
    correction = _correction(owner, (first,))
    await store.add_correction(correction)
    with pytest.raises(ConflictError) as e:
        await store.add_correction(_correction(owner, (second,)))
    assert e.value.code == "attendance_correction_pending_exists"

    found = await store.get_correction(owner[0], correction.id, lock=True)
    assert found == correction
    assert await store.get_correction(uuid.uuid4(), correction.id) is None

    moved = dataclasses.replace(correction, history_ids=tuple(sorted((first, second))))
    await store.save_correction(moved)
    moved = dataclasses.replace(
        moved, history_ids=(second,), request=CorrectionRequest(("04",), "고침")
    )
    await store.save_correction(moved)
    assert await store.get_correction(owner[0], correction.id) == moved
    links = await AttendanceCorrectionHistoryModel.filter(correction_id=correction.id)
    assert [link.history_id for link in links] == [second]  # type: ignore[attr-defined]

    # 히스토리 조회에 묶인 정정이 붙고, 취소되면 떨어진다
    histories = TortoiseHistoryStore()
    assert (await histories.get_history(owner[0], second)).correction_id == correction.id  # type: ignore[union-attr]
    assert (await histories.get_history(owner[0], first)).correction_id is None  # type: ignore[union-attr]
    canceled = dataclasses.replace(
        moved, status=CorrectionStatus.CANCELED, closed_at=NOW, canceled_by=None
    )
    await store.save_correction(canceled)
    assert (await histories.get_history(owner[0], second)).correction_id is None  # type: ignore[union-attr]


async def test_reflected_values_round_trip() -> None:
    owner = await _owner()
    store = TortoiseCorrectionStore()
    correction = _correction(owner, (await _history(owner),))
    await store.add_correction(correction)
    reflected = dataclasses.replace(
        correction,
        status=CorrectionStatus.REFLECTED,
        reflected_at=NOW,
        reflected_hrd=HrdDayValues(600, 960, "05", None),
    )
    await store.save_correction(reflected)
    assert await store.get_correction(owner[0], correction.id) == reflected


async def test_list_count_pending_and_expire() -> None:
    kim, lee = await _owner(), await _owner()
    store = TortoiseCorrectionStore()
    old = _correction(kim, (await _history(kim),), requested_at=NOW - timedelta(days=31))
    recent = _correction(
        kim,
        (await _history(kim, DAY - timedelta(days=1)),),
        attend_date=DAY - timedelta(days=1),
    )
    other_cohort = _correction(lee, (await _history(lee),))
    for c in (old, recent, other_cohort):
        await store.add_correction(c)

    listed = await store.list_corrections(kim[0], CorrectionQuery())
    assert [c.id for c in listed] == [recent.id, old.id]
    assert [c.id for c in await store.list_corrections(kim[0], CorrectionQuery(start=DAY))] == [
        old.id
    ]
    assert await store.list_corrections(kim[0], CorrectionQuery(before=recent.id)) == [old]
    counts = await store.count_corrections(kim[0], CorrectionQuery())
    assert counts[CorrectionStatus.PENDING] == 2
    assert counts[CorrectionStatus.CANCELED] == 0

    assert [c.id for c in await store.pending_on(kim[0], DAY)] == [old.id]
    assert await store.pending_dates(DAY) == {kim[0]: {DAY - timedelta(days=1)}}
    assert await store.pending_dates(DAY + timedelta(days=1)) == {
        kim[0]: {DAY, DAY - timedelta(days=1)},
        lee[0]: {DAY},
    }

    assert await store.expire(NOW - timedelta(days=30), NOW) == 1
    expired = await store.get_correction(kim[0], old.id)
    assert expired is not None
    assert (expired.status, expired.closed_at) == (CorrectionStatus.NOT_REFLECTED, NOW)
    listed = await store.list_corrections(
        kim[0], CorrectionQuery(statuses=(CorrectionStatus.NOT_REFLECTED,))
    )
    assert [c.id for c in listed] == [old.id]

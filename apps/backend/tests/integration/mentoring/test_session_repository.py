"""멘토링 세션 저장·조회와 DB 제약 (A42·A43)."""

import dataclasses
from datetime import datetime, timedelta
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.mentoring.domain.enums import MentoringRequestStatus, MentoringSessionStatus
from app.contexts.mentoring.domain.request import MentoringRequest
from app.contexts.mentoring.domain.session import MentoringSession, SessionQuery, SessionView
from app.contexts.mentoring.domain.team import MentoringTeam
from app.contexts.mentoring.infrastructure.repositories import (
    TortoiseMentoringRequestRepository,
    TortoiseMentoringSessionRepository,
    TortoiseMentoringTeamRepository,
)
from app.shared.errors import ConflictError
from app.shared.ids import new_id
from app.shared.time import KST
from tests.factories.academy import create_cohort, make_student
from tests.factories.educator import create_mentor

pytestmark = pytest.mark.integration

sessions = TortoiseMentoringSessionRepository()
requests = TortoiseMentoringRequestRepository()
T = datetime(2026, 11, 20, 14, tzinfo=KST)


async def _approved(mentor_id: Any, requester_id: Any, team_id: Any = None) -> MentoringRequest:
    request = MentoringRequest(
        requester_id=requester_id,
        mentor_id=mentor_id,
        team_id=team_id,
        topic="리뷰",
        detail="내용",
        desired_times=[T],
        duration=60,
        status=MentoringRequestStatus.APPROVED,
    )
    await requests.add(request)
    return request


def _session(request: MentoringRequest, starts_at: datetime = T) -> MentoringSession:
    return MentoringSession(
        mentor_id=request.mentor_id,
        request_id=request.id,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=request.duration),
        title="제목",
        topic=request.topic,
    )


async def test_session_round_trip_overlap_and_lists() -> None:
    cohort = await create_cohort()
    student, teammate = make_student(cohort_id=cohort.id), make_student(cohort_id=cohort.id)
    for s in (student, teammate):
        await TortoiseStudentRepository().add(s)
    mentor, other_mentor = await create_mentor(), await create_mentor()
    team = MentoringTeam(
        cohort_id=cohort.id, team_number=1, mentor_id=mentor.id, member_ids=[teammate.id]
    )
    await TortoiseMentoringTeamRepository().add(team)

    solo = _session(await _approved(mentor.id, student.id))
    await sessions.add(solo)
    stored = await sessions.get(solo.id)
    assert stored is not None
    assert (stored.status, stored.starts_at, stored.request_id) == (
        MentoringSessionStatus.SCHEDULED,
        T,
        solo.request_id,
    )

    missing = new_id()
    assert await sessions.map_by_requests([solo.request_id, missing]) == {
        solo.request_id: stored
    }  # 신청 id → 세션 (A66)
    assert await sessions.map_by_requests([]) == {}

    # 같은 멘토의 겹치는 세션 → 409, 이어지는 세션은 허용
    with pytest.raises(ConflictError) as overlap:
        await sessions.add(
            _session(await _approved(mentor.id, student.id), T + timedelta(minutes=30))
        )
    assert overlap.value.code == "mentor_schedule_conflict"
    team_session = _session(
        await _approved(mentor.id, teammate.id, team.id), T + timedelta(hours=1)
    )
    await sessions.add(team_session)
    other = _session(await _approved(other_mentor.id, student.id))  # 다른 멘토는 같은 시각 가능
    await sessions.add(other)

    assert await sessions.count_for_pair(mentor.id, requester_id=student.id, team_id=None) == 1
    assert await sessions.count_for_pair(mentor.id, requester_id=None, team_id=team.id) == 1
    end = T + timedelta(hours=1)
    assert await sessions.has_participant_overlap(
        student_ids=[student.id], team_ids=[], starts_at=T, ends_at=end
    )
    assert not await sessions.has_participant_overlap(  # 팀원 1:1은 팀 세션과 별개
        student_ids=[teammate.id], team_ids=[], starts_at=T, ends_at=end
    )
    assert await sessions.has_participant_overlap(
        student_ids=[], team_ids=[team.id], starts_at=end, ends_at=end + timedelta(minutes=30)
    )

    mine, total = await sessions.list_for_participants(
        student_ids=[student.id], team_ids=[team.id], query=SessionQuery()
    )
    assert total == 3
    assert [s.id for s in mine] == [
        team_session.id,
        other.id,
        solo.id,
    ]  # 시작 최신순, 같으면 id 역순
    first_hour, _ = await sessions.list_for_participants(
        student_ids=[student.id],
        team_ids=[team.id],
        query=SessionQuery(starts_from=T, starts_before=T + timedelta(hours=1)),
    )
    assert {s.id for s in first_hour} == {solo.id, other.id}
    scheduled, _ = await sessions.list_for_mentor(
        mentor.id,
        SessionQuery(
            statuses=(MentoringSessionStatus.SCHEDULED, MentoringSessionStatus.IN_PROGRESS)
        ),
    )
    assert len(scheduled) == 2  # 상태 여러 개 (A70)
    nothing, _ = await sessions.list_for_mentor(
        mentor.id, SessionQuery(statuses=(MentoringSessionStatus.CANCELED,))
    )
    assert nothing == []
    by_mentor, mentor_total = await sessions.list_for_mentor(mentor.id, SessionQuery(limit=1))
    assert (mentor_total, [s.id for s in by_mentor]) == (2, [team_session.id])
    newest_first, _ = await sessions.list_for_mentor(mentor.id, SessionQuery())
    earliest_first, _ = await sessions.list_for_mentor(mentor.id, SessionQuery(ascending=True))
    assert [s.id for s in earliest_first] == [s.id for s in reversed(newest_first)]  # A75
    assert earliest_first[0].starts_at < earliest_first[1].starts_at
    _, cohort_total = await sessions.list_by_cohort(
        cohort.id, mentor_id=other_mentor.id, query=SessionQuery()
    )
    assert cohort_total == 1
    # 신청의 신청자로 거른다: 1:1만 / 그 팀만 (A59)
    for filters, expected in (
        ({"student_id": student.id}, {solo.id, other.id}),
        ({"student_id": teammate.id}, set()),  # 팀 신청의 신청자지만 1:1은 없다
        ({"team_id": team.id}, {team_session.id}),
    ):
        found, found_total = await sessions.list_by_cohort(
            cohort.id, mentor_id=None, query=SessionQuery(), **filters
        )
        assert ({s.id for s in found}, found_total) == (expected, len(expected))
    # 수강 등록별 1:1 세션 수 (팀 세션은 빠진다, A59)
    assert await sessions.count_by_requesters([student.id, teammate.id]) == {
        student.id: {MentoringSessionStatus.SCHEDULED: 2}
    }
    assert await sessions.count_by_requesters([]) == {}
    # 팀별 세션 수 (A108)
    assert await sessions.count_by_teams([team.id]) == {
        team.id: {MentoringSessionStatus.SCHEDULED: 1}
    }
    assert await sessions.count_by_teams([]) == {}
    # 상태별 세션 수: 참여자 기준·멘토 기준, 없는 상태는 0 (A68)
    zero = dict.fromkeys(MentoringSessionStatus, 0)
    assert await sessions.count_statuses_for_participants(
        student_ids=[student.id], team_ids=[team.id]
    ) == {**zero, MentoringSessionStatus.SCHEDULED: 3}
    assert await sessions.count_statuses_for_participants(student_ids=[], team_ids=[]) == zero
    assert await sessions.count_statuses_for_mentor(mentor.id) == {
        **zero,
        MentoringSessionStatus.SCHEDULED: 2,
    }

    db = connections.get("default")
    await db.execute_query(  # 취소된 세션은 겹침 검사에서 빠진다
        "UPDATE mentoring_sessions SET status = 'CANCELED' WHERE id = ANY($1::uuid[])",
        [[str(solo.id), str(other.id)]],
    )
    await sessions.add(_session(await _approved(mentor.id, student.id), T - timedelta(minutes=30)))
    assert not await sessions.has_participant_overlap(
        student_ids=[student.id], team_ids=[], starts_at=T + timedelta(minutes=30), ends_at=end
    )
    for sql in ("status = 'DONE'", "recording_status = 'X'", "ends_at = starts_at"):
        with pytest.raises(IntegrityError):
            await db.execute_query(
                f"UPDATE mentoring_sessions SET {sql} WHERE id = $1", [str(other.id)]
            )
    taken = await requests.get(other.request_id)
    assert taken is not None
    with pytest.raises(IntegrityError):  # 신청 하나에 세션 하나
        await sessions.add(_session(taken, T + timedelta(days=1)))


async def test_save_lock_and_busy() -> None:
    cohort = await create_cohort()
    student = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(student)
    mentor = await create_mentor()
    first = _session(await _approved(mentor.id, student.id))
    second = _session(await _approved(mentor.id, student.id), T + timedelta(hours=3))
    for s in (first, second):
        await sessions.add(s)

    locked = await sessions.lock_by_request(first.request_id)
    assert locked is not None
    assert locked.id == first.id
    assert (await sessions.get_by_request(new_id())) is None

    day_end = T + timedelta(hours=10)
    busy = await sessions.busy(mentor.id, T - timedelta(hours=1), day_end)
    assert [(i.start, i.end) for i in busy] == [
        (T, T + timedelta(hours=1)),
        (T + timedelta(hours=3), T + timedelta(hours=4)),
    ]
    without = await sessions.busy(mentor.id, T, day_end, exclude_request_id=second.request_id)
    assert len(without) == 1
    assert await sessions.busy(mentor.id, T + timedelta(hours=1), T + timedelta(hours=3)) == []

    locked.cancel()
    await sessions.save(locked)
    stored = await sessions.get(first.id)
    assert stored is not None
    assert stored.status is MentoringSessionStatus.CANCELED
    assert len(await sessions.busy(mentor.id, T, day_end)) == 1


async def test_list_pending_and_upcoming() -> None:
    cohort, other_cohort = await create_cohort(), await create_cohort()
    student = make_student(cohort_id=cohort.id)
    outsider = make_student(cohort_id=other_cohort.id)
    for s in (student, outsider):
        await TortoiseStudentRepository().add(s)
    mentor = await create_mentor()
    team = MentoringTeam(
        cohort_id=cohort.id, team_number=1, mentor_id=mentor.id, member_ids=[student.id]
    )
    await TortoiseMentoringTeamRepository().add(team)

    def pending(requester: Any, team_id: Any = None) -> MentoringRequest:
        return MentoringRequest(
            requester_id=requester,
            mentor_id=mentor.id,
            team_id=team_id,
            topic="리뷰",
            detail="내용",
            desired_times=[T],
            duration=60,
        )

    solo, team_request, elsewhere = (
        pending(student.id),
        pending(student.id, team.id),
        pending(outsider.id),
    )
    for r in (solo, team_request, elsewhere):
        await requests.add(r)

    def ids(items: list[MentoringRequest]) -> set[Any]:
        return {r.id for r in items}

    assert ids(await requests.list_pending(mentor_id=mentor.id)) == ids(
        [solo, team_request, elsewhere]
    )
    assert ids(await requests.list_pending(mentor_id=mentor.id, cohort_id=cohort.id)) == ids(
        [solo, team_request]
    )
    assert ids(await requests.list_pending(team_ids=[team.id], requester_ids=[student.id])) == ids(
        [team_request]
    )
    assert ids(await requests.list_pending(requester_ids=[student.id], solo=True)) == ids([solo])

    past = _session(await _approved(mentor.id, student.id), T - timedelta(days=1))
    future = _session(await _approved(mentor.id, student.id), T + timedelta(hours=2))
    team_future = _session(await _approved(mentor.id, student.id, team.id), T + timedelta(hours=4))
    for session in (past, future, team_future):
        await sessions.add(session)
    upcoming = await sessions.list_upcoming(T, mentor_id=mentor.id)
    assert [s.id for s in upcoming] == [future.id, team_future.id]
    assert [s.id for s in await sessions.list_upcoming(T, solo=True)] == [future.id]


async def test_meet_space_queries() -> None:
    cohort = await create_cohort()
    student = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(student)
    mentor = await create_mentor()
    past = _session(await _approved(mentor.id, student.id), T - timedelta(days=1))
    upcoming = _session(await _approved(mentor.id, student.id), T + timedelta(hours=2))
    canceled = _session(await _approved(mentor.id, student.id), T + timedelta(hours=4))
    for session in (past, upcoming, canceled):
        await sessions.add(session)
    assert [s.id for s in await sessions.list_needing_space(T)] == [upcoming.id, canceled.id]

    locked = await sessions.lock(canceled.id)
    assert locked is not None
    locked.attach_space("spaces/abc", "https://meet.google.com/abc")
    locked.cancel()
    await sessions.save(locked)
    assert [s.id for s in await sessions.list_needing_space(T)] == [upcoming.id]
    assert [s.id for s in await sessions.list_needing_close()] == [canceled.id]
    found = await sessions.get_by_space("spaces/abc")
    assert found is not None
    assert found.id == canceled.id
    assert await sessions.get_by_space("spaces/none") is None
    locked.space_closed()
    await sessions.save(locked)
    assert await sessions.list_needing_close() == []
    stored = await sessions.get(canceled.id)
    assert stored is not None
    assert (stored.google_space_name, stored.google_meet_url) == ("spaces/abc", None)


async def test_notes_unrecorded_and_overtime_constraint() -> None:
    from app.contexts.mentoring.domain.note import MentoringSessionNote
    from app.contexts.mentoring.infrastructure.repositories import (
        TortoiseMentoringSessionNoteRepository,
    )

    cohort = await create_cohort()
    student = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(student)
    mentor = await create_mentor()
    started = _session(await _approved(mentor.id, student.id), T - timedelta(hours=2))
    recorded = _session(await _approved(mentor.id, student.id), T - timedelta(hours=5))
    upcoming = _session(await _approved(mentor.id, student.id), T + timedelta(hours=2))
    for session in (started, recorded, upcoming):
        await sessions.add(session)
    recorded.submit_completed(duration=60, topic="주제", summary="요약", now=T)
    await sessions.save(recorded)
    items, total = await sessions.list_unrecorded(cohort.id, before=T, limit=10, offset=0)
    assert (total, [s.id for s in items]) == (1, [started.id])
    stored = await sessions.get(recorded.id)
    assert stored is not None
    assert (stored.status, stored.record_duration_minutes, stored.body) == (
        MentoringSessionStatus.COMPLETED,
        60,
        "요약",
    )

    notes = TortoiseMentoringSessionNoteRepository()
    note = MentoringSessionNote(session_id=started.id, body="메모")
    await notes.add(note)
    note.rewrite("고친 메모")
    await notes.save(note)
    found = await notes.get_by_session(started.id)
    assert found is not None
    assert found.body == "고친 메모"
    with pytest.raises(IntegrityError):  # 세션당 하나
        await notes.add(MentoringSessionNote(session_id=started.id, body="두 번째"))
    db = connections.get("default")
    with pytest.raises(IntegrityError):
        await db.execute_query(
            "UPDATE mentoring_session_notes SET body = '' WHERE id = $1", [str(note.id)]
        )


async def test_artifact_repository_and_constraints() -> None:
    from app.contexts.mentoring.domain.artifact import MentoringArtifact
    from app.contexts.mentoring.domain.enums import MentoringArtifactType
    from app.contexts.mentoring.infrastructure.repositories import (
        TortoiseMentoringArtifactRepository,
    )

    cohort = await create_cohort()
    student = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(student)
    mentor = await create_mentor()
    session = _session(await _approved(mentor.id, student.id))
    await sessions.add(session)
    artifacts = TortoiseMentoringArtifactRepository()
    video = MentoringArtifact(
        session_id=session.id, drive_file_id="file-1", artifact_type=MentoringArtifactType.VIDEO
    )
    assert await artifacts.add_if_absent(video)
    duplicate = MentoringArtifact(
        session_id=session.id, drive_file_id="file-1", artifact_type=MentoringArtifactType.VIDEO
    )
    assert not await artifacts.add_if_absent(duplicate)  # 같은 세션·파일은 하나
    assert [a.id for a in await artifacts.list_pending()] == [video.id]
    video.archived(file_name="녹화.mp4", mime_type="video/mp4", file_size=1024)
    await artifacts.save(video)
    stored = await artifacts.get(video.id)
    assert stored is not None
    assert (stored.file_name, stored.file_size) == ("녹화.mp4", 1024)
    assert await artifacts.list_pending() == []
    assert [a.id for a in await artifacts.list_by_session(session.id)] == [video.id]
    db = connections.get("default")
    for sql in ("artifact_type = 'AUDIO'", "status = 'DONE'", "file_name = NULL"):
        with pytest.raises(IntegrityError):
            await db.execute_query(
                f"UPDATE mentoring_artifacts SET {sql} WHERE id = $1", [str(video.id)]
            )

    # 회의 기록·녹화 시작 저장 왕복과 전사 문장 (A69)
    from app.contexts.mentoring.domain.transcript import TranscriptEntry
    from app.contexts.mentoring.infrastructure.repositories import (
        TortoiseTranscriptEntryRepository,
    )

    video.link_conference("conferenceRecords/c1", T, T + timedelta(minutes=40))
    await artifacts.save(video)
    linked = await artifacts.get(video.id)
    assert linked is not None
    assert (linked.conference_record, linked.started_at, linked.ended_at) == (
        "conferenceRecords/c1",
        T,
        T + timedelta(minutes=40),
    )
    entries = TortoiseTranscriptEntryRepository()
    rows = [
        TranscriptEntry(
            artifact_id=video.id,
            sequence=i,
            speaker_name="멘토K",
            meet_name="김멘토",
            text=f"문장 {i}",
            started_at=T + timedelta(seconds=i),
        )
        for i in (1, 0)
    ]
    await entries.add_many(rows)
    await entries.add_many([])
    assert [e.text for e in await entries.list_by_artifact(video.id)] == ["문장 0", "문장 1"]
    assert await entries.artifacts_with_entries([video.id, new_id()]) == {video.id}
    assert await entries.artifacts_with_entries([]) == set()
    with pytest.raises(IntegrityError):  # 파일마다 순서는 하나
        await entries.add_many([dataclasses.replace(rows[0], id=new_id())])
    with pytest.raises(IntegrityError):
        await db.execute_query(
            "UPDATE mentoring_transcript_entries SET sequence = -1 WHERE artifact_id = $1",
            [str(video.id)],
        )


async def test_settlement_repository_and_constraints() -> None:
    from datetime import date

    from app.contexts.mentoring.domain.enums import (
        MentoringSettlementPolicy,
        MentoringSettlementStatus,
        PayUnit,
        SettlementItemType,
    )
    from app.contexts.mentoring.domain.settlement import MentoringSettlement, SettlementItem
    from app.contexts.mentoring.infrastructure.repositories import (
        TortoiseMentoringSettlementRepository,
    )

    cohort = await create_cohort()
    student = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(student)
    mentor = await create_mentor()
    done = _session(await _approved(mentor.id, student.id), T - timedelta(days=1))
    pending = _session(await _approved(mentor.id, student.id), T - timedelta(hours=3))
    for session in (done, pending):
        await sessions.add(session)
    done.submit_completed(duration=60, topic="주제", summary="요약", now=T)
    await sessions.save(done)
    settleable = await sessions.list_settleable(cohort.id, since=T - timedelta(days=2), before=T)
    assert [s.id for s in settleable] == [done.id]
    # 시작 시각 하한(A120: 세션 시작 월): 하한 뒤에 시작한 세션만
    assert await sessions.list_settleable(cohort.id, since=T - timedelta(hours=20), before=T) == []
    _, unrecorded = await sessions.list_unrecorded(
        cohort.id, before=T, limit=10, offset=0, mentor_id=mentor.id
    )
    assert unrecorded == 1
    _, unrecorded = await sessions.list_unrecorded(
        cohort.id, before=T, limit=10, offset=0, mentor_id=mentor.id, since=T - timedelta(hours=2)
    )
    assert unrecorded == 0

    repo = TortoiseMentoringSettlementRepository()

    def item(session_id: Any) -> SettlementItem:
        return SettlementItem(
            session_id=session_id,
            cohort_id=cohort.id,
            item_type=SettlementItemType.SESSION,
            settlement_policy=MentoringSettlementPolicy.ACTUAL_DURATION,
            billable_minutes=60,
            pay_unit=PayUnit.HOURLY,
            pay_rate=30000,
            amount=30000,
        )

    settlement = MentoringSettlement(
        mentor_id=mentor.id, cohort_id=cohort.id, settlement_month=date(2026, 11, 1)
    )
    settlement.replace_items([item(done.id)])
    await repo.save(settlement)
    stored = await repo.get_by_key(mentor.id, cohort.id, date(2026, 11, 1))
    assert stored is not None
    assert (stored.total_amount, [i.session_id for i in stored.items]) == (30000, [done.id])
    assert await repo.settled_session_ids([done.id], exclude_settlement_id=None) == {done.id}
    assert await repo.settled_session_ids([done.id], exclude_settlement_id=settlement.id) == set()
    stored.replace_items([])  # 다시 집계하면 명세를 통째로 바꾼다
    await repo.save(stored)
    assert (await repo.get(settlement.id)).items == []  # type: ignore[union-attr]

    other = MentoringSettlement(
        mentor_id=mentor.id, cohort_id=cohort.id, settlement_month=date(2026, 12, 1)
    )
    other.replace_items([item(done.id)])
    await repo.save(other)
    stored.replace_items([item(done.id)])
    with pytest.raises(IntegrityError):  # 세션은 한 번만 정산
        await repo.save(stored)

    other.close(T)
    await repo.save(other)
    (listed,) = await repo.list_by_cohort(cohort.id, month=date(2026, 12, 1))
    assert listed.status is MentoringSettlementStatus.CLOSED
    # 목록은 명세 없이 불러와도 저장된 합계를 보여 준다 (예전엔 0이었다)
    assert (listed.items, listed.session_count, listed.total_minutes, listed.total_amount) == (
        [],
        1,
        60,
        30000,
    )
    (closed_list,) = await repo.list_closed_by_mentor(mentor.id)
    assert (closed_list.session_count, closed_list.total_amount) == (1, 30000)
    db = connections.get("default")
    for sql in ("status = 'CLOSED', closed_at = NULL", "settlement_month = '2026-11-15'"):
        with pytest.raises(IntegrityError):
            await db.execute_query(
                f"UPDATE mentoring_settlements SET {sql} WHERE id = $1", [str(settlement.id)]
            )
    with pytest.raises(IntegrityError):
        await db.execute_query(
            "UPDATE mentoring_settlement_items SET pay_unit = 'MONTHLY' WHERE settlement_id = $1",
            [str(other.id)],
        )


async def test_team_activity_and_pending_by_teams() -> None:
    """내 팀 집계: 완료 수·기록 시간, 예정(진행 중 포함) 수·가장 이른 시작, 대기 신청 (A73)."""
    cohort = await create_cohort()
    mentor = await create_mentor()
    first, second = make_student(cohort_id=cohort.id), make_student(cohort_id=cohort.id)
    for s in (first, second):
        await TortoiseStudentRepository().add(s)
    team = MentoringTeam(
        cohort_id=cohort.id, team_number=1, mentor_id=mentor.id, member_ids=[first.id, second.id]
    )
    other = MentoringTeam(cohort_id=cohort.id, team_number=2, mentor_id=mentor.id)
    for t in (team, other):
        await TortoiseMentoringTeamRepository().add(t)

    done = _session(await _approved(mentor.id, first.id, team.id), T - timedelta(days=2))
    done.status, done.record_duration_minutes = MentoringSessionStatus.COMPLETED, 90
    canceled = _session(await _approved(mentor.id, first.id, team.id), T - timedelta(days=1))
    canceled.status = MentoringSessionStatus.CANCELED
    later = _session(await _approved(mentor.id, first.id, team.id), T + timedelta(days=3))
    live = _session(await _approved(mentor.id, first.id, team.id), T)
    live.status = MentoringSessionStatus.IN_PROGRESS
    for item in (done, canceled, later, live):
        await sessions.add(item)

    activity = await sessions.team_activity([team.id, other.id])
    assert other.id not in activity
    got = activity[team.id]
    assert (got.completed_sessions, got.completed_minutes) == (1, 90)
    assert (got.upcoming_sessions, got.next_session_at) == (2, T)

    for requester in (second, first):  # 둘째 팀원이 먼저 냈다
        await requests.add(
            MentoringRequest(
                requester_id=requester.id,
                mentor_id=mentor.id,
                team_id=team.id,
                topic="질문",
                detail="내용",
                desired_times=[T + timedelta(days=5)],
                duration=60,
            )
        )
    assert await requests.pending_by_teams([team.id, other.id]) == {team.id: (2, second.id)}
    assert await sessions.team_activity([]) == {}


async def test_chat_pairs_from_request_history() -> None:
    """채팅 자격(A74): 1:1은 (멘토, 수강 등록), 팀은 (멘토, 팀). 상태 무관, 겹치면 한 번."""
    cohort = await create_cohort()
    mentor, other_mentor = await create_mentor(), await create_mentor()
    student, mate = make_student(cohort_id=cohort.id), make_student(cohort_id=cohort.id)
    for s in (student, mate):
        await TortoiseStudentRepository().add(s)
    team = MentoringTeam(cohort_id=cohort.id, team_number=1, mentor_id=mentor.id)
    await TortoiseMentoringTeamRepository().add(team)
    for requester, mentor_id, team_id, status in (
        (student, mentor.id, None, MentoringRequestStatus.APPROVED),
        (student, mentor.id, None, MentoringRequestStatus.PENDING),
        (student, other_mentor.id, team.id, MentoringRequestStatus.PENDING),
        (mate, mentor.id, None, MentoringRequestStatus.APPROVED),
    ):
        await requests.add(
            MentoringRequest(
                requester_id=requester.id,
                mentor_id=mentor_id,
                team_id=team_id,
                topic="질문",
                detail="내용",
                desired_times=[T],
                duration=60,
                status=status,
            )
        )
    pairs = await requests.chat_pairs(student_ids=[student.id], team_ids=[team.id])
    assert pairs == {(mentor.id, student.id), (other_mentor.id, team.id)}
    assert await requests.chat_pairs(student_ids=[], team_ids=[]) == set()


async def test_mentor_views_and_cohort_filter() -> None:
    """멘토 세션 탭(upcoming·record_missing·past)과 기수 필터·탭별 수 (A77)."""
    cohort, other_cohort = await create_cohort(), await create_cohort()
    student = make_student(cohort_id=cohort.id)
    elsewhere = make_student(cohort_id=other_cohort.id)
    for s in (student, elsewhere):
        await TortoiseStudentRepository().add(s)
    mentor = await create_mentor()
    now = T + timedelta(minutes=30)
    started = _session(await _approved(mentor.id, student.id))  # T~T+1h, 진행 중이고 기록 없음
    later = _session(await _approved(mentor.id, student.id), T + timedelta(hours=2))
    ended = _session(await _approved(mentor.id, student.id), T - timedelta(hours=3))
    other = _session(await _approved(mentor.id, elsewhere.id), T + timedelta(hours=4))
    for session in (started, later, ended, other):
        await sessions.add(session)
    await connections.get("default").execute_query(
        "UPDATE mentoring_sessions SET status = 'CANCELED' WHERE id = $1", [str(ended.id)]
    )

    def ids(found: list[MentoringSession]) -> set[Any]:
        return {s.id for s in found}

    upcoming, _ = await sessions.list_for_mentor(
        mentor.id, SessionQuery(view=SessionView.UPCOMING, now=now)
    )
    assert ids(upcoming) == {started.id, later.id, other.id}
    missing, _ = await sessions.list_for_mentor(
        mentor.id, SessionQuery(view=SessionView.RECORD_MISSING, now=now)
    )
    assert ids(missing) == {started.id}
    past, _ = await sessions.list_for_mentor(mentor.id, SessionQuery(view=SessionView.PAST))
    assert ids(past) == {ended.id}
    in_cohort, total = await sessions.list_for_mentor(
        mentor.id, SessionQuery(view=SessionView.UPCOMING, now=now, cohort_id=cohort.id)
    )
    assert (ids(in_cohort), total) == ({started.id, later.id}, 2)

    assert await sessions.count_views_for_mentor(mentor.id, now=now) == {
        "all": 4,
        "upcoming": 3,
        "record_missing": 1,
        "past": 1,
    }
    assert await sessions.count_views_for_mentor(mentor.id, now=now, cohort_id=cohort.id) == {
        "all": 3,
        "upcoming": 2,
        "record_missing": 1,
        "past": 1,
    }
    by_status = await sessions.count_statuses_for_mentor(mentor.id, cohort_id=other_cohort.id)
    assert by_status[MentoringSessionStatus.SCHEDULED] == 1


async def test_uncharged_overtime_round_trip_and_check() -> None:
    """미차감 초과 시간은 완료 기록에만, 0보다 커야 한다 (A78)."""
    cohort = await create_cohort()
    student = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(student)
    mentor = await create_mentor()
    session = _session(await _approved(mentor.id, student.id))
    await sessions.add(session)
    session.submit_completed(duration=120, topic="주제", summary="요약", now=T + timedelta(hours=1))
    session.note_uncharged_overtime(30)
    await sessions.save(session)
    stored = await sessions.get(session.id)
    assert stored is not None
    assert stored.uncharged_overtime_minutes == 30

    db = connections.get("default")
    for sql in (
        "UPDATE mentoring_sessions SET uncharged_overtime_minutes = 0 WHERE id = $1",
        "UPDATE mentoring_sessions SET status = 'SCHEDULED' WHERE id = $1",
    ):
        with pytest.raises(IntegrityError):
            await db.execute_query(sql, [str(session.id)])

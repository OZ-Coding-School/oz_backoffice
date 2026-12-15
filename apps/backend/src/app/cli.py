"""운영 CLI. 컨테이너 안에서 실행한다.

    docker compose exec api python -m app.cli create-super-admin admin@nextrunners.co.kr
    docker compose exec api python -m app.cli create-super-admin kim@nextrunners.co.kr --name 김오즈
    docker compose exec api python -m app.cli seed-dev-org
    docker compose exec api python -m app.cli send-test-mail someone@gmail.com
    docker compose exec api python -m app.cli hrd-check <기수 ID> [--link]
    docker compose exec -T api python -m app.cli export-openapi > apps/frontend/openapi.json

composition root라 각 컨텍스트의 infrastructure를 직접 조립한다.
"""

import argparse
import asyncio
import json
import sys
import uuid
import warnings
from collections import Counter
from collections.abc import Sequence

import httpx
from tortoise import Tortoise

from app.composition.attendance_cohorts import AttendanceCohortsComposer
from app.contexts.academy.application.zep_nicknames import ZepNicknameRefresher
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
    TortoiseStudentRepository,
)
from app.contexts.access.application.bootstrap import SuperAdminBootstrap, SuperAdminResult
from app.contexts.access.domain.catalog import DEV_POSITION_PERMISSIONS
from app.contexts.attendance.application.hrd_link import HrdLinkService
from app.contexts.attendance.domain.hrd_link import LinkStudent, LinkTrainee, plan_links
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.audit.infrastructure.repositories import TortoiseAuditLogRepository
from app.contexts.identity.application.user_admin import UserAdministration
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.organization.domain.entities import Department, EmployeePosition, Team
from app.contexts.organization.domain.enums import AssignmentScope, DataScope
from app.contexts.organization.infrastructure.repositories import (
    TortoiseBootcampTeamRepository,
    TortoiseDepartmentRepository,
    TortoiseEmployeePositionRepository,
    TortoiseTeamRepository,
)
from app.core.clock import SystemClock
from app.core.config import Settings, get_settings
from app.core.database import build_tortoise_config
from app.core.hrd import build_hrd_client
from app.core.logging import configure_logging
from app.core.notifications import build_mail_sender
from app.core.uow import UnitOfWork
from app.integrations.notifications.mail import MailMessage
from app.shared.errors import AppError, NotFoundError, ServiceUnavailableError
from app.shared.time import business_date


async def create_super_admin(
    email: str, *, settings: Settings, name: str | None = None
) -> SuperAdminResult:
    clock = SystemClock()
    bootstrap = SuperAdminBootstrap(
        users=UserAdministration(TortoiseUserRepository(), clock),
        audit=AuditRecorder(TortoiseAuditLogRepository(), clock),
        uow=UnitOfWork(),
        staff_domain=settings.google_allowed_domain,
    )
    return await bootstrap.run(email, name=name)


# 개발용 조직 데이터 (A62). 마이그레이션에서는 데이터를 넣지 않고 이 명령으로만 넣는다.
DEV_DEPARTMENT = ("교육운영본부", "교육 운영을 총괄하는 본부")
DEV_TEAM = "교육 1팀"
DEV_POSITIONS = (
    ("팀리드", 1, AssignmentScope.COURSE, DataScope.ALL),
    ("운영 매니저", 2, AssignmentScope.COURSE, DataScope.ASSIGNED),
    ("조교", 3, AssignmentScope.COHORT, DataScope.ASSIGNED),
    ("러닝 코치", 4, AssignmentScope.COURSE, DataScope.ASSIGNED),
)
SEEDABLE_ENVIRONMENTS = ("local", "test")


async def seed_dev_org(settings: Settings) -> list[str]:
    """개발 DB에 부서·팀·직위(담당 방식·데이터 범위·권한)를 넣고, 담당 팀이 없는 활성 과정을 팀에
    연결한다.

    여러 번 실행해도 결과가 같다(이름으로 찾고 없을 때만 만든다). 직위의 우선순위·담당 방식·데이터
    범위는 정의대로 맞추고, 권한은 직위에 권한이 하나도 없을 때만 기본 묶음을 넣는다(A87). 이미
    다른 팀에 연결된 과정은 건드리지 않는다. local·test 환경에서만 실행한다.
    """
    if settings.environment not in SEEDABLE_ENVIRONMENTS:
        raise AppError(
            "개발 데이터는 local·test 환경에서만 넣을 수 있습니다.", code="seed_not_allowed"
        )
    departments, teams = TortoiseDepartmentRepository(), TortoiseTeamRepository()
    positions, links = TortoiseEmployeePositionRepository(), TortoiseBootcampTeamRepository()
    lines: list[str] = []
    async with UnitOfWork():
        name, description = DEV_DEPARTMENT
        department = await departments.get_by_name(name)
        if department is None:
            department = Department(name=name, description=description)
            await departments.add(department)
            lines.append(f"부서: {name}을(를) 만들었습니다.")
        team = await teams.find_by_department_and_name(department.id, DEV_TEAM)
        if team is None:
            team = Team(department_id=department.id, name=DEV_TEAM)
            await teams.add(team)
            lines.append(f"팀: {department.name} > {DEV_TEAM}을(를) 만들었습니다.")
        for position_name, priority, scope, data_scope in DEV_POSITIONS:
            position = await positions.get_by_name(position_name)
            if position is None:
                position = EmployeePosition(
                    name=position_name,
                    priority=priority,
                    assignment_scope=scope,
                    data_scope=data_scope,
                )
                await positions.add(position)
                lines.append(f"직위: {position_name}({scope}·{data_scope})을(를) 만들었습니다.")
            elif (position.priority, position.assignment_scope, position.data_scope) != (
                priority,
                scope,
                data_scope,
            ):
                position.update(
                    name=position.name,
                    priority=priority,
                    assignment_scope=scope,
                    data_scope=data_scope,
                )
                await positions.save(position)
                lines.append(
                    f"직위: {position_name}을(를) {priority}·{scope}·{data_scope}로 맞췄습니다."
                )
            if not await positions.permissions_of(position.id):
                await positions.replace_permissions(
                    position.id, DEV_POSITION_PERMISSIONS[position_name]
                )
                lines.append(f"권한: {position_name}에 기본 권한 묶음을 넣었습니다.")
        linked = {link.bootcamp_id for link in await links.list_all()}
        for bootcamp in await TortoiseBootcampRepository().list_active():
            if bootcamp.id not in linked:
                await links.assign(bootcamp.id, team.id)
                lines.append(f"과정: {bootcamp.name}을(를) {DEV_TEAM}에 연결했습니다.")
    return lines or ["바꿀 것이 없습니다 (이미 반영됨)."]


async def fill_zep_nicknames() -> str:
    """모든 기수의 수강생 ZEP 닉네임을 자동 규칙대로 채운다 (decisions T33, 멱등).

    명단 동기화가 끝날 때마다 같은 계산을 하므로, 이 명령은 처음 한 번(기존 수강생 채우기)이나
    동기화 없이 다시 맞출 때만 쓴다.
    """
    clock = SystemClock()
    students, cohorts = TortoiseStudentRepository(), TortoiseCohortRepository()
    bootcamps = TortoiseBootcampRepository()
    refresher = ZepNicknameRefresher(
        students=students,
        cohorts=cohorts,
        bootcamps=bootcamps,
        audit=AuditRecorder(TortoiseAuditLogRepository(), clock),
        clock=clock,
    )
    cohort_ids = [
        c.id for b in await bootcamps.list_all() for c in await cohorts.list_by_bootcamp(b.id)
    ]
    async with UnitOfWork():
        changed = await refresher.refresh(cohort_ids)
    return f"기수 {len(cohort_ids)}개, ZEP 닉네임 {changed}명을 채우거나 바꿨습니다."


async def hrd_check(cohort_id: uuid.UUID, *, link: bool, settings: Settings) -> str:
    """HRD-Net 실제 호출 확인 (decisions T47). 이름·생년월일 같은 개인정보는 출력하지 않는다.

    훈련생 수·자동 연결 결과(--link가 없으면 저장하지 않고 미리 보기)·이번 달 출결 행 수와
    오늘 입실·퇴실 반영 수를 보여 준다. 당일 값이 언제 반영되는지 확인할 때 쓴다.
    """
    clock = SystemClock()
    directory = AttendanceCohortsComposer(AuditRecorder(TortoiseAuditLogRepository(), clock), clock)
    course = await directory.hrd_course(cohort_id)
    if course is None:
        raise NotFoundError("기수에 HRD 과정 ID·회차가 없습니다.", code="hrd_course_missing")
    async with httpx.AsyncClient() as http:
        source = build_hrd_client(settings, http)
        if source is None:
            raise ServiceUnavailableError(
                "HRD-Net 연동이 설정되지 않았습니다.", code="hrd_not_configured"
            )
        trainees = await source.trainees(*course)
        today = business_date(clock.now())
        records = await source.monthly_attendance(*course, today.year, today.month)
        lines = [
            f"드라이버: {settings.hrd_driver}, HRD 과정 {course[0]} {course[1]}회차",
            f"HRD 훈련생 {len(trainees)}명 (생년월일 있음 "
            f"{sum(t.birth_date is not None for t in trainees)}명)",
        ]
        students = await directory.roster(cohort_id)
        if link:
            result = await HrdLinkService(directory=directory, source=source).auto_link(
                cohort_id, actor_id=None
            )
            linked, already = result.linked, result.already_linked
            unlinked = [(u.student_id, u.reason) for u in result.unlinked]
            hrd_only = len(result.hrd_only)
        else:
            plan = plan_links(
                [
                    LinkStudent(s.student_id, s.name, s.birth_date, s.link.hrd_trainee_id)
                    for s in students
                ],
                [LinkTrainee(t.trainee_id, t.name, t.birth_date) for t in trainees],
            )
            linked, already = len(plan.links), plan.already_linked
            unlinked = [(u.student_id, u.reason) for u in plan.unlinked]
            hrd_only = len(plan.hrd_only)
    reasons = Counter(reason for _, reason in unlinked)
    statuses = {s.student_id: s.status for s in students}
    missing_statuses = Counter(statuses[sid] for sid, r in unlinked if r == "not_found")
    lines += [
        f"자동 연결{'' if link else ' (미리 보기, 저장 안 함)'}: "
        f"새로 {linked}명, 이미 {already}명, "
        f"생년월일 없음 {reasons['no_birth_date']}명, 못 찾음 {reasons['not_found']}명, "
        f"여럿 {reasons['ambiguous']}명, HRD에만 {hrd_only}명",
        f"못 찾은 수강생의 수강 상태 {dict(missing_statuses)}",
        f"{today:%Y-%m} 출결 {len(records)}행, 날짜 {len({r.day for r in records})}일"
        + (f", 마지막 {max(r.day for r in records)}" if records else ""),
    ]
    todays = [r for r in records if r.day == today]
    lines.append(
        f"오늘({today}) {len(todays)}행: 입실 {sum(r.entry_minute is not None for r in todays)}명, "
        f"퇴실 {sum(r.exit_minute is not None for r in todays)}명, "
        f"코드 {dict(Counter(r.code or '휴가' for r in todays))}"
    )
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="OZ 백오피스 운영 CLI")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-super-admin", help="이메일로 최고 관리자를 등록한다")
    admin.add_argument("email", help="운영진 Google 계정 이메일")
    admin.add_argument("--name", help="회원이 없을 때 만들 이름 (기본: 이메일 앞부분)")
    commands.add_parser(
        "seed-dev-org",
        help="개발용 부서·팀·직위(권한·데이터 범위)와 과정 담당 팀 (멱등, local·test 전용)",
    )
    commands.add_parser(
        "fill-zep-nicknames",
        help="모든 기수 수강생의 ZEP 닉네임을 자동 규칙대로 채운다 (멱등, decisions T33)",
    )
    hrd = commands.add_parser(
        "hrd-check", help="HRD-Net 출결 API 실제 호출 확인 (개인정보 없이 건수만, T47)"
    )
    hrd.add_argument("cohort_id", type=uuid.UUID, help="기수 ID")
    hrd.add_argument("--link", action="store_true", help="자동 연결을 실제로 저장한다")
    mail = commands.add_parser("send-test-mail", help="현재 MAIL_DRIVER로 테스트 메일을 보낸다")
    mail.add_argument("to", help="받는 주소")
    commands.add_parser(
        "export-openapi",
        help="OpenAPI 스키마를 표준 출력으로 내보낸다 (프론트 타입 생성용, decisions F19)",
    )
    return parser


def export_openapi(settings: Settings) -> str:
    """서버·DB·Redis 없이 앱 정의에서 스키마를 만든다.

    프론트는 이 결과를 `apps/frontend/openapi.json`으로 커밋하고
    `npm run api:gen`으로 타입을 만든다.
    CI는 다시 내보낸 결과와 커밋된 파일을 비교한다.
    """
    from app.main import create_app  # 앱 조립은 이 명령에서만 필요하다

    schema = create_app(settings).openapi()
    return json.dumps(schema, ensure_ascii=False, indent=2) + "\n"


async def send_test_mail(to: str, *, settings: Settings) -> str:
    sender = build_mail_sender(settings)
    await sender.send(
        MailMessage(
            to=to,
            subject=f"[{settings.mail_sender_name}] 메일 발송 설정 확인",
            text="백오피스 메일 발송 설정이 정상입니다.\n"
            "이 메일은 확인용이며 회신하지 않아도 됩니다.",
            html="<p>백오피스 메일 발송 설정이 정상입니다.</p>"
            "<p>이 메일은 확인용이며 회신하지 않아도 됩니다.</p>",
        )
    )
    return f"테스트 메일을 보냈습니다 (드라이버: {settings.mail_driver})."


async def _run(args: argparse.Namespace, settings: Settings) -> str:
    if args.command == "send-test-mail":  # DB가 필요 없다
        return await send_test_mail(args.to, settings=settings)
    await Tortoise.init(config=build_tortoise_config(settings.database_url, with_aerich=False))
    try:
        if args.command == "seed-dev-org":
            return "\n".join(await seed_dev_org(settings))
        if args.command == "fill-zep-nicknames":
            return await fill_zep_nicknames()
        if args.command == "hrd-check":
            return await hrd_check(args.cohort_id, link=args.link, settings=settings)
        result = await create_super_admin(args.email, settings=settings, name=args.name)
        lines = [
            f"최고 관리자: {result.user.email} ({result.user.name})",
            "회원: 새로 만들었습니다. 이 이메일로 Google 로그인하면 연결됩니다."
            if result.user_created
            else "회원: 기존 회원입니다 (승인 상태).",
            "최고 관리자를 켰습니다." if result.role_granted else "이미 최고 관리자입니다.",
        ]
        return "\n".join(lines)
    finally:
        await Tortoise.close_connections()


def main(argv: Sequence[str] | None = None) -> int:
    # 아직 모델이 없는 컨텍스트 모듈(educator, mentoring)에 대한 Tortoise 경고는 CLI 출력에서 숨긴다
    warnings.filterwarnings("ignore", message=r"Module .* has no models")
    args = _parser().parse_args(argv)
    settings = get_settings()
    if args.command == "export-openapi":  # 로그 없이 스키마만 출력한다
        sys.stdout.write(export_openapi(settings))
        return 0
    configure_logging(settings.log_level)  # console 메일 드라이버 출력 등을 보이게 한다
    try:
        print(asyncio.run(_run(args, settings)))
    except AppError as exc:
        print(f"실패: {exc.message} ({exc.code})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

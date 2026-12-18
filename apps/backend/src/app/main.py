"""FastAPI 애플리케이션 팩토리."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from tortoise.contrib.fastapi import RegisterTortoise

from app.api import health, v1
from app.composition.admin_home import AdminHomeComposer
from app.composition.assignment_contracts import AssignmentContractListener
from app.composition.attendance_cohorts import AttendanceCohortsComposer
from app.composition.cohort_summary import CohortSummaryComposer
from app.composition.contract_people import ContractPeopleComposer
from app.composition.discord_cohorts import DiscordCohortLinksComposer
from app.composition.discord_message_context import DiscordMessageContextComposer
from app.composition.discord_task_cohorts import DiscordTaskCohortsComposer
from app.composition.integration_probes import build_integration_probes
from app.composition.member_links import MemberLinksComposer
from app.composition.mentor_cohorts import MentorCohortComposer
from app.composition.student_detail import StudentDetailComposer
from app.contexts.academy.application.catalog import AcademyCatalog
from app.contexts.academy.application.student_claims import StudentClaims
from app.contexts.academy.application.student_queries import StudentQueries
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
    TortoiseStudentRepository,
)
from app.contexts.access.application.grant_source import StaffGrantSource
from app.contexts.audit.application.queries import AuditQueries
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.audit.infrastructure.repositories import TortoiseAuditLogRepository
from app.contexts.discord.application.executions import RUNNABLE
from app.contexts.educator.application.mentor_contracts import MentorContractQueries
from app.contexts.educator.application.mentor_onboarding import MentorOnboarding
from app.contexts.educator.application.mentor_queries import MentorQueries
from app.contexts.educator.infrastructure.repositories import (
    TortoiseEducatorContractRepository,
    TortoiseMentorRepository,
)
from app.contexts.identity.application.auth_service import UserQueries
from app.contexts.identity.application.signup_matching import SignupMatcher
from app.contexts.identity.application.user_admin import UserAdministration
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.mentoring.infrastructure.chat_events import RedisChatEvents
from app.contexts.organization.application.employee_queries import EmployeeQueries
from app.contexts.organization.infrastructure.repositories import (
    TortoiseBootcampStaffRepository,
    TortoiseCohortStaffRepository,
    TortoiseEmployeePositionRepository,
    TortoiseEmployeeRepository,
)
from app.contexts.system.application.recorder import BufferedIntegrationRecorder
from app.contexts.system.infrastructure.repositories import TortoiseIntegrationStatusRepository
from app.core.clock import SystemClock
from app.core.config import Settings, get_settings
from app.core.database import build_tortoise_config
from app.core.errors import register_exception_handlers
from app.core.integration_status import install_sink
from app.core.logging import configure_logging
from app.core.notifications import build_mail_sender, build_sms_sender
from app.core.redis import create_redis
from app.core.storage import build_s3_storage
from app.workers.broker import broker
from app.workers.tasks.attendance import TaskiqAlertKicker
from app.workers.tasks.discord import (
    TaskiqExecutionDispatcher,
    TaskiqTemplateApplicationDispatcher,
)
from app.workers.tasks.mentoring import TaskiqMeetScheduler
from app.workers.tasks.notifications import TaskiqMailDispatcher
from app.workers.tasks.roster import TaskiqRosterSyncDispatcher


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.redis = create_redis(settings.redis_url)
        app.state.chat_events = RedisChatEvents(app.state.redis)  # 채팅 실시간 알림 (A58)
        app.state.http_client = httpx.AsyncClient(timeout=httpx.Timeout(10.0))
        await broker.startup()  # 작업을 보내는 쪽(API)도 브로커 연결이 필요하다
        try:
            async with RegisterTortoise(
                app,
                config=build_tortoise_config(settings.database_url, with_aerich=False),
            ):
                # 외부 연결 최근 성공·실패 기록 (T66): 클라이언트 보고를 모아 따로 저장한다
                recorder = BufferedIntegrationRecorder(TortoiseIntegrationStatusRepository(), clock)
                install_sink(recorder, clock=clock)
                recorder.start()
                try:
                    yield
                finally:
                    install_sink(None)
                    await recorder.stop()
        finally:
            await broker.shutdown()
            await app.state.http_client.aclose()
            await app.state.redis.aclose()

    app = FastAPI(
        title=settings.app_name,
        debug=settings.debug,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.clock = clock = SystemClock()
    app.state.storage = build_s3_storage(settings)
    # 설정 › 외부 연결 점검 (T66): 외부 HTTP 클라이언트는 lifespan에서 만들어지므로 함수로 넘긴다
    app.state.integration_probe_factory = partial(build_integration_probes, settings, clock=clock)
    app.state.mail_sender = build_mail_sender(settings)
    app.state.sms_sender = build_sms_sender(settings)
    # 컨텍스트 간 공개 서비스 연결 (composition root). 다른 컨텍스트의 presentation 의존성이
    # 이 서비스를 쓰되 identity.infrastructure를 직접 import하지 않게 한다.
    app.state.user_queries = UserQueries(TortoiseUserRepository())
    app.state.user_admin = UserAdministration(TortoiseUserRepository(), clock)
    app.state.audit_recorder = AuditRecorder(TortoiseAuditLogRepository(), clock)
    app.state.roster_sync_dispatcher = TaskiqRosterSyncDispatcher()
    app.state.employee_queries = EmployeeQueries(
        TortoiseEmployeeRepository(),
        positions=TortoiseEmployeePositionRepository(),
        bootcamp_staffs=TortoiseBootcampStaffRepository(),
        cohort_staffs=TortoiseCohortStaffRepository(),
    )
    # 권한 출처 (A87): 최고 관리자 필드 + 직위 권한·데이터 범위 + 담당 배정
    app.state.grant_source = StaffGrantSource(app.state.user_queries, app.state.employee_queries)
    app.state.mail_dispatcher = TaskiqMailDispatcher()
    app.state.meet_scheduler = TaskiqMeetScheduler()
    # 가입 자동 매칭(A31)·승인(A33): academy·educator 공개 서비스를 가입 트랜잭션 안에서 쓴다
    app.state.student_claims = StudentClaims(TortoiseStudentRepository())
    app.state.mentor_onboarding = MentorOnboarding(
        contracts=TortoiseEducatorContractRepository(), mentors=TortoiseMentorRepository()
    )
    app.state.signup_matcher = SignupMatcher(
        students=app.state.student_claims,
        mentors=app.state.mentor_onboarding,
    )
    app.state.academy_catalog = AcademyCatalog(
        TortoiseBootcampRepository(), TortoiseCohortRepository()
    )
    # 기수 멘토 배정·멘토 활성화(A35·A36): 멘토링이 educator 멘토를 조회·잠금·활성 변경한다
    app.state.mentor_queries = MentorQueries(TortoiseMentorRepository())
    # 기수 배정의 근거 계약(A110): 배정 확인·정산이 계약을 읽고, 계약 변화가 배정을 정리한다
    app.state.mentor_contracts = MentorContractQueries(TortoiseEducatorContractRepository())
    app.state.contract_listener = AssignmentContractListener(
        audit=app.state.audit_recorder, clock=clock
    )
    # 신청 가능 시간 조회(A37): 그 기수 수강 중인지 확인
    app.state.student_queries = StudentQueries(TortoiseStudentRepository())
    # 전체 회원(A94): 종류별 연결 정보와 비활성화 이력
    app.state.member_links = MemberLinksComposer()
    app.state.cohort_summary = CohortSummaryComposer()
    app.state.mentor_cohorts = MentorCohortComposer()
    app.state.contract_people = ContractPeopleComposer()
    app.state.student_detail = StudentDetailComposer(app.state.student_queries)
    # 디스코드 › 서버의 기수 연결은 학사 서비스로 cohorts.discord_guild_id를 바꾼다 (G4)
    app.state.discord_cohort_links = DiscordCohortLinksComposer(app.state.audit_recorder)
    app.state.attendance_cohorts = AttendanceCohortsComposer(app.state.audit_recorder, clock)
    # 출결 Slack 즉시 알림: ZEP 수신·히스토리 확인·정정 뒤 발송 작업을 바로 깨운다 (T58)
    app.state.attendance_alerts = TaskiqAlertKicker()
    # 메시지 변수의 기수 정보·담당자 태그 (G12·G13)
    app.state.discord_message_contexts = DiscordMessageContextComposer()
    app.state.discord_task_cohorts = DiscordTaskCohortsComposer()
    # 디스코드 실행: 워커로 보내기, 실행기가 있는 작업 종류 (예약 메시지 DB-7b, 역할부여 DB-11)
    app.state.discord_execution_dispatcher = TaskiqExecutionDispatcher()
    app.state.discord_template_application_dispatcher = TaskiqTemplateApplicationDispatcher()
    app.state.discord_runnable = RUNNABLE
    # 운영진 홈 처리할 일(A124)
    app.state.admin_home = AdminHomeComposer(
        cohorts=app.state.academy_catalog, roster=app.state.student_queries
    )
    app.state.audit_queries = AuditQueries(TortoiseAuditLogRepository())

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        # 로그인 잠금·발송 제한(429)의 남은 시간을 프론트가 읽는다 (decisions F21)
        expose_headers=["Retry-After"],
    )
    register_exception_handlers(app)

    app.include_router(health.router)
    app.include_router(v1.router, prefix=settings.api_prefix)
    return app


app = create_app()

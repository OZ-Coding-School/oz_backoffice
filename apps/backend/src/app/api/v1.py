"""/api/v1 라우터 통합. 컨텍스트별 presentation 라우터를 여기서 include한다."""

from fastapi import APIRouter

from app.contexts.academy.presentation.admin_router import router as academy_router
from app.contexts.academy.presentation.me_router import router as my_enrollments_router
from app.contexts.academy.presentation.roster_router import router as roster_router
from app.contexts.access.presentation.admin_home_router import router as admin_home_router
from app.contexts.access.presentation.me_router import router as staff_access_router
from app.contexts.access.presentation.permission_router import router as permission_router
from app.contexts.access.presentation.super_admin_router import router as super_admin_router
from app.contexts.attendance.presentation.connection_router import (
    router as attendance_connection_router,
)
from app.contexts.attendance.presentation.delivery_router import (
    router as attendance_delivery_router,
)
from app.contexts.attendance.presentation.history_router import (
    router as attendance_history_router,
)
from app.contexts.attendance.presentation.live_router import (
    router as attendance_live_router,
)
from app.contexts.attendance.presentation.my_attendance_router import (
    router as attendance_my_attendance_router,
)
from app.contexts.attendance.presentation.notice_router import (
    router as attendance_notice_router,
)
from app.contexts.attendance.presentation.roster_router import (
    router as attendance_roster_router,
)
from app.contexts.attendance.presentation.settings_router import (
    router as attendance_settings_router,
)
from app.contexts.attendance.presentation.slack_events_router import (
    router as attendance_slack_events_router,
)
from app.contexts.attendance.presentation.slack_interactions_router import (
    router as attendance_slack_interactions_router,
)
from app.contexts.attendance.presentation.student_detail_router import (
    router as attendance_student_detail_router,
)
from app.contexts.attendance.presentation.vacation_admin_router import (
    router as attendance_vacation_admin_router,
)
from app.contexts.attendance.presentation.vacation_router import (
    router as attendance_vacation_router,
)
from app.contexts.attendance.presentation.warning_router import (
    router as attendance_warning_router,
)
from app.contexts.discord.presentation.bot_task_router import router as discord_bot_task_router
from app.contexts.discord.presentation.execution_router import router as discord_execution_router
from app.contexts.discord.presentation.guild_resource_router import (
    router as discord_guild_resource_router,
)
from app.contexts.discord.presentation.guild_router import router as discord_guild_router
from app.contexts.discord.presentation.guild_template_router import (
    router as discord_guild_template_router,
)
from app.contexts.discord.presentation.message_template_router import (
    router as discord_message_template_router,
)
from app.contexts.educator.presentation.admin_router import router as contract_router
from app.contexts.educator.presentation.mentor_router import admin_router as mentor_admin_router
from app.contexts.educator.presentation.mentor_router import me_router as mentor_me_router
from app.contexts.identity.presentation.approval_router import admin_router as approval_admin_router
from app.contexts.identity.presentation.approval_router import me_router as member_signup_router
from app.contexts.identity.presentation.member_router import router as member_admin_router
from app.contexts.identity.presentation.password_change_router import (
    me_router as password_change_me_router,
)
from app.contexts.identity.presentation.password_change_router import (
    verify_router as password_change_verify_router,
)
from app.contexts.identity.presentation.password_router import router as password_router
from app.contexts.identity.presentation.router import auth_router, me_router
from app.contexts.identity.presentation.signup_router import router as signup_router
from app.contexts.mentoring.presentation.artifact_router import (
    admin_router as artifact_admin_router,
)
from app.contexts.mentoring.presentation.artifact_router import (
    link_router as artifact_link_router,
)
from app.contexts.mentoring.presentation.artifact_router import router as artifact_router
from app.contexts.mentoring.presentation.assignment_router import (
    admin_router as mentor_assignment_admin_router,
)
from app.contexts.mentoring.presentation.assignment_router import (
    me_router as mentor_assignment_me_router,
)
from app.contexts.mentoring.presentation.availability_router import (
    router as mentor_available_times_router,
)
from app.contexts.mentoring.presentation.balance_router import (
    admin_router as balance_admin_router,
)
from app.contexts.mentoring.presentation.balance_router import me_router as balance_me_router
from app.contexts.mentoring.presentation.chat_router import admin_router as chat_admin_router
from app.contexts.mentoring.presentation.chat_router import me_router as chat_me_router
from app.contexts.mentoring.presentation.chat_router import router as chat_router
from app.contexts.mentoring.presentation.dashboard_router import (
    router as mentoring_dashboard_router,
)
from app.contexts.mentoring.presentation.mentee_router import admin_router as mentee_admin_router
from app.contexts.mentoring.presentation.record_router import (
    admin_router as record_admin_router,
)
from app.contexts.mentoring.presentation.record_router import router as record_router
from app.contexts.mentoring.presentation.request_router import (
    admin_router as request_admin_router,
)
from app.contexts.mentoring.presentation.request_router import me_router as request_me_router
from app.contexts.mentoring.presentation.request_router import router as request_router
from app.contexts.mentoring.presentation.schedule_router import (
    admin_router as mentor_schedule_admin_router,
)
from app.contexts.mentoring.presentation.schedule_router import (
    me_router as mentor_schedule_me_router,
)
from app.contexts.mentoring.presentation.session_router import (
    admin_router as session_admin_router,
)
from app.contexts.mentoring.presentation.session_router import me_router as session_me_router
from app.contexts.mentoring.presentation.session_router import (
    mentor_admin_router as session_mentor_admin_router,
)
from app.contexts.mentoring.presentation.session_router import router as session_router
from app.contexts.mentoring.presentation.settings_router import (
    calendar_router as mentoring_calendar_router,
)
from app.contexts.mentoring.presentation.settings_router import router as mentoring_settings_router
from app.contexts.mentoring.presentation.settlement_router import (
    admin_router as settlement_admin_router,
)
from app.contexts.mentoring.presentation.settlement_router import (
    me_router as settlement_me_router,
)
from app.contexts.mentoring.presentation.student_router import router as student_mentoring_router
from app.contexts.mentoring.presentation.team_router import admin_router as team_admin_router
from app.contexts.mentoring.presentation.team_router import me_router as team_me_router
from app.contexts.organization.presentation.admin_router import (
    router as staff_registration_admin_router,
)
from app.contexts.organization.presentation.org_router import router as organization_router
from app.contexts.organization.presentation.router import router as staff_registration_router
from app.contexts.organization.presentation.staff_router import router as staff_router
from app.contexts.system.presentation.router import router as integration_router

router = APIRouter()
router.include_router(auth_router)
router.include_router(signup_router)
router.include_router(password_router)
router.include_router(password_change_verify_router)
router.include_router(password_change_me_router)
router.include_router(member_signup_router)
router.include_router(member_admin_router)
router.include_router(approval_admin_router)
router.include_router(me_router)
router.include_router(staff_registration_router)
router.include_router(staff_registration_admin_router)
router.include_router(staff_router)
router.include_router(permission_router)
router.include_router(super_admin_router)
router.include_router(staff_access_router)
router.include_router(admin_home_router)
router.include_router(organization_router)
router.include_router(academy_router)
router.include_router(roster_router)
router.include_router(my_enrollments_router)
router.include_router(contract_router)
router.include_router(mentor_me_router)
router.include_router(mentor_admin_router)
router.include_router(mentoring_dashboard_router)
router.include_router(mentoring_settings_router)
router.include_router(mentoring_calendar_router)
router.include_router(mentor_assignment_admin_router)
router.include_router(mentor_assignment_me_router)
router.include_router(mentor_schedule_me_router)
router.include_router(mentor_schedule_admin_router)
router.include_router(mentor_available_times_router)
router.include_router(team_admin_router)
router.include_router(team_me_router)
router.include_router(student_mentoring_router)
router.include_router(balance_admin_router)
router.include_router(balance_me_router)
router.include_router(request_router)
router.include_router(request_me_router)
router.include_router(request_admin_router)
router.include_router(artifact_router)
router.include_router(artifact_link_router)
router.include_router(artifact_admin_router)
router.include_router(record_router)  # 세션 라우터의 /{session_id}보다 먼저
router.include_router(record_admin_router)
router.include_router(session_router)
router.include_router(session_mentor_admin_router)
router.include_router(settlement_admin_router)
router.include_router(settlement_me_router)
router.include_router(session_me_router)
router.include_router(session_admin_router)
router.include_router(mentee_admin_router)
router.include_router(chat_router)
router.include_router(chat_me_router)
router.include_router(chat_admin_router)
router.include_router(attendance_connection_router)
router.include_router(attendance_settings_router)
router.include_router(attendance_roster_router)
router.include_router(attendance_notice_router)
router.include_router(attendance_live_router)
router.include_router(attendance_history_router)
router.include_router(attendance_delivery_router)
router.include_router(attendance_student_detail_router)
router.include_router(attendance_slack_events_router)
router.include_router(attendance_slack_interactions_router)
router.include_router(attendance_warning_router)
router.include_router(attendance_vacation_router)
router.include_router(attendance_my_attendance_router)
router.include_router(attendance_vacation_admin_router)
router.include_router(discord_guild_router)
router.include_router(discord_guild_resource_router)
router.include_router(discord_message_template_router)
router.include_router(discord_bot_task_router)
router.include_router(discord_execution_router)
router.include_router(discord_guild_template_router)
router.include_router(integration_router)

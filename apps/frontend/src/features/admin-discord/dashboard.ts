import { queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

import type { StaffCohort } from "../staff/api";
import { pickableCohorts } from "../staff/current-cohort";

export type BootcampDashboard = components["schemas"]["BootcampDashboardResponse"];
export type BootcampCohortRow = components["schemas"]["BootcampCohortRowResponse"];
export type MessageStats = components["schemas"]["MessageStatsResponse"];
export type RoleStats = components["schemas"]["RoleAutomationStatsResponse"];
export type RoleDay = components["schemas"]["RoleStatsDay"];
export type Upcoming = components["schemas"]["DashboardUpcomingResponse"];
export type UpcomingAutomation = components["schemas"]["UpcomingAutomationResponse"];
export type UpcomingCohortEvent = components["schemas"]["UpcomingCohortEventResponse"];
export type AutomationKind = components["schemas"]["AutomationKind"];
export type CohortEventKind = components["schemas"]["CohortEventKind"];
export type RolePhase = components["schemas"]["RolePhase"];
export type PeriodState = components["schemas"]["PeriodState"];
export type FailureReason = components["schemas"]["ExecutionFailureReason"];

/** 추이 그래프 기간 (F164: 7·14·30일, 기본 14) */
export const DAYS_OPTIONS = [7, 14, 30] as const;
export type DashboardDays = (typeof DAYS_OPTIONS)[number];
export const DEFAULT_DAYS: DashboardDays = 14;
/** 앞으로 일정은 7일 */
export const UPCOMING_DAYS = 7;
/** 기수 대시보드 최근 실행 수 */
export const RECENT_EXECUTIONS = 10;

export const dashboardKeys = {
  all: ["admin-discord", "dashboard"] as const,
  bootcamp: (id: string, days: number) => ["admin-discord", "dashboard", "bootcamp", id, days] as const,
  bootcampRoles: (id: string, days: number) => ["admin-discord", "dashboard", "bootcamp-roles", id, days] as const,
  cohortRoles: (id: string) => ["admin-discord", "dashboard", "cohort-roles", id] as const,
  upcoming: (scope: UpcomingScope) => ["admin-discord", "dashboard", "upcoming", scope.bootcamp, scope.cohort] as const,
  recent: (cohortId: string) => ["admin-discord", "dashboard", "recent", cohortId] as const,
};

/** 과정 대시보드 (DB-10d, G41): 요약·기수별 현황·예약 메시지 성공·실패 */
export const bootcampDashboardQuery = (id: string, days: number) =>
  queryOptions({
    queryKey: dashboardKeys.bootcamp(id, days),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/dashboard/bootcamps/{bootcamp_id}", {
          params: { path: { bootcamp_id: id }, query: { days } },
        }),
      ),
  });

/** 과정의 역할부여 날짜별 추이 (DB-10a) */
export const bootcampRoleStatsQuery = (id: string, days: number) =>
  queryOptions({
    queryKey: dashboardKeys.bootcampRoles(id, days),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/dashboard/role-automation-stats/bootcamps/{bootcamp_id}", {
          params: { path: { bootcamp_id: id }, query: { days } },
        }),
      ),
  });

/** 기수의 역할부여 현황: 숫자·역할 단계 기간·날짜별 (DB-10a) */
export const cohortRoleStatsQuery = (id: string) =>
  queryOptions({
    queryKey: dashboardKeys.cohortRoles(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/dashboard/role-automation-stats/cohorts/{cohort_id}", {
          params: { path: { cohort_id: id } },
        }),
      ),
  });

export interface UpcomingScope {
  bootcamp?: string;
  cohort?: string;
}

/** 앞으로 7일 일정 (과정·기수 필터, G41) */
export const upcomingQuery = (scope: UpcomingScope) =>
  queryOptions({
    queryKey: dashboardKeys.upcoming(scope),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/dashboard/upcoming", {
          params: {
            query: {
              days: UPCOMING_DAYS,
              ...(scope.bootcamp ? { bootcamp_id: scope.bootcamp } : {}),
              ...(scope.cohort ? { cohort_id: scope.cohort } : {}),
            },
          },
        }),
      ),
  });

/** 기수 대상 최근 실행 10건 (작업 무관) */
export const recentExecutionsQuery = (cohortId: string) =>
  queryOptions({
    queryKey: dashboardKeys.recent(cohortId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/executions", {
          params: { query: { cohort_id: cohortId, limit: RECENT_EXECUTIONS, offset: 0 } },
        }),
      ),
  });

// ------------------------------------------------------------------ 선택 기억 (F164)
const SCOPE_KEY = "oz.admin.discord-dashboard-scope";

export interface DashboardScope {
  bootcamp?: string;
  cohort?: string;
}

/** 디스코드 대시보드에서 마지막으로 고른 과정 또는 기수 (멘토링·행정 업무와 따로) */
export function rememberedDashboardScope(): DashboardScope | null {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(SCOPE_KEY) ?? "null");
    if (!raw || typeof raw !== "object") return null;
    const { bootcamp, cohort } = raw as Record<string, unknown>;
    if (typeof cohort === "string") return { cohort };
    if (typeof bootcamp === "string") return { bootcamp };
    return null;
  } catch {
    return null;
  }
}

export function rememberDashboardScope(scope: DashboardScope): void {
  try {
    localStorage.setItem(SCOPE_KEY, JSON.stringify(scope));
  } catch {
    // 저장소를 못 쓰면 기억하지 않는다
  }
}

/** 처음 보여 줄 곳: 기억한 선택(아직 볼 수 있으면) → 진행 중 기수가 있는 첫 과정 → 첫 과정 */
export function defaultDashboardScope(cohorts: readonly StaffCohort[]): DashboardScope | null {
  const list = pickableCohorts(cohorts);
  const remembered = rememberedDashboardScope();
  if (remembered?.cohort && list.some((c) => c.id === remembered.cohort)) return remembered;
  if (remembered?.bootcamp && list.some((c) => c.bootcamp_id === remembered.bootcamp)) return remembered;
  const first = list.find((c) => c.status === "ONGOING") ?? list[0];
  return first ? { bootcamp: first.bootcamp_id } : null;
}

// ------------------------------------------------------------------ 라벨
export const PHASE_LABELS: Record<RolePhase, string> = { BASECAMP: "베이스캠프", COURSE: "과정-기수" };

export const PERIOD_STATE_LABELS: Record<PeriodState, string> = {
  UPCOMING: "예정",
  ACTIVE: "진행 중",
  ENDED: "끝남",
};

export const AUTOMATION_LABELS: Record<AutomationKind, string> = {
  MESSAGE: "예약 메시지",
  ROLE_AUTOMATION: "역할부여",
  ROLE_PERIOD_START: "역할부여 기간 시작",
  ROLE_PHASE_SWITCH: "역할 단계 전환",
  ROLE_PERIOD_END: "역할부여 마지막 날",
};

export const EVENT_LABELS: Record<CohortEventKind, string> = {
  RECRUITMENT_START: "모집 시작",
  START: "개강",
  END: "종강",
};

export const FAILURE_REASON_LABELS: Record<FailureReason, string> = {
  EXPIRED_LATE_PICKUP: "늦게 시작해 만료",
  EXPIRED_UNCLAIMED: "실행되지 않고 만료",
  TIMEOUT_NO_REPORT: "결과 보고 없이 시간 초과",
  BOT_RESTARTED: "실행 중 다시 시작",
  GUILD_NOT_LINKED: "서버 미연결",
  BOT_NOT_IN_GUILD: "봇이 서버에 없음",
  CHANNEL_CREATE_FORBIDDEN: "채널 만들기 권한 없음",
  MESSAGE_SEND_FORBIDDEN: "메시지 보내기 권한 없음",
  DISCORD_FORBIDDEN: "디스코드 권한 없음",
  CRM_BASE_ID_MISSING: "CRM Base ID 없음",
  KDT_ALIAS_MISSING: "과정 별칭 없음",
  EMPLOYMENT_SHEET_ALIAS_MISSING: "취업운영시트 과정명 없음",
  MESSAGE_VALUE_REQUIRED: "메시지 값 없음",
  MESSAGE_TOO_LONG: "메시지가 너무 김",
  MESSAGE_MISSING: "메시지 없음",
  CHANNEL_NOT_FOUND: "채널 없음",
  CHANNEL_NAME_DUPLICATED: "같은 이름 채널이 여럿",
  DISCORD_MESSAGE_REJECTED: "디스코드가 메시지를 거부",
  DISCORD_API_ERROR: "디스코드 오류",
  CHANNEL_HISTORY_UNAVAILABLE: "채널 기록을 못 읽음",
  AIRTABLE_API_ERROR: "Airtable 오류",
  GOOGLE_SHEETS_API_ERROR: "Google Sheets 오류",
  QUEUE_PUBLISH_FAILED: "작업 대기열 오류",
  UNSUPPORTED_TASK_TYPE: "지원하지 않는 작업",
  UNSUPPORTED_GUILD_TYPE: "지원하지 않는 서버",
  GUILD_TASK_NOT_SUPPORTED: "지원하지 않는 서버 작업",
  UNEXPECTED_ERROR: "예상하지 못한 오류",
  UNKNOWN: "알 수 없음",
};

/** 막대 높이 % (최댓값 기준, 0이면 0) */
export function barPercent(value: number, max: number): number {
  return max > 0 ? Math.round((value / max) * 100) : 0;
}

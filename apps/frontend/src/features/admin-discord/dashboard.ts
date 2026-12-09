import { queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

import type { StaffCohort } from "../staff/api";
import { pickableCohorts } from "../staff/current-cohort";

export type BootcampDashboard = components["schemas"]["BootcampDashboardResponse"];
export type DashboardIssue = components["schemas"]["DashboardIssueResponse"];
export type TodayRow = components["schemas"]["TodayRowResponse"];
export type OutcomeTrend = components["schemas"]["OutcomeTrendResponse"];
export type CohortStatusRow = components["schemas"]["CohortStatusRowResponse"];
export type BotRegistration = components["schemas"]["BotRegistrationResponse"];
export type BotState = components["schemas"]["BotState"];
export type IssueKind = components["schemas"]["IssueKind"];
export type Upcoming = components["schemas"]["DashboardUpcomingResponse"];
export type UpcomingAutomation = components["schemas"]["UpcomingAutomationResponse"];
export type UpcomingCohortEvent = components["schemas"]["UpcomingCohortEventResponse"];
export type AutomationKind = components["schemas"]["AutomationKind"];
export type CohortEventKind = components["schemas"]["CohortEventKind"];
export type RolePhase = components["schemas"]["RolePhase"];
export type FailureReason = components["schemas"]["ExecutionFailureReason"];

/** 앞으로 일정은 7일 (F165) */
export const UPCOMING_DAYS = 7;
/** 기수 패널의 최근 실행 수 (F165) */
export const RECENT_EXECUTIONS = 5;

export const dashboardKeys = {
  all: ["admin-discord", "dashboard"] as const,
  bootcamp: (id: string) => ["admin-discord", "dashboard", "bootcamp", id] as const,
  upcoming: (bootcampId: string) => ["admin-discord", "dashboard", "upcoming", bootcampId] as const,
  recent: (cohortId: string) => ["admin-discord", "dashboard", "recent", cohortId] as const,
};

/** 과정 대시보드 (DB-10e, G42): 종료 전 기수 기준 요약·확인할 문제·오늘 실행·14일 추이·기수별 현황 */
export const bootcampDashboardQuery = (id: string) =>
  queryOptions({
    queryKey: dashboardKeys.bootcamp(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/dashboard/bootcamps/{bootcamp_id}", {
          params: { path: { bootcamp_id: id } },
        }),
      ),
  });

/** 앞으로 7일 일정 (과정 필터, G41) */
export const upcomingQuery = (bootcampId: string) =>
  queryOptions({
    queryKey: dashboardKeys.upcoming(bootcampId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/dashboard/upcoming", {
          params: { query: { days: UPCOMING_DAYS, bootcamp_id: bootcampId } },
        }),
      ),
  });

/** 기수 대상 최근 실행 5건 (작업 무관, 기수 패널) */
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

// ------------------------------------------------------------------ 과정 고르기 (F165)
export interface DashboardBootcamp {
  id: string;
  name: string;
  /** 종료 전 기수 (진행 중 먼저) */
  cohorts: StaffCohort[];
  ongoing: number;
}

/** 종료 전 기수(종강일이 오늘 이후)가 있는 과정만. 진행 중 기수가 있는 과정 먼저, 그다음 이름순 */
export function dashboardBootcamps(cohorts: readonly StaffCohort[], today: string): DashboardBootcamp[] {
  const groups = new Map<string, DashboardBootcamp>();
  for (const c of pickableCohorts(cohorts)) {
    if (c.end_date < today) continue;
    const g = groups.get(c.bootcamp_id) ?? { id: c.bootcamp_id, name: c.bootcamp_name, cohorts: [], ongoing: 0 };
    g.cohorts.push(c);
    if (c.start_date <= today) g.ongoing += 1;
    groups.set(c.bootcamp_id, g);
  }
  return [...groups.values()].sort(
    (a, b) => Number(b.ongoing > 0) - Number(a.ongoing > 0) || a.name.localeCompare(b.name),
  );
}

const BOOTCAMP_KEY = "oz.admin.discord-dashboard-bootcamp";

/** 디스코드 대시보드에서 마지막으로 고른 과정 (멘토링·행정 업무와 따로) */
export function rememberedDashboardBootcamp(): string | null {
  try {
    return localStorage.getItem(BOOTCAMP_KEY);
  } catch {
    return null;
  }
}

export function rememberDashboardBootcamp(id: string): void {
  try {
    localStorage.setItem(BOOTCAMP_KEY, id);
  } catch {
    // 저장소를 못 쓰면 기억하지 않는다
  }
}

/** 처음 보여 줄 과정: 기억한 과정(아직 고를 수 있으면) → 진행 중 기수가 있는 첫 과정 → 첫 과정 */
export function defaultDashboardBootcamp(cohorts: readonly StaffCohort[], today: string): string | null {
  const list = dashboardBootcamps(cohorts, today);
  const remembered = rememberedDashboardBootcamp();
  if (remembered && list.some((b) => b.id === remembered)) return remembered;
  return list[0]?.id ?? null;
}

// ------------------------------------------------------------------ 라벨
export const BOT_STATE_LABELS: Record<BotState, string> = {
  REGISTERED: "봇 등록",
  MISSING: "봇 없음",
  UNLINKED: "서버 미연결",
  UNKNOWN: "확인 불가",
};

export const BOT_STATE_VARIANT = {
  REGISTERED: "success",
  MISSING: "warning",
  UNLINKED: "secondary",
  UNKNOWN: "outline",
} as const;

export const ISSUE_KIND_LABELS: Record<IssueKind, string> = {
  FAILED: "실패",
  STALE: "멈춤",
  NOT_READY: "준비 안 됨",
};

export const ISSUE_KIND_VARIANT = { FAILED: "destructive", STALE: "warning", NOT_READY: "secondary" } as const;

export const PHASE_LABELS: Record<RolePhase, string> = { BASECAMP: "베이스캠프", COURSE: "과정-기수" };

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

/** 서울 기준 하루 안 위치 % (0시 = 0, 24시 = 100) — 오늘 실행 줄의 점 */
export function dayPercent(minutesOfDay: number): number {
  return Math.min(100, Math.max(0, (minutesOfDay / (24 * 60)) * 100));
}

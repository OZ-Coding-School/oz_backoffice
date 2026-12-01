import { queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type Dashboard = components["schemas"]["DashboardResponse"];
export type DashboardMentor = components["schemas"]["MentorProgressResponse"];
export type DashboardTodos = components["schemas"]["TodosResponse"];
export type BalanceTotals = components["schemas"]["BalanceTotalsResponse"];

/** 멘토링 대시보드 (A122·A123). `mentorId`는 달력 날짜별 수만 거른다 */
export function dashboardQuery(cohortId: string, month: string, mentorId?: string) {
  return queryOptions({
    queryKey: ["admin-mentoring", "dashboard", cohortId, month, mentorId ?? null] as const,
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/dashboard", {
          params: { path: { cohort_id: cohortId }, query: { month, ...(mentorId ? { mentor_id: mentorId } : {}) } },
        }),
      ),
  });
}

/** 고른 날(KST)의 모든 세션 (기존 운영진 세션 목록 from·to·mentor_id, A123). 이른 순 */
export function daySessionsQuery(cohortId: string, day: string, mentorId?: string) {
  return queryOptions({
    queryKey: ["admin-mentoring", "day-sessions", cohortId, day, mentorId ?? null] as const,
    queryFn: async () => {
      const page = await unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions", {
          params: {
            path: { cohort_id: cohortId },
            query: {
              from: `${day}T00:00:00+09:00`,
              to: `${nextDay(day)}T00:00:00+09:00`,
              limit: 100,
              ...(mentorId ? { mentor_id: mentorId } : {}),
            },
          },
        }),
      );
      return [...page.items].sort((a, b) => a.starts_at.localeCompare(b.starts_at));
    },
  });
}

/** "2026-11-30" → "2026-12-01" (KST 날짜 문자열, UTC 계산으로 시간대 영향 없음) */
export function nextDay(day: string): string {
  const [y, m, d] = day.split("-").map(Number) as [number, number, number];
  return new Date(Date.UTC(y, m - 1, d + 1)).toISOString().slice(0, 10);
}

/** 달력 칸: 그 달 1일이 있는 주의 일요일부터 마지막 날이 있는 주의 토요일까지 (날짜 문자열, 다른 달은 null) */
export function monthGrid(month: string): (string | null)[] {
  const [y, m] = month.split("-").map(Number) as [number, number];
  const first = new Date(Date.UTC(y, m - 1, 1));
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const cells: (string | null)[] = Array.from({ length: first.getUTCDay() }, () => null);
  for (let d = 1; d <= days; d++) cells.push(`${month}-${String(d).padStart(2, "0")}`);
  while (cells.length % 7) cells.push(null);
  return cells;
}

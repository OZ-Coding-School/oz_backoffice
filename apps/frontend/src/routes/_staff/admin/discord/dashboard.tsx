import { createFileRoute, redirect } from "@tanstack/react-router";

import { defaultDashboardScope, DAYS_OPTIONS, type DashboardDays } from "@/features/admin-discord/dashboard";
import { DiscordDashboardPage, type DashboardSearch } from "@/features/admin-discord/components/dashboard-page";
import { staffAccessQuery } from "@/features/staff/api";

const UUID = /^[0-9a-f-]{36}$/i;

/** 디스코드 › 대시보드 (F164·G41). `bootcamp`('과정 전체') 또는 `cohort`, 과정 대시보드 기간 `days`·종료 기수 `ended` */
export const Route = createFileRoute("/_staff/admin/discord/dashboard")({
  validateSearch: (search: Record<string, unknown>): DashboardSearch => {
    const out: DashboardSearch = {};
    if (typeof search.cohort === "string" && UUID.test(search.cohort)) out.cohort = search.cohort;
    else if (typeof search.bootcamp === "string" && UUID.test(search.bootcamp)) out.bootcamp = search.bootcamp;
    if (out.bootcamp) {
      const days = Number(search.days);
      if ((DAYS_OPTIONS as readonly number[]).includes(days)) out.days = days as DashboardDays;
      if (search.ended === true || search.ended === "1" || search.ended === "true") out.ended = true;
    }
    return out;
  },
  beforeLoad: async ({ context, search }) => {
    if (search.cohort || search.bootcamp) return;
    const access = await context.queryClient.ensureQueryData(staffAccessQuery);
    const scope = defaultDashboardScope(access.cohorts);
    if (scope) throw redirect({ to: "/admin/discord/dashboard", search: scope, replace: true });
  },
  component: function Dashboard() {
    return <DiscordDashboardPage search={Route.useSearch()} />;
  },
});

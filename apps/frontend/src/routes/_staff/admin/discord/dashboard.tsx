import { createFileRoute, redirect } from "@tanstack/react-router";

import { defaultDashboardBootcamp } from "@/features/admin-discord/dashboard";
import { DiscordDashboardPage, type DashboardSearch } from "@/features/admin-discord/components/dashboard-page";
import { staffAccessQuery } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";

const UUID = /^[0-9a-f-]{36}$/i;

/** 디스코드 › 대시보드 (F164·F165·G42). 과정 `bootcamp`(상단 선택기), 기수 패널 `cohort` */
export const Route = createFileRoute("/_staff/admin/discord/dashboard")({
  validateSearch: (search: Record<string, unknown>): DashboardSearch => {
    const out: DashboardSearch = {};
    if (typeof search.bootcamp === "string" && UUID.test(search.bootcamp)) {
      out.bootcamp = search.bootcamp;
      if (typeof search.cohort === "string" && UUID.test(search.cohort)) out.cohort = search.cohort;
    }
    return out;
  },
  beforeLoad: async ({ context, search }) => {
    if (search.bootcamp) return;
    const access = await context.queryClient.ensureQueryData(staffAccessQuery);
    const bootcamp = defaultDashboardBootcamp(access.cohorts, formatKst(Date.now(), "yyyy-MM-dd"));
    if (bootcamp) throw redirect({ to: "/admin/discord/dashboard", search: { bootcamp }, replace: true });
  },
  component: function Dashboard() {
    return <DiscordDashboardPage search={Route.useSearch()} />;
  },
});

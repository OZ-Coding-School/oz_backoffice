import { createFileRoute } from "@tanstack/react-router";

import { DashboardPage, type DashboardSearch } from "@/features/admin-mentoring/components/dashboard-page";

const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;
const DAY = /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;

/** 멘토링 > 대시보드 (F106·F107). `month`(없으면 이번 달)·`mentor`(달력 필터)·`date`(고른 날) */
export const Route = createFileRoute("/_staff/admin/cohorts/$cohortId/mentoring/dashboard")({
  validateSearch: (search: Record<string, unknown>): DashboardSearch => {
    const out: DashboardSearch = {};
    if (typeof search.month === "string" && MONTH.test(search.month)) out.month = search.month;
    if (typeof search.mentor === "string" && search.mentor) out.mentor = search.mentor;
    if (typeof search.date === "string" && DAY.test(search.date)) out.date = search.date;
    return out;
  },
  component: function Dashboard() {
    const { cohortId } = Route.useParams();
    return <DashboardPage key={cohortId} cohortId={cohortId} search={Route.useSearch()} />;
  },
});

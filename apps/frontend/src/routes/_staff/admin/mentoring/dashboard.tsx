import { createFileRoute, redirect } from "@tanstack/react-router";

import { cohortOf, fallbackCohortId, type CohortSearch } from "@/features/admin-mentoring/cohort-search";
import { DashboardPage, type DashboardSearch } from "@/features/admin-mentoring/components/dashboard-page";
import { NoCohort } from "@/features/admin-mentoring/components/no-cohort";

const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;
const DAY = /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;

/** 멘토링 > 대시보드 (F106·F107·F108). `cohort`·`month`(없으면 이번 달)·`mentor`(달력 필터)·`date`(고른 날)·`request`(제자리 예약 패널, F110) */
export const Route = createFileRoute("/_staff/admin/mentoring/dashboard")({
  validateSearch: (search: Record<string, unknown>): DashboardSearch & CohortSearch => {
    const out: DashboardSearch & CohortSearch = cohortOf(search);
    if (typeof search.month === "string" && MONTH.test(search.month)) out.month = search.month;
    if (typeof search.mentor === "string" && search.mentor) out.mentor = search.mentor;
    if (typeof search.date === "string" && DAY.test(search.date)) out.date = search.date;
    if (typeof search.request === "string" && search.request) out.request = search.request;
    return out;
  },
  beforeLoad: async ({ context, search }) => {
    if (search.cohort) return;
    const cohort = await fallbackCohortId(context.queryClient);
    if (cohort) throw redirect({ to: "/admin/mentoring/dashboard", search: { ...search, cohort }, replace: true });
  },
  component: function Dashboard() {
    const search = Route.useSearch();
    return search.cohort ? (
      <DashboardPage key={search.cohort} cohortId={search.cohort} search={search} />
    ) : (
      <NoCohort />
    );
  },
});

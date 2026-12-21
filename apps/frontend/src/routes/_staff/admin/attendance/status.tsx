import { createFileRoute, redirect } from "@tanstack/react-router";

import { attendanceLiveQuery } from "@/features/admin-attendance/api";
import { LivePage, type LiveSearch } from "@/features/admin-attendance/components/live-page";
import { cohortOf, fallbackCohortId, type CohortSearch } from "@/features/admin-mentoring/cohort-search";
import { NoCohort } from "@/features/admin-mentoring/components/no-cohort";

/** 출결 > 실시간 현황 (FA-3, F167·F170). 기수 `cohort`, `filter=pending`(확인 필요)·`q`(이름·닉네임) */
export const Route = createFileRoute("/_staff/admin/attendance/status")({
  validateSearch: (search: Record<string, unknown>): LiveSearch & CohortSearch => {
    const out: LiveSearch & CohortSearch = cohortOf(search);
    if (search.filter === "pending") out.filter = "pending";
    if (typeof search.q === "string" && search.q.trim()) out.q = search.q.trim().slice(0, 50);
    return out;
  },
  beforeLoad: async ({ context, search }) => {
    if (search.cohort) return;
    const cohort = await fallbackCohortId(context.queryClient);
    if (cohort) throw redirect({ to: "/admin/attendance/status", search: { ...search, cohort }, replace: true });
  },
  loaderDeps: ({ search }) => ({ cohort: search.cohort }),
  loader: ({ context, deps }) =>
    deps.cohort ? context.queryClient.prefetchQuery(attendanceLiveQuery(deps.cohort)) : undefined,
  component: function AttendanceStatus() {
    const search = Route.useSearch();
    return search.cohort ? (
      <LivePage key={search.cohort} cohortId={search.cohort} search={search} />
    ) : (
      <NoCohort what="출결" />
    );
  },
});

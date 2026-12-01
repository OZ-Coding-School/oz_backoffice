import { createFileRoute, redirect } from "@tanstack/react-router";

import { cohortSettingsQuery } from "@/features/admin-academy/api";
import { cohortOf, fallbackCohortId, type CohortSearch } from "@/features/admin-mentoring/cohort-search";
import { NoCohort } from "@/features/admin-mentoring/components/no-cohort";
import { OneOnOnePage, type OneOnOneSearch } from "@/features/admin-mentoring/components/one-on-one-page";
import { menteesQuery } from "@/features/admin-mentoring/mentees-api";

/** 멘토링 > 1:1 멘토링 (F101·F108·A59). 기수 `cohort`, `q` 이름 검색, `scope=all`이면 수강 상태 전체 */
export const Route = createFileRoute("/_staff/admin/mentoring/one-on-one")({
  validateSearch: (search: Record<string, unknown>): OneOnOneSearch & CohortSearch => {
    const out: OneOnOneSearch & CohortSearch = cohortOf(search);
    if (typeof search.q === "string" && search.q.trim()) out.q = search.q.trim().slice(0, 50);
    if (search.scope === "all") out.scope = "all";
    return out;
  },
  beforeLoad: async ({ context, search }) => {
    if (search.cohort) return;
    const cohort = await fallbackCohortId(context.queryClient);
    if (cohort) throw redirect({ to: "/admin/mentoring/one-on-one", search: { ...search, cohort }, replace: true });
  },
  loaderDeps: ({ search }) => search,
  loader: ({ context, deps }) =>
    deps.cohort
      ? Promise.all([
          context.queryClient.prefetchInfiniteQuery(
            menteesQuery(deps.cohort, deps.q ?? "", deps.scope === "all" ? [] : ["ENROLLED"]),
          ),
          context.queryClient.prefetchQuery(cohortSettingsQuery(deps.cohort)),
        ])
      : undefined,
  component: function OneOnOne() {
    const search = Route.useSearch();
    return search.cohort ? <OneOnOnePage key={search.cohort} cohortId={search.cohort} search={search} /> : <NoCohort />;
  },
});

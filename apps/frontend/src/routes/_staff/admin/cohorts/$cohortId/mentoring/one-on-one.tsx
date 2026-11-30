import { createFileRoute } from "@tanstack/react-router";

import { cohortSettingsQuery } from "@/features/admin-academy/api";
import { OneOnOnePage, type OneOnOneSearch } from "@/features/admin-mentoring/components/one-on-one-page";
import { menteesQuery } from "@/features/admin-mentoring/mentees-api";

/** 멘토링 > 1:1 멘토링 (F101·A59). `q` 이름 검색, `scope=all`이면 수강 상태 전체 (없으면 수강 중) */
export const Route = createFileRoute("/_staff/admin/cohorts/$cohortId/mentoring/one-on-one")({
  validateSearch: (search: Record<string, unknown>): OneOnOneSearch => {
    const out: OneOnOneSearch = {};
    if (typeof search.q === "string" && search.q.trim()) out.q = search.q.trim().slice(0, 50);
    if (search.scope === "all") out.scope = "all";
    return out;
  },
  loaderDeps: ({ search }) => search,
  loader: ({ context, params, deps }) =>
    Promise.all([
      context.queryClient.prefetchInfiniteQuery(
        menteesQuery(params.cohortId, deps.q ?? "", deps.scope === "all" ? [] : ["ENROLLED"]),
      ),
      context.queryClient.prefetchQuery(cohortSettingsQuery(params.cohortId)),
    ]),
  component: function OneOnOne() {
    const { cohortId } = Route.useParams();
    const search = Route.useSearch();
    return <OneOnOnePage key={cohortId} cohortId={cohortId} search={search} />;
  },
});

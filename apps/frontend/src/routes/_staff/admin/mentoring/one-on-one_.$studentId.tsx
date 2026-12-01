import { createFileRoute, redirect } from "@tanstack/react-router";

import { cohortOf, fallbackCohortId, type CohortSearch } from "@/features/admin-mentoring/cohort-search";
import { NoCohort } from "@/features/admin-mentoring/components/no-cohort";
import { OneOnOneDetailPage, type OneOnOneTab } from "@/features/admin-mentoring/components/one-on-one-detail-page";
import { menteeQuery } from "@/features/admin-mentoring/mentees-api";

interface OneOnOneDetailSearch extends CohortSearch {
  tab?: Exclude<OneOnOneTab, "account">;
  /** 예약 패널 (예약 탭) */
  request?: string;
}

/** 멘토링 › 1:1 멘토링 › 수강생 (F101·F108). 기수 `cohort`, 탭 `tab=reservations|chat`(없으면 시간 계좌), 예약 패널 `request` */
export const Route = createFileRoute("/_staff/admin/mentoring/one-on-one_/$studentId")({
  validateSearch: (search: Record<string, unknown>): OneOnOneDetailSearch => {
    const out: OneOnOneDetailSearch = cohortOf(search);
    if (search.tab === "reservations" || search.tab === "chat") out.tab = search.tab;
    if (out.tab === "reservations" && typeof search.request === "string" && search.request)
      out.request = search.request;
    return out;
  },
  beforeLoad: async ({ context, search, params }) => {
    if (search.cohort) return;
    const cohort = await fallbackCohortId(context.queryClient);
    if (cohort)
      throw redirect({
        to: "/admin/mentoring/one-on-one/$studentId",
        params,
        search: { ...search, cohort },
        replace: true,
      });
  },
  loaderDeps: ({ search }) => ({ cohort: search.cohort }),
  loader: ({ context, params, deps }) =>
    deps.cohort ? context.queryClient.prefetchQuery(menteeQuery(deps.cohort, params.studentId)) : undefined,
  component: function OneOnOneDetail() {
    const { studentId } = Route.useParams();
    const { cohort, tab, request } = Route.useSearch();
    return cohort ? (
      <OneOnOneDetailPage
        key={studentId}
        cohortId={cohort}
        studentId={studentId}
        tab={tab ?? "account"}
        request={request}
      />
    ) : (
      <NoCohort />
    );
  },
});

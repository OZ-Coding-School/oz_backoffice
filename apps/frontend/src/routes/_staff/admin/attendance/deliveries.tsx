import { createFileRoute, redirect } from "@tanstack/react-router";

import { DeliveriesPage, type DeliveriesSearch } from "@/features/admin-attendance/components/deliveries-page";
import { deliveriesQuery } from "@/features/admin-attendance/delivery-api";
import { cohortOf, fallbackCohortId, type CohortSearch } from "@/features/admin-mentoring/cohort-search";
import { NoCohort } from "@/features/admin-mentoring/components/no-cohort";

const ID = /^[0-9a-f-]{36}$/;
const STATUSES = ["sent", "failed", "cancelled"] as const;

/** 출결 > 발송 이력 (FA-6, T97). 기수 `cohort`, 탭 `tab=dm`, 상태 `status`, 검색 `q`, 패널 `delivery` */
export const Route = createFileRoute("/_staff/admin/attendance/deliveries")({
  validateSearch: (search: Record<string, unknown>): DeliveriesSearch & CohortSearch => {
    const out: DeliveriesSearch & CohortSearch = cohortOf(search);
    if (search.tab === "dm") out.tab = "dm";
    const status = STATUSES.find((s) => s === search.status);
    if (status) out.status = status;
    if (typeof search.q === "string" && search.q.trim()) out.q = search.q.trim().slice(0, 100);
    if (typeof search.delivery === "string" && ID.test(search.delivery)) out.delivery = search.delivery;
    return out;
  },
  beforeLoad: async ({ context, search }) => {
    if (search.cohort) return;
    const cohort = await fallbackCohortId(context.queryClient);
    if (cohort) throw redirect({ to: "/admin/attendance/deliveries", search: { ...search, cohort }, replace: true });
  },
  loaderDeps: ({ search }) => ({ cohort: search.cohort, tab: search.tab, status: search.status, q: search.q }),
  loader: ({ context, deps }) =>
    deps.cohort
      ? context.queryClient.prefetchInfiniteQuery(
          deliveriesQuery(deps.cohort, deps.tab ?? "slack", deps.status, deps.q ?? ""),
        )
      : undefined,
  component: function AttendanceDeliveries() {
    const search = Route.useSearch();
    return search.cohort ? (
      <DeliveriesPage key={search.cohort} cohortId={search.cohort} search={search} />
    ) : (
      <NoCohort what="출결" />
    );
  },
});

import { createFileRoute, redirect } from "@tanstack/react-router";

import { cohortOf, fallbackCohortId, type CohortSearch } from "@/features/admin-mentoring/cohort-search";
import { NoCohort } from "@/features/admin-mentoring/components/no-cohort";
import { ReservationsPage, type ReservationsSearch } from "@/features/admin-mentoring/components/reservations-page";
import { cohortReservationsQuery } from "@/features/admin-mentoring/team-activity-api";

const TABS = ["pending", "approved", "closed", "unrecorded"] as const;

/** 멘토링 > 예약 관리 (F102·F102-2·F108). 기수 `cohort`, `tab`(없으면 전체)·`q`·`mentor`·`kind=one|team`·`request`(예약 패널) */
export const Route = createFileRoute("/_staff/admin/mentoring/reservations")({
  validateSearch: (search: Record<string, unknown>): ReservationsSearch & CohortSearch => {
    const out: ReservationsSearch & CohortSearch = cohortOf(search);
    if (TABS.includes(search.tab as (typeof TABS)[number])) out.tab = search.tab as ReservationsSearch["tab"];
    if (typeof search.q === "string" && search.q.trim()) out.q = search.q.trim().slice(0, 50);
    if (typeof search.mentor === "string" && search.mentor) out.mentor = search.mentor;
    if (search.kind === "one" || search.kind === "team") out.kind = search.kind;
    if (typeof search.request === "string" && search.request) out.request = search.request;
    return out;
  },
  beforeLoad: async ({ context, search }) => {
    if (search.cohort) return;
    const cohort = await fallbackCohortId(context.queryClient);
    if (cohort) throw redirect({ to: "/admin/mentoring/reservations", search: { ...search, cohort }, replace: true });
  },
  loaderDeps: ({ search }) => ({
    cohort: search.cohort,
    tab: search.tab,
    q: search.q,
    mentor: search.mentor,
    kind: search.kind,
  }),
  loader: ({ context, deps }) =>
    deps.cohort
      ? context.queryClient.prefetchInfiniteQuery(
          cohortReservationsQuery(deps.cohort, {
            tab: deps.tab ?? "all",
            q: deps.q,
            mentorId: deps.mentor,
            kind: deps.kind,
          }),
        )
      : undefined,
  component: function Reservations() {
    const search = Route.useSearch();
    return search.cohort ? (
      <ReservationsPage key={search.cohort} cohortId={search.cohort} search={search} />
    ) : (
      <NoCohort />
    );
  },
});

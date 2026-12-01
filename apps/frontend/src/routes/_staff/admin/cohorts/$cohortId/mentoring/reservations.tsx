import { createFileRoute } from "@tanstack/react-router";

import { ReservationsPage, type ReservationsSearch } from "@/features/admin-mentoring/components/reservations-page";
import { cohortReservationsQuery } from "@/features/admin-mentoring/team-activity-api";

const TABS = ["pending", "approved", "closed", "unrecorded"] as const;

/** 멘토링 > 예약 관리 (F102·F102-2). `tab`(없으면 전체)·`q`·`mentor`·`kind=one|team`·`request`(예약 패널) */
export const Route = createFileRoute("/_staff/admin/cohorts/$cohortId/mentoring/reservations")({
  validateSearch: (search: Record<string, unknown>): ReservationsSearch => {
    const out: ReservationsSearch = {};
    if (TABS.includes(search.tab as (typeof TABS)[number])) out.tab = search.tab as ReservationsSearch["tab"];
    if (typeof search.q === "string" && search.q.trim()) out.q = search.q.trim().slice(0, 50);
    if (typeof search.mentor === "string" && search.mentor) out.mentor = search.mentor;
    if (search.kind === "one" || search.kind === "team") out.kind = search.kind;
    if (typeof search.request === "string" && search.request) out.request = search.request;
    return out;
  },
  loaderDeps: ({ search }) => ({ tab: search.tab, q: search.q, mentor: search.mentor, kind: search.kind }),
  loader: ({ context, params, deps }) =>
    context.queryClient.prefetchInfiniteQuery(
      cohortReservationsQuery(params.cohortId, {
        tab: deps.tab ?? "all",
        q: deps.q,
        mentorId: deps.mentor,
        kind: deps.kind,
      }),
    ),
  component: function Reservations() {
    const { cohortId } = Route.useParams();
    const search = Route.useSearch();
    return <ReservationsPage key={cohortId} cohortId={cohortId} search={search} />;
  },
});

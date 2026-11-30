import { createFileRoute } from "@tanstack/react-router";

import { requireAccount } from "@/features/auth/guards";
import { isReservationTab, myReservationsQuery, type ReservationTab } from "@/features/reservations/api";
import { ReservationsPage } from "@/features/reservations/components/reservations-page";

/** 수강생 내 예약 (F103). 탭은 검색 파라미터 `tab`(upcoming·pending·past·closed, 없으면 다가오는) */
export const Route = createFileRoute("/_member/mentoring/reservations/")({
  validateSearch: (search: Record<string, unknown>): { tab?: ReservationTab } =>
    isReservationTab(search.tab) && search.tab !== "upcoming" ? { tab: search.tab } : {},
  beforeLoad: async ({ context, location }) => {
    await requireAccount(context.queryClient, ["STUDENT"], location);
  },
  loaderDeps: ({ search }) => ({ tab: search.tab ?? "upcoming" }),
  loader: ({ context, deps }) => context.queryClient.prefetchInfiniteQuery(myReservationsQuery(deps.tab)),
  component: function Reservations() {
    const { tab } = Route.useSearch();
    return <ReservationsPage tab={tab ?? "upcoming"} />;
  },
});

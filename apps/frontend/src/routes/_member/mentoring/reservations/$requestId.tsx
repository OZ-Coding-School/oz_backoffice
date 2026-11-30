import { createFileRoute } from "@tanstack/react-router";

import { requireAccount } from "@/features/auth/guards";
import { requestQuery } from "@/features/requests/api";
import type { ReservationDetailTab } from "@/features/reservations/api";
import { ReservationDetailPage } from "@/features/reservations/components/reservation-detail-page";

/** 수강생 예약 상세 (F103). 탭 `tab=request`(신청 내용), 없으면 세션이 있을 때 세션 */
export const Route = createFileRoute("/_member/mentoring/reservations/$requestId")({
  validateSearch: (search: Record<string, unknown>): { tab?: ReservationDetailTab } =>
    search.tab === "request" ? { tab: "request" } : {},
  beforeLoad: async ({ context, location }) => {
    await requireAccount(context.queryClient, ["STUDENT"], location);
  },
  loader: ({ context, params }) => context.queryClient.prefetchQuery(requestQuery(params.requestId)),
  component: function ReservationDetail() {
    const { requestId } = Route.useParams();
    const { tab } = Route.useSearch();
    return <ReservationDetailPage requestId={requestId} tab={tab} />;
  },
});

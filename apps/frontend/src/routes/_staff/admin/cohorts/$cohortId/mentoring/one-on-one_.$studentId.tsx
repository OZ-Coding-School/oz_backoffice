import { createFileRoute } from "@tanstack/react-router";

import { OneOnOneDetailPage, type OneOnOneTab } from "@/features/admin-mentoring/components/one-on-one-detail-page";
import { menteeQuery } from "@/features/admin-mentoring/mentees-api";

interface OneOnOneDetailSearch {
  tab?: Exclude<OneOnOneTab, "account">;
  /** 예약 패널 (예약 탭) */
  request?: string;
}

/** 멘토링 › 1:1 멘토링 › 수강생 (F101). 탭 `tab=reservations|chat` (없으면 시간 계좌), 예약 패널 `request` */
export const Route = createFileRoute("/_staff/admin/cohorts/$cohortId/mentoring/one-on-one_/$studentId")({
  validateSearch: (search: Record<string, unknown>): OneOnOneDetailSearch => {
    const out: OneOnOneDetailSearch = {};
    if (search.tab === "reservations" || search.tab === "chat") out.tab = search.tab;
    if (out.tab === "reservations" && typeof search.request === "string" && search.request)
      out.request = search.request;
    return out;
  },
  loader: ({ context, params }) => context.queryClient.prefetchQuery(menteeQuery(params.cohortId, params.studentId)),
  component: function OneOnOneDetail() {
    const { cohortId, studentId } = Route.useParams();
    const { tab, request } = Route.useSearch();
    return (
      <OneOnOneDetailPage
        key={studentId}
        cohortId={cohortId}
        studentId={studentId}
        tab={tab ?? "account"}
        request={request}
      />
    );
  },
});

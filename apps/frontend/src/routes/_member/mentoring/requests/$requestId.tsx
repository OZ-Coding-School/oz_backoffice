import { createFileRoute, redirect } from "@tanstack/react-router";

/** 예전 신청 상세 → 예약 상세의 신청 내용 탭 (F103) */
export const Route = createFileRoute("/_member/mentoring/requests/$requestId")({
  beforeLoad: ({ params }) => {
    throw redirect({
      to: "/mentoring/reservations/$requestId",
      params: { requestId: params.requestId },
      search: { tab: "request" },
      replace: true,
    });
  },
});

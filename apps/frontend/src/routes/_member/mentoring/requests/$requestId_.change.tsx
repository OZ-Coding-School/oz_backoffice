import { createFileRoute, redirect } from "@tanstack/react-router";

/** 예전 신청 변경 주소 → 예약 변경 (F103) */
export const Route = createFileRoute("/_member/mentoring/requests/$requestId_/change")({
  beforeLoad: ({ params }) => {
    throw redirect({
      to: "/mentoring/reservations/$requestId/change",
      params: { requestId: params.requestId },
      replace: true,
    });
  },
});

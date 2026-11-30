import { createFileRoute, redirect } from "@tanstack/react-router";

/** 예전 신청 내역 (F29) → 내 예약 (F103). 승인 대기·반려/취소 탭은 같은 보기로 */
export const Route = createFileRoute("/_member/mentoring/requests/")({
  beforeLoad: ({ search }) => {
    const tab = (search as { tab?: unknown }).tab;
    throw redirect({
      to: "/mentoring/reservations",
      search: tab === "pending" ? { tab: "pending" } : tab === "closed" ? { tab: "closed" } : {},
      replace: true,
    });
  },
});

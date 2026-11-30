import { createFileRoute, redirect } from "@tanstack/react-router";

/** 예전 진행 기록 (F33) → 내 예약 (F103). 완료·노쇼 탭은 지난 멘토링, 취소는 취소·반려, 나머지는 다가오는 */
export const Route = createFileRoute("/_member/mentoring/sessions/")({
  beforeLoad: ({ search }) => {
    const tab = (search as { tab?: unknown }).tab;
    throw redirect({
      to: "/mentoring/reservations",
      search: tab === "completed" || tab === "no_show" ? { tab: "past" } : tab === "canceled" ? { tab: "closed" } : {},
      replace: true,
    });
  },
});

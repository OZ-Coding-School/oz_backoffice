import { createFileRoute } from "@tanstack/react-router";

import { MONTH_PATTERN } from "@/features/admin-settlements/labels";
import { SettlementsPage, type SettlementsSearch } from "@/features/admin-settlements/components/settlements-page";

const text = (v: unknown) => (typeof v === "string" && v ? v : undefined);

/** 행정 업무 > 멘토링 정산 (F104·F105). 기수 `cohort`(상단 선택기, 필수), 월 `month`(없으면 지난달), 패널 `settlement`, 명세에서 연 예약 패널 `request`(F110) */
export const Route = createFileRoute("/_staff/admin/administration/settlements")({
  validateSearch: (search: Record<string, unknown>): SettlementsSearch => {
    const out: SettlementsSearch = {};
    const cohort = text(search.cohort);
    if (cohort) out.cohort = cohort;
    const month = text(search.month);
    if (month && MONTH_PATTERN.test(month)) out.month = month;
    const settlement = text(search.settlement);
    if (settlement) out.settlement = settlement;
    const request = text(search.request);
    if (settlement && request) out.request = request;
    return out;
  },
  component: function Settlements() {
    return <SettlementsPage search={Route.useSearch()} />;
  },
});

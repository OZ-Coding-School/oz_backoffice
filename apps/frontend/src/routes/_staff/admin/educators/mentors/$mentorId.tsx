import { createFileRoute } from "@tanstack/react-router";

import { mentorQuery } from "@/features/admin-mentors/api";
import { MentorPage } from "@/features/admin-mentors/components/mentor-page";

const MONTH_KEY = /^\d{4}-(0[1-9]|1[0-2])$/;

interface MentorSearch {
  tab?: "assignments" | "schedule" | "contracts";
  /** 일정 탭의 달 ("2026-11", F89) */
  month?: string;
  /** 배정 패널: 배정 id 또는 new (F85) */
  assignment?: string;
  /** 계약 탭에서 제자리로 연 계약 패널 (F110) */
  contract?: string;
}

/** 강사·멘토 > 멘토 상세 (F79·F83). 탭 `tab=assignments|contracts` (없으면 프로필) */
export const Route = createFileRoute("/_staff/admin/educators/mentors/$mentorId")({
  validateSearch: (search: Record<string, unknown>): MentorSearch => {
    const out: MentorSearch = {};
    if (search.tab === "assignments" || search.tab === "schedule" || search.tab === "contracts") out.tab = search.tab;
    if (out.tab === "schedule" && typeof search.month === "string" && MONTH_KEY.test(search.month))
      out.month = search.month;
    if (out.tab === "assignments" && typeof search.assignment === "string" && search.assignment)
      out.assignment = search.assignment;
    if (out.tab === "contracts" && typeof search.contract === "string" && search.contract)
      out.contract = search.contract;
    return out;
  },
  loader: ({ context, params }) => context.queryClient.prefetchQuery(mentorQuery(params.mentorId)),
  component: function Mentor() {
    const { mentorId } = Route.useParams();
    const { tab, assignment, month, contract } = Route.useSearch();
    return (
      <MentorPage
        mentorId={mentorId}
        tab={tab ?? "profile"}
        assignment={assignment}
        month={month}
        contract={contract}
      />
    );
  },
});

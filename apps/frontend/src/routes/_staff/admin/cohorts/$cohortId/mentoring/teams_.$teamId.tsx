import { createFileRoute } from "@tanstack/react-router";

import { TeamPage, type TeamTab } from "@/features/admin-mentoring/components/team-page";
import { teamQuery } from "@/features/admin-mentoring/team-detail-api";

const TABS: TeamTab[] = ["account", "reservations", "chat"];

interface TeamSearch {
  tab?: Exclude<TeamTab, "members">;
  /** 예약 패널 (예약 탭) */
  request?: string;
}

/** 멘토링 › 팀 멘토링 › 팀 상세 (F99·F102). 탭 `tab=account|reservations|chat` (없으면 팀원), 예약 패널 `request` */
export const Route = createFileRoute("/_staff/admin/cohorts/$cohortId/mentoring/teams_/$teamId")({
  validateSearch: (search: Record<string, unknown>): TeamSearch => {
    const out: TeamSearch = {};
    if (TABS.includes(search.tab as TeamTab)) out.tab = search.tab as TeamSearch["tab"];
    if (out.tab === "reservations" && typeof search.request === "string" && search.request)
      out.request = search.request;
    return out;
  },
  loader: ({ context, params }) => context.queryClient.prefetchQuery(teamQuery(params.cohortId, params.teamId)),
  component: function MentoringTeam() {
    const { cohortId, teamId } = Route.useParams();
    const { tab, request } = Route.useSearch();
    return <TeamPage key={teamId} cohortId={cohortId} teamId={teamId} tab={tab ?? "members"} request={request} />;
  },
});

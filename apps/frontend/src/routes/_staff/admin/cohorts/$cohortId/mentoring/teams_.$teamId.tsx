import { createFileRoute } from "@tanstack/react-router";

import { TeamPage, type TeamTab } from "@/features/admin-mentoring/components/team-page";
import { teamQuery } from "@/features/admin-mentoring/team-detail-api";

const TABS: TeamTab[] = ["account", "requests", "sessions", "chat"];

interface TeamSearch {
  tab?: Exclude<TeamTab, "members">;
  /** 신청 패널 (신청 탭) */
  request?: string;
  /** 세션 패널 (세션 탭) */
  session?: string;
}

/** 멘토링 › 팀 관리 › 팀 상세 (F99). 탭 `tab=account|requests|sessions|chat` (없으면 팀원), 패널 `request`·`session` */
export const Route = createFileRoute("/_staff/admin/cohorts/$cohortId/mentoring/teams_/$teamId")({
  validateSearch: (search: Record<string, unknown>): TeamSearch => {
    const out: TeamSearch = {};
    if (TABS.includes(search.tab as TeamTab)) out.tab = search.tab as TeamSearch["tab"];
    if (out.tab === "requests" && typeof search.request === "string" && search.request) out.request = search.request;
    if (out.tab === "sessions" && typeof search.session === "string" && search.session) out.session = search.session;
    return out;
  },
  loader: ({ context, params }) => context.queryClient.prefetchQuery(teamQuery(params.cohortId, params.teamId)),
  component: function MentoringTeam() {
    const { cohortId, teamId } = Route.useParams();
    const { tab, request, session } = Route.useSearch();
    return (
      <TeamPage
        key={teamId}
        cohortId={cohortId}
        teamId={teamId}
        tab={tab ?? "members"}
        request={request}
        session={session}
      />
    );
  },
});

import { createFileRoute } from "@tanstack/react-router";

import { TeamPage } from "@/features/admin-mentoring/components/team-page";
import { teamQuery } from "@/features/admin-mentoring/team-detail-api";

interface TeamSearch {
  tab?: "account";
}

/** 멘토링 › 팀 관리 › 팀 상세 (F99). 탭 `tab=account` (없으면 팀원) */
export const Route = createFileRoute("/_staff/admin/cohorts/$cohortId/mentoring/teams_/$teamId")({
  validateSearch: (search: Record<string, unknown>): TeamSearch => (search.tab === "account" ? { tab: "account" } : {}),
  loader: ({ context, params }) => context.queryClient.prefetchQuery(teamQuery(params.cohortId, params.teamId)),
  component: function MentoringTeam() {
    const { cohortId, teamId } = Route.useParams();
    const { tab } = Route.useSearch();
    return <TeamPage key={teamId} cohortId={cohortId} teamId={teamId} tab={tab ?? "members"} />;
  },
});

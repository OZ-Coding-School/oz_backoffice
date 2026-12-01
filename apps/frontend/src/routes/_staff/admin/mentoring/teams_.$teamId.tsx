import { createFileRoute, redirect } from "@tanstack/react-router";

import { cohortOf, fallbackCohortId, type CohortSearch } from "@/features/admin-mentoring/cohort-search";
import { NoCohort } from "@/features/admin-mentoring/components/no-cohort";
import { TeamPage, type TeamTab } from "@/features/admin-mentoring/components/team-page";
import { teamQuery } from "@/features/admin-mentoring/team-detail-api";

const TABS: TeamTab[] = ["account", "reservations", "chat"];

interface TeamSearch extends CohortSearch {
  tab?: Exclude<TeamTab, "members">;
  /** 예약 패널 (예약 탭) */
  request?: string;
}

/** 멘토링 › 팀 멘토링 › 팀 상세 (F99·F102·F108). 기수 `cohort`, 탭 `tab=account|reservations|chat`(없으면 팀원), 예약 패널 `request` */
export const Route = createFileRoute("/_staff/admin/mentoring/teams_/$teamId")({
  validateSearch: (search: Record<string, unknown>): TeamSearch => {
    const out: TeamSearch = cohortOf(search);
    if (TABS.includes(search.tab as TeamTab)) out.tab = search.tab as TeamSearch["tab"];
    if (out.tab === "reservations" && typeof search.request === "string" && search.request)
      out.request = search.request;
    return out;
  },
  beforeLoad: async ({ context, search, params }) => {
    if (search.cohort) return;
    const cohort = await fallbackCohortId(context.queryClient);
    if (cohort)
      throw redirect({ to: "/admin/mentoring/teams/$teamId", params, search: { ...search, cohort }, replace: true });
  },
  loaderDeps: ({ search }) => ({ cohort: search.cohort }),
  loader: ({ context, params, deps }) =>
    deps.cohort ? context.queryClient.prefetchQuery(teamQuery(deps.cohort, params.teamId)) : undefined,
  component: function MentoringTeam() {
    const { teamId } = Route.useParams();
    const { cohort, tab, request } = Route.useSearch();
    return cohort ? (
      <TeamPage key={teamId} cohortId={cohort} teamId={teamId} tab={tab ?? "members"} request={request} />
    ) : (
      <NoCohort />
    );
  },
});

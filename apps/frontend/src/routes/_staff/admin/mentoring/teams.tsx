import { createFileRoute, redirect } from "@tanstack/react-router";

import { cohortSettingsQuery } from "@/features/admin-academy/api";
import { cohortOf, fallbackCohortId } from "@/features/admin-mentoring/cohort-search";
import { NoCohort } from "@/features/admin-mentoring/components/no-cohort";
import { TeamsPage } from "@/features/admin-mentoring/components/teams-page";
import { teamsQuery } from "@/features/admin-mentoring/teams-api";

/** 멘토링 > 팀 멘토링 (F93·F108·A39·A108). 기수 `cohort` */
export const Route = createFileRoute("/_staff/admin/mentoring/teams")({
  validateSearch: cohortOf,
  beforeLoad: async ({ context, search }) => {
    if (search.cohort) return;
    const cohort = await fallbackCohortId(context.queryClient);
    if (cohort) throw redirect({ to: "/admin/mentoring/teams", search: { cohort }, replace: true });
  },
  loaderDeps: ({ search }) => ({ cohort: search.cohort }),
  loader: ({ context, deps }) =>
    deps.cohort
      ? Promise.all([
          context.queryClient.prefetchQuery(teamsQuery(deps.cohort)),
          context.queryClient.prefetchQuery(cohortSettingsQuery(deps.cohort)),
        ])
      : undefined,
  component: function MentoringTeams() {
    const { cohort } = Route.useSearch();
    return cohort ? <TeamsPage key={cohort} cohortId={cohort} /> : <NoCohort />;
  },
});

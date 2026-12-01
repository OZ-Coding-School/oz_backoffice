import { createFileRoute, redirect } from "@tanstack/react-router";

import { cohortSettingsQuery } from "@/features/admin-academy/api";
import { blockTimesQuery } from "@/features/admin-mentoring/api";
import { cohortOf, fallbackCohortId } from "@/features/admin-mentoring/cohort-search";
import { NoCohort } from "@/features/admin-mentoring/components/no-cohort";
import { SettingsPage } from "@/features/admin-mentoring/components/settings-page";

/** 멘토링 > 멘토링 설정 (F90·F108·A34·A37). 기수 `cohort` */
export const Route = createFileRoute("/_staff/admin/mentoring/settings")({
  validateSearch: cohortOf,
  beforeLoad: async ({ context, search }) => {
    if (search.cohort) return;
    const cohort = await fallbackCohortId(context.queryClient);
    if (cohort) throw redirect({ to: "/admin/mentoring/settings", search: { cohort }, replace: true });
  },
  loaderDeps: ({ search }) => ({ cohort: search.cohort }),
  loader: ({ context, deps }) =>
    deps.cohort
      ? Promise.all([
          context.queryClient.prefetchQuery(cohortSettingsQuery(deps.cohort)),
          context.queryClient.prefetchQuery(blockTimesQuery(deps.cohort)),
        ])
      : undefined,
  component: function MentoringSettings() {
    const { cohort } = Route.useSearch();
    return cohort ? <SettingsPage key={cohort} cohortId={cohort} /> : <NoCohort />;
  },
});

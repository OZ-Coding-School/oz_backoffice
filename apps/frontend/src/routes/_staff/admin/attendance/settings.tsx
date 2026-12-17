import { createFileRoute, redirect } from "@tanstack/react-router";

import { attendanceSettingsQuery } from "@/features/admin-attendance/api";
import { SettingsPage } from "@/features/admin-attendance/components/settings-page";
import { fallbackCohortId } from "@/features/admin-mentoring/cohort-search";
import { NoCohort } from "@/features/admin-mentoring/components/no-cohort";

interface AttendanceSettingsSearch {
  cohort?: string;
  panel?: "changes";
}

/** 출결 > 출결 설정 (FA-1, F167·F169). 기수 `cohort`, 변경 이력 패널 `panel=changes` */
export const Route = createFileRoute("/_staff/admin/attendance/settings")({
  validateSearch: (search: Record<string, unknown>): AttendanceSettingsSearch => ({
    ...(typeof search.cohort === "string" && search.cohort ? { cohort: search.cohort } : {}),
    ...(search.panel === "changes" ? { panel: "changes" as const } : {}),
  }),
  beforeLoad: async ({ context, search }) => {
    if (search.cohort) return;
    const cohort = await fallbackCohortId(context.queryClient);
    if (cohort) throw redirect({ to: "/admin/attendance/settings", search: { cohort }, replace: true });
  },
  loaderDeps: ({ search }) => ({ cohort: search.cohort }),
  loader: ({ context, deps }) =>
    deps.cohort ? context.queryClient.prefetchQuery(attendanceSettingsQuery(deps.cohort)) : undefined,
  component: function AttendanceSettings() {
    const { cohort, panel } = Route.useSearch();
    const navigate = Route.useNavigate();
    if (!cohort) return <NoCohort what="출결" />;
    return (
      <SettingsPage
        key={cohort}
        cohortId={cohort}
        changesOpen={panel === "changes"}
        onChangesOpen={(open) =>
          void navigate({ search: (s) => ({ cohort: s.cohort, ...(open ? { panel: "changes" as const } : {}) }) })
        }
      />
    );
  },
});

import { createFileRoute, redirect } from "@tanstack/react-router";

import { StudentAttendancePage, type StudentSearch } from "@/features/admin-attendance/components/student-page";
import { monthOf } from "@/features/admin-attendance/student";
import { studentMonthQuery } from "@/features/admin-attendance/student-api";

const DATE = /^\d{4}-\d{2}-\d{2}$/;
const MONTH = /^\d{4}-\d{2}$/;
const ID = /^[0-9a-f-]{36}$/;

/**
 * 출결 > 수강생 출결 상세 (FA-4, F167·T70). 기수 `cohort`(필수), 달력 `month`, 고른 날 `date`,
 * 탭 `tab`(breaks·corrections), 히스토리 `check=pending`, 패널 `history`·`correction`·`panel=link`
 */
export const Route = createFileRoute("/_staff/admin/attendance/students/$studentId")({
  validateSearch: (search: Record<string, unknown>): StudentSearch => {
    const out: StudentSearch = { cohort: typeof search.cohort === "string" ? search.cohort : "" };
    if (typeof search.month === "string" && MONTH.test(search.month)) out.month = search.month;
    if (typeof search.date === "string" && DATE.test(search.date)) out.date = search.date;
    if (search.tab === "breaks" || search.tab === "corrections") out.tab = search.tab;
    if (search.check === "pending") out.check = "pending";
    if (typeof search.history === "string" && ID.test(search.history)) out.history = search.history;
    if (typeof search.correction === "string" && ID.test(search.correction)) out.correction = search.correction;
    if (search.panel === "link") out.panel = "link";
    return out;
  },
  beforeLoad: ({ search }) => {
    if (!search.cohort) throw redirect({ to: "/admin/attendance/status", search: {}, replace: true });
  },
  loaderDeps: ({ search }) => ({ cohort: search.cohort, month: monthOf(search) }),
  loader: ({ context, deps, params }) =>
    context.queryClient.prefetchQuery(studentMonthQuery(deps.cohort, params.studentId, deps.month)),
  component: function StudentAttendance() {
    const search = Route.useSearch();
    const { studentId } = Route.useParams();
    return <StudentAttendancePage key={`${search.cohort}-${studentId}`} studentId={studentId} search={search} />;
  },
});

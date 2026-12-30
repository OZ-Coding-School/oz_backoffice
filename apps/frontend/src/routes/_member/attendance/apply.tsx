import { createFileRoute } from "@tanstack/react-router";

import { requireAccount } from "@/features/auth/guards";
import { VacationApplyPage } from "@/features/vacation-apply/components/apply-page";
import type { FormStep, VacationStep } from "@/features/vacation-apply/steps";

const STEPS: readonly VacationStep[] = ["kind", "dates", "reason", "confirm", "done"];

/** 출결 › 신청하기 (V19): 단계는 `step`(첫 단계는 생략), 완료는 `step=done&id=` */
export const Route = createFileRoute("/_member/attendance/apply")({
  validateSearch: (search: Record<string, unknown>): { step?: Exclude<VacationStep, "kind">; id?: string } => {
    const step = STEPS.find((s) => s === search.step);
    return {
      ...(step && step !== "kind" ? { step } : {}),
      ...(typeof search.id === "string" ? { id: search.id } : {}),
    };
  },
  beforeLoad: async ({ context, location }) => ({
    me: await requireAccount(context.queryClient, ["STUDENT"], location),
  }),
  component: function AttendanceApply() {
    const { step, id } = Route.useSearch();
    const { me } = Route.useRouteContext();
    return (
      <VacationApplyPage userId={me.id} step={step ?? ("kind" satisfies FormStep)} {...(id ? { requestId: id } : {})} />
    );
  },
});

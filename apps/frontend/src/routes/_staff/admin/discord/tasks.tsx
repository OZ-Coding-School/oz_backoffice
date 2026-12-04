import { createFileRoute } from "@tanstack/react-router";

import { KIND_ORDER, type ExecutionStatus, type TaskKind } from "@/features/admin-discord/bot-tasks";

const EXECUTION_STATUSES: ExecutionStatus[] = ["PENDING", "IN_PROGRESS", "COMPLETED", "FAILED", "CANCELED"];
import { WIZARD_STEPS, type WizardStep } from "@/features/admin-discord/task-draft";
import { BotTasksPage, type BotTasksSearch } from "@/features/admin-discord/components/bot-tasks-page";

/** 디스코드 › 봇 작업 (FD-4a·F126). 종류 탭 `type`, 켜짐 `active`, 검색 `q`, 작업 패널 `task`(`new`는 등록), 패널 탭 `tab`, 등록·수정 단계 `step`(F127), 실행 이력 상태·기수 `run_status`·`run_cohort`(F129) */
export const Route = createFileRoute("/_staff/admin/discord/tasks")({
  validateSearch: (search: Record<string, unknown>): BotTasksSearch => {
    const out: BotTasksSearch = {};
    if (KIND_ORDER.includes(search.type as TaskKind)) out.type = search.type as TaskKind;
    if (search.active === "on" || search.active === "off") out.active = search.active;
    if (typeof search.q === "string" && search.q.trim()) out.q = search.q.trim().slice(0, 50);
    const task = search.task === "new" ? "new" : typeof search.task === "string" ? Number(search.task) : search.task;
    if (task === "new" || (typeof task === "number" && Number.isSafeInteger(task) && task > 0)) out.task = task;
    if (typeof out.task === "number" && (search.tab === "targets" || search.tab === "executions")) out.tab = search.tab;
    if (out.task !== undefined && WIZARD_STEPS.includes(search.step as WizardStep))
      out.step = search.step as WizardStep;
    if (out.tab === "executions") {
      if (EXECUTION_STATUSES.includes(search.run_status as ExecutionStatus))
        out.run_status = search.run_status as ExecutionStatus;
      if (typeof search.run_cohort === "string" && /^[0-9a-f-]{36}$/i.test(search.run_cohort))
        out.run_cohort = search.run_cohort;
    }
    return out;
  },
  component: function BotTasks() {
    return <BotTasksPage search={Route.useSearch()} />;
  },
});

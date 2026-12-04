import { createFileRoute } from "@tanstack/react-router";

import { KIND_ORDER, type TaskKind } from "@/features/admin-discord/bot-tasks";
import { BotTasksPage, type BotTasksSearch } from "@/features/admin-discord/components/bot-tasks-page";

/** 디스코드 › 봇 작업 (FD-4a·F126). 종류 탭 `type`, 켜짐 `active`, 검색 `q`, 작업 패널 `task`, 패널 탭 `tab` */
export const Route = createFileRoute("/_staff/admin/discord/tasks")({
  validateSearch: (search: Record<string, unknown>): BotTasksSearch => {
    const out: BotTasksSearch = {};
    if (KIND_ORDER.includes(search.type as TaskKind)) out.type = search.type as TaskKind;
    if (search.active === "on" || search.active === "off") out.active = search.active;
    if (typeof search.q === "string" && search.q.trim()) out.q = search.q.trim().slice(0, 50);
    const task = typeof search.task === "string" ? Number(search.task) : search.task;
    if (typeof task === "number" && Number.isSafeInteger(task) && task > 0) out.task = task;
    if (out.task && (search.tab === "targets" || search.tab === "executions")) out.tab = search.tab;
    return out;
  },
  component: function BotTasks() {
    return <BotTasksPage search={Route.useSearch()} />;
  },
});

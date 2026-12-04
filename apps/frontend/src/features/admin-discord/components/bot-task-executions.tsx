import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { ChevronDown } from "lucide-react";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { errorText } from "@/features/admin-org/text";
import { hasPermissionIn, staffAccessQuery } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { cohortLabel } from "../api";
import { isRunning, progressOf, progressText, resultLines } from "../bot-task-targets";
import {
  EXECUTION_STATUS_LABELS,
  FAILURE_CATEGORY_LABELS,
  type BotTaskDetail,
  type Execution,
  type ExecutionStatus,
} from "../bot-tasks";
import { executionCountsQuery, executionsQuery, memberGroups, useCancelExecution } from "../executions";
import { ExecutionBadge } from "./bot-task-parts";
import type { BotTasksSearch } from "./bot-tasks-page";
import { DiscordMessage } from "./discord-message";

const MANAGE = "discord.task.manage";
const ALL_COHORTS = "__all__";
const STATUS_ORDER: ExecutionStatus[] = ["PENDING", "IN_PROGRESS", "COMPLETED", "FAILED", "CANCELED"];
const COUNT_KEY = {
  PENDING: "pending",
  IN_PROGRESS: "in_progress",
  COMPLETED: "completed",
  FAILED: "failed",
  CANCELED: "canceled",
} as const;
const at = (v: string) => formatKst(v, "yyyy. M. d. (EEE) HH:mm:ss");

/**
 * 실행 이력 탭 (F129): 이 작업의 실행 전부를 최신순 무한 스크롤로.
 * 상태(+ 건수)·기수(대상이 둘 이상일 때)로 거르고, 행을 누르면 그 자리에서 펼쳐 상세·[취소](대기 중만).
 */
export function ExecutionsTab({ task: t, search }: { task: BotTaskDetail; search: BotTasksSearch }) {
  const navigate = useNavigate();
  const status = search.run_status;
  const cohortId = search.run_cohort;
  const list = useInfiniteQuery(
    executionsQuery({ taskId: t.id, ...(status ? { status } : {}), ...(cohortId ? { cohortId } : {}) }),
  );
  const counts = useQuery(executionCountsQuery(t.id, cohortId));
  const [open, setOpen] = useState<string | null>(null);
  const go = (patch: Partial<BotTasksSearch>) =>
    void navigate({ to: "/admin/discord/tasks", search: { ...search, ...patch }, replace: true });

  const c = counts.data;
  const label = (s: ExecutionStatus | "ALL") => {
    const n = c ? (s === "ALL" ? c.total : c[COUNT_KEY[s]]) : null;
    const name = s === "ALL" ? "전체" : EXECUTION_STATUS_LABELS[s];
    return n === null ? name : `${name} ${n}`;
  };
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const total = list.data?.pages[0]?.total ?? 0;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <Segmented
          label="실행 상태"
          value={status ?? "ALL"}
          onChange={(v) => go({ run_status: v === "ALL" ? undefined : v })}
          options={(["ALL", ...STATUS_ORDER] as const).map((s) => ({ value: s, label: label(s) }))}
        />
        <div className="flex-1" />
        {t.target_type === "COHORT" && t.targets.length > 1 ? (
          <Select
            value={cohortId ?? ALL_COHORTS}
            onValueChange={(v) => go({ run_cohort: v === ALL_COHORTS ? undefined : v })}
          >
            <SelectTrigger aria-label="기수" className="w-48">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL_COHORTS}>모든 기수</SelectItem>
              {t.targets.map((g) => (
                <SelectItem key={g.cohort.id} value={g.cohort.id}>
                  {cohortLabel(g.cohort)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : null}
      </div>

      {list.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : list.isError ? (
        <ErrorState onRetry={() => void list.refetch()} />
      ) : !items.length ? (
        <p className="py-6 text-center text-body text-muted-foreground">
          {status || cohortId ? "조건에 맞는 실행이 없어요." : "아직 실행한 적이 없어요."}
        </p>
      ) : (
        <>
          <ul
            aria-label="실행 이력"
            className="flex flex-col divide-y divide-border overflow-hidden rounded-xl border border-border bg-card"
          >
            {items.map((e) => (
              <ExecutionRow
                key={e.id}
                execution={e}
                task={t}
                open={open === e.id}
                onToggle={() => setOpen((x) => (x === e.id ? null : e.id))}
              />
            ))}
          </ul>
          {list.hasNextPage ? (
            <LoadMore
              loading={list.isFetchingNextPage}
              label="실행 이력을 더 불러오는 중…"
              onVisible={() => void list.fetchNextPage()}
            />
          ) : (
            <p className="text-center text-caption text-muted-foreground">{`${total}건을 모두 봤어요`}</p>
          )}
        </>
      )}
    </div>
  );
}

function ExecutionRow({
  execution: e,
  task: t,
  open,
  onToggle,
}: {
  execution: Execution;
  task: BotTaskDetail;
  open: boolean;
  onToggle: () => void;
}) {
  const where = e.cohort ? cohortLabel(e.cohort) : "수료생 서버";
  const when = e.scheduled_at ?? e.created_at ?? "";
  return (
    <li aria-label={`${formatKst(when, "MM.dd HH:mm")} ${where}`}>
      <button
        type="button"
        aria-expanded={open}
        onClick={onToggle}
        className="grid w-full grid-cols-[150px_minmax(0,1fr)_150px_72px_20px] items-center gap-3 px-4 py-2.5 text-left text-body outline-none hover:bg-muted/40 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
      >
        <span className="tabular-nums">{formatKst(when, "MM.dd (EEE) HH:mm")}</span>
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate">{where}</span>
          {e.dry_run ? <Badge variant="outline">dry run</Badge> : null}
          {e.failure_category ? (
            <span className="truncate text-caption text-muted-foreground">
              {FAILURE_CATEGORY_LABELS[e.failure_category]}
            </span>
          ) : null}
        </span>
        <span className="truncate text-caption text-muted-foreground">
          {e.execution_by === "USER" ? `수동${e.executed_by ? ` · ${e.executed_by.name}` : ""}` : "자동"}
        </span>
        <span className="justify-self-end">
          <ExecutionBadge status={e.status} />
        </span>
        <ChevronDown
          aria-hidden
          className={cn("size-4 text-muted-foreground transition-transform", open && "rotate-180")}
        />
      </button>
      {open ? <ExecutionDetail execution={e} task={t} /> : null}
    </li>
  );
}

/** 펼친 상세: 시각·요청자, 진행 단계, 결과 요약·실패 멤버, 보낸 메시지, 실패 사유, [취소] */
function ExecutionDetail({ execution: e, task: t }: { execution: Execution; task: BotTaskDetail }) {
  const access = useQuery(staffAccessQuery);
  const cancel = useCancelExecution();
  const [error, setError] = useState<string | null>(null);
  const a = access.data;
  const canManage =
    !!a &&
    (e.cohort
      ? hasPermissionIn(a, MANAGE, e.cohort)
      : a.is_super_admin || a.permissions.some((p) => p.code === MANAGE && p.is_global));
  const progress = progressOf(e);
  const lines = resultLines(e);
  const groups = memberGroups(e.result);

  const onCancel = async () => {
    setError(null);
    try {
      await cancel.mutateAsync(e.id);
      toast.success("대기 중인 실행을 취소했어요");
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <div
      aria-label="실행 상세"
      role="region"
      className="flex flex-col gap-3 border-t border-border bg-muted/30 px-4 py-4"
    >
      <dl className="grid grid-cols-[minmax(112px,max-content)_minmax(0,1fr)] gap-x-8 gap-y-1.5 text-body">
        {e.scheduled_at ? <Row label="예정">{at(e.scheduled_at)}</Row> : null}
        {e.started_at ? <Row label="시작">{at(e.started_at)}</Row> : null}
        {e.finished_at ? <Row label="끝남">{at(e.finished_at)}</Row> : null}
        <Row label="요청">
          {e.execution_by === "USER" ? `수동 실행${e.executed_by ? ` · ${e.executed_by.name}` : ""}` : "정기 실행"}
          {e.notify_nickname ? " · 닉네임 안내 DM" : ""}
        </Row>
        {e.attempt > 1 ? <Row label="시도">{`${e.attempt}번째 (멈춘 뒤 이어서 실행)`}</Row> : null}
        {isRunning(e.status) && progress ? <Row label="진행">{progressText(progress)}</Row> : null}
        {lines.map(([label, value]) => (
          <Row key={label} label={label}>
            <span className="tabular-nums">{value}</span>
          </Row>
        ))}
      </dl>

      {groups.length ? (
        <div className="flex flex-col gap-2">
          {groups.map((g) => (
            <section key={g.key} aria-label={g.label} className="flex flex-col gap-1">
              <h4 className="text-caption-strong text-muted-foreground">
                {`${g.label} ${g.members.length + g.more}명`}
              </h4>
              <ul className="flex flex-wrap gap-1.5">
                {g.members.map((m, i) => (
                  <li
                    key={`${m.name}-${i}`}
                    title={m.reason ?? undefined}
                    className="rounded-md bg-card px-2 py-0.5 text-caption text-foreground ring-1 ring-border ring-inset"
                  >
                    {m.name}
                    {m.reason ? <span className="text-muted-foreground"> · {m.reason}</span> : null}
                  </li>
                ))}
                {g.more ? <li className="px-1 py-0.5 text-caption text-muted-foreground">{`외 ${g.more}명`}</li> : null}
              </ul>
            </section>
          ))}
        </div>
      ) : null}

      {t.task_type === "RESERVATION_MESSAGE" && e.message_body ? (
        <div className="flex flex-col gap-1.5">
          <span className="text-caption-strong text-muted-foreground">
            {e.status === "COMPLETED" ? "보낸 메시지" : "보낼 메시지"}
          </span>
          <DiscordMessage body={e.message_body} at={e.finished_at ?? e.scheduled_at ?? e.created_at ?? new Date(0)} />
        </div>
      ) : null}

      {e.status === "FAILED" || e.status === "CANCELED" ? (
        <Alert
          variant={e.status === "FAILED" ? "error" : "info"}
          title={
            e.failure_category
              ? `${FAILURE_CATEGORY_LABELS[e.failure_category]} 문제로 실패했어요`
              : e.status === "CANCELED"
                ? "취소된 실행이에요"
                : "실패했어요"
          }
          {...(e.error_message ? { description: e.error_message } : {})}
        />
      ) : null}
      {error ? <Alert variant="error" title={error} /> : null}
      {e.status === "PENDING" && canManage ? (
        <div className="flex justify-end">
          <Button variant="outline" size="sm" disabled={cancel.isPending} onClick={() => void onCancel()}>
            실행 취소
          </Button>
        </div>
      ) : null}
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="whitespace-nowrap text-muted-foreground">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}

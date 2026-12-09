import { Link } from "@tanstack/react-router";
import { Activity, AlertTriangle, Bot, CheckCircle2, ListChecks, TrendingUp } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { StatTile } from "@/components/stat-tile";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { EXECUTION_STATUS_LABELS, FAILURE_CATEGORY_LABELS, KIND_LABELS, type ExecutionStatus } from "../bot-tasks";
import {
  BOT_STATE_LABELS,
  dayPercent,
  FAILURE_REASON_LABELS,
  ISSUE_KIND_LABELS,
  ISSUE_KIND_VARIANT,
  type BootcampDashboard,
  type DashboardIssue,
  type OutcomeTrend,
  type TodayRow,
} from "../dashboard";
import { KindBadge } from "./bot-task-parts";
import { DailyBars, DashCard } from "./dashboard-parts";

// ------------------------------------------------------------------ 요약 (F165)
/** 요약 3칸: 봇 등록 현황 · 오늘 작업 · 확인 필요. 권한이 없는 칸은 빼고 남은 칸만 */
export function SummaryTiles({ summary }: { summary: BootcampDashboard["summary"] }) {
  const { bot, today, issue_count: issues } = summary;
  const tiles = [
    bot ? (
      <StatTile
        key="bot"
        icon={Bot}
        label="봇 등록 현황"
        value={
          <>
            {bot.registered}
            <span className="text-body text-muted-foreground"> / {bot.cohorts.total}기수</span>
          </>
        }
        hint={botHint(bot)}
      />
    ) : null,
    today ? (
      <StatTile
        key="today"
        icon={Activity}
        label="오늘 작업"
        value={
          <>
            {today.completed}
            <span className="text-body text-muted-foreground">
              {" "}
              / {today.completed + today.failed + today.running + today.scheduled}건 완료
            </span>
          </>
        }
        hint={[
          today.failed ? `실패 ${today.failed}` : null,
          today.running ? `진행 중 ${today.running}` : null,
          `남은 예정 ${today.scheduled}`,
        ]
          .filter(Boolean)
          .join(" · ")}
        {...(today.failed ? { valueClassName: "text-destructive-text" } : {})}
      />
    ) : null,
    issues !== null ? (
      <StatTile
        key="issues"
        icon={issues ? AlertTriangle : CheckCircle2}
        label="확인 필요"
        value={issues ? `${issues}건` : "없음"}
        hint={issues ? "아래 '확인할 문제'에서 바로 고칠 곳으로 갈 수 있어요" : "실패·멈춤·준비 안 된 작업이 없어요"}
        {...(issues ? { valueClassName: "text-destructive-text" } : {})}
      />
    ) : null,
  ].filter(Boolean);
  if (tiles.length === 0) return null;
  return (
    <div className={cn("grid gap-4", tiles.length === 3 ? "grid-cols-3" : tiles.length === 2 ? "grid-cols-2" : "")}>
      {tiles}
    </div>
  );
}

function botHint(bot: NonNullable<BootcampDashboard["summary"]["bot"]>): string {
  const stages = [
    bot.cohorts.in_progress ? `진행 중 ${bot.cohorts.in_progress}` : null,
    bot.cohorts.recruiting ? `모집·베이스캠프 ${bot.cohorts.recruiting}` : null,
    bot.cohorts.preparing ? `준비 ${bot.cohorts.preparing}` : null,
  ].filter(Boolean);
  const problems = [
    bot.unlinked ? `${BOT_STATE_LABELS.UNLINKED} ${bot.unlinked}` : null,
    bot.missing ? `${BOT_STATE_LABELS.MISSING} ${bot.missing}` : null,
    bot.unknown ? `${BOT_STATE_LABELS.UNKNOWN} ${bot.unknown}` : null,
  ].filter(Boolean);
  return [stages.join(" · ") || "종료 전 기수 없음", problems.join(" · ")].filter(Boolean).join(" — ");
}

// ------------------------------------------------------------------ 확인할 문제 (F165)
export function IssuesCard({ issues }: { issues: DashboardIssue[] }) {
  return (
    <DashCard
      title="확인할 문제"
      icon={AlertTriangle}
      actions={issues.length ? <Badge variant="destructive">{issues.length}건</Badge> : undefined}
    >
      {issues.length === 0 ? (
        <EmptyState
          icon={CheckCircle2}
          title="확인할 문제가 없어요"
          description="마지막 실행 실패, 멈춘 실행, 서버가 준비되지 않은 작업이 생기면 여기에 보여요."
        />
      ) : (
        <ul aria-label="확인할 문제" className="divide-y divide-border overflow-hidden rounded-xl border border-border">
          {issues.map((issue) => (
            <IssueRow
              key={`${issue.kind}-${issue.task.id}-${issue.cohort.id}-${issue.execution_id ?? ""}`}
              issue={issue}
            />
          ))}
        </ul>
      )}
    </DashCard>
  );
}

function IssueRow({ issue }: { issue: DashboardIssue }) {
  const cohort = `${issue.cohort.cohort_number}기`;
  const when = formatKst(issue.at, "M.d (EEE) HH:mm");
  const detail =
    issue.kind === "FAILED"
      ? `${when} 실행 실패 · ${issue.failure_reason ? FAILURE_REASON_LABELS[issue.failure_reason] : "사유 없음"}${
          issue.failure_category ? ` (${FAILURE_CATEGORY_LABELS[issue.failure_category]})` : ""
        }`
      : issue.kind === "STALE"
        ? `${when} 실행이 ${issue.status ? EXECUTION_STATUS_LABELS[issue.status as ExecutionStatus] : "대기"} 상태로 멈춰 있어요`
        : `${when} 실행 예정인데 ${issue.bot_state === "UNLINKED" ? "기수 서버가 연결되지 않았어요" : "연결한 서버에 봇이 없어요"}`;
  return (
    <li className="flex items-center gap-3 px-4 py-3">
      <Badge variant={ISSUE_KIND_VARIANT[issue.kind]} className="shrink-0">
        {ISSUE_KIND_LABELS[issue.kind]}
      </Badge>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate text-body-strong text-foreground">{issue.task.name}</span>
          <KindBadge kind={issue.task.task_type} />
          <span className="shrink-0 text-body-sm text-muted-foreground">{cohort}</span>
        </span>
        <span className="truncate text-body-sm text-muted-foreground">{detail}</span>
      </div>
      {issue.kind === "NOT_READY" ? (
        <Button variant="outline" size="sm" asChild>
          <Link to="/admin/discord/guilds" search={issue.bot_state === "UNLINKED" ? { linked: "unlinked" } : {}}>
            서버 보기
          </Link>
        </Button>
      ) : null}
      <Button variant="outline" size="sm" asChild>
        <Link
          to="/admin/discord/tasks"
          search={
            issue.kind === "NOT_READY"
              ? { task: issue.task.id, tab: "targets" }
              : { task: issue.task.id, tab: "executions", run_cohort: issue.cohort.id }
          }
        >
          작업 보기
        </Link>
      </Button>
    </li>
  );
}

// ------------------------------------------------------------------ 오늘 실행 (F165)
const DOT: Record<ExecutionStatus, string> = {
  COMPLETED: "bg-success",
  FAILED: "bg-destructive",
  IN_PROGRESS: "bg-info",
  PENDING: "bg-muted-foreground",
  CANCELED: "bg-border",
};

const minutesOf = (at: string) => Number(formatKst(at, "H")) * 60 + Number(formatKst(at, "m"));

/** 작업 × 기수 줄, 0~24시 축에 실행(색 점)과 남은 예정(빈 점) */
export function TodayCard({ rows, now, className }: { rows: TodayRow[]; now: Date; className?: string }) {
  const nowAt = dayPercent(minutesOf(now.toISOString()));
  return (
    <DashCard title="오늘 실행" icon={ListChecks} className={className}>
      {rows.length === 0 ? (
        <EmptyState icon={ListChecks} title="오늘 실행했거나 실행할 작업이 없어요" />
      ) : (
        <div className="flex flex-col gap-1">
          <div aria-hidden className="grid grid-cols-[minmax(0,13rem)_minmax(0,1fr)] gap-3 pb-1">
            <span />
            <span className="relative h-4 text-caption text-muted-foreground">
              {[0, 6, 12, 18, 24].map((h) => (
                <span
                  key={h}
                  className={cn(
                    "absolute -translate-x-1/2 whitespace-nowrap",
                    h === 0 && "translate-x-0",
                    h === 24 && "-translate-x-full",
                  )}
                  style={{ left: `${(h / 24) * 100}%` }}
                >
                  {h}시
                </span>
              ))}
            </span>
          </div>
          <ul aria-label="오늘 실행" className="flex flex-col gap-1">
            {rows.map((row) => (
              <li
                key={`${row.task.id}-${row.cohort.id}`}
                aria-label={todayLabel(row)}
                className="grid grid-cols-[minmax(0,13rem)_minmax(0,1fr)] items-center gap-3 rounded-lg py-1.5"
              >
                <span className="flex min-w-0 flex-col">
                  <span className="truncate text-body text-foreground">{row.task.name}</span>
                  <span className="truncate text-caption text-muted-foreground">
                    {KIND_LABELS[row.task.task_type]} · {row.cohort.cohort_number}기
                  </span>
                </span>
                <span className="relative h-6 rounded-md bg-muted/60">
                  <span
                    aria-hidden
                    className="absolute top-0 bottom-0 w-px bg-primary/60"
                    style={{ left: `${nowAt}%` }}
                  />
                  {row.scheduled.map((at) => (
                    <span
                      key={`s-${at}`}
                      title={`${formatKst(at, "HH:mm")} 예정`}
                      className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-muted-foreground bg-card"
                      style={{ left: `${dayPercent(minutesOf(at))}%` }}
                    />
                  ))}
                  {row.runs.map((run) => (
                    <span
                      key={run.execution_id}
                      title={`${formatKst(run.at, "HH:mm")} ${EXECUTION_STATUS_LABELS[run.status as ExecutionStatus]}`}
                      className={cn(
                        "absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-card",
                        DOT[run.status as ExecutionStatus],
                      )}
                      style={{ left: `${dayPercent(minutesOf(run.at))}%` }}
                    />
                  ))}
                </span>
              </li>
            ))}
          </ul>
          <p className="flex flex-wrap gap-3 pt-2 text-caption text-muted-foreground">
            {(["COMPLETED", "FAILED", "IN_PROGRESS"] as const).map((s) => (
              <span key={s} className="inline-flex items-center gap-1.5">
                <span aria-hidden className={cn("size-2.5 rounded-full", DOT[s])} />
                {EXECUTION_STATUS_LABELS[s]}
              </span>
            ))}
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden className="size-2.5 rounded-full border-2 border-muted-foreground" />
              예정
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden className="h-3 w-px bg-primary/60" />
              지금
            </span>
          </p>
        </div>
      )}
    </DashCard>
  );
}

function todayLabel(row: TodayRow): string {
  const runs = row.runs.map(
    (r) => `${formatKst(r.at, "HH:mm")} ${EXECUTION_STATUS_LABELS[r.status as ExecutionStatus]}`,
  );
  const planned = row.scheduled.map((at) => `${formatKst(at, "HH:mm")} 예정`);
  return `${row.task.name} ${row.cohort.cohort_number}기: ${[...runs, ...planned].join(", ")}`;
}

// ------------------------------------------------------------------ 14일 추이 (F165)
export function TrendCard({ trend }: { trend: OutcomeTrend }) {
  const completed = trend.daily.reduce((sum, d) => sum + d.completed, 0);
  const failed = trend.daily.reduce((sum, d) => sum + d.failed, 0);
  const rate = completed + failed ? Math.round((completed / (completed + failed)) * 100) : null;
  return (
    <DashCard
      title="최근 14일 실행 추이"
      icon={TrendingUp}
      actions={
        <span className="text-body-sm text-muted-foreground">
          {formatKst(trend.start, "M.d")} ~ {formatKst(trend.end, "M.d")}
          {rate !== null ? ` · 성공률 ${rate}%` : ""}
        </span>
      }
    >
      <div className="grid grid-cols-[minmax(0,1fr)_16rem] gap-6">
        <DailyBars
          label="날짜별 실행"
          days={trend.daily.map((d) => ({
            date: d.date,
            segments: [
              { label: "성공", value: d.completed, className: "bg-success" },
              { label: "실패", value: d.failed, className: "bg-destructive" },
            ],
          }))}
          legend={[
            { label: "성공", value: completed, className: "bg-success" },
            { label: "실패", value: failed, className: "bg-destructive" },
          ]}
        />
        <div className="flex flex-col gap-2">
          <span className="text-body-strong text-foreground">실패 사유</span>
          {trend.failures.length === 0 ? (
            <span className="text-body-sm text-muted-foreground">실패한 실행이 없어요</span>
          ) : (
            <ul aria-label="실패 사유" className="flex flex-col gap-1.5">
              {trend.failures.map((f) => (
                <li key={f.category} className="flex items-center gap-2 text-body">
                  <span className="min-w-0 flex-1 truncate text-foreground">{FAILURE_CATEGORY_LABELS[f.category]}</span>
                  <span className="tabular-nums text-muted-foreground">{f.count}건</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </DashCard>
  );
}

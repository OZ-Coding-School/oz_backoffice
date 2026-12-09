import { useQuery } from "@tanstack/react-query";
import { Layers, ListChecks, MessageSquareText, PlayCircle, UserX, Users } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { StatTile } from "@/components/stat-tile";
import { Badge } from "@/components/ui/badge";
import { Segmented } from "@/components/ui/segmented";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { formatKst, formatKstDayTime } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { useGuildNames } from "../api";
import { EXECUTION_STATUS_LABELS, STAGE_LABELS, type CohortStage } from "../bot-tasks";
import {
  bootcampDashboardQuery,
  bootcampRoleStatsQuery,
  DAYS_OPTIONS,
  FAILURE_REASON_LABELS,
  type BootcampCohortRow,
  type BootcampDashboard,
  type DashboardDays,
  type MessageStats,
  type RoleStats,
} from "../dashboard";
import { DailyBars, DashCard, HeadRow } from "./dashboard-parts";
import { UpcomingCard } from "./dashboard-upcoming";

const STAGE_VARIANT: Record<CohortStage, "secondary" | "info" | "success" | "outline"> = {
  PREPARING: "secondary",
  RECRUITING: "info",
  IN_PROGRESS: "success",
  FINISHED: "outline",
};

export interface BootcampViewSearch {
  days?: DashboardDays;
  ended?: boolean;
}

/**
 * 과정 대시보드 (F164): 요약 → 기수별 현황 표 → 기간 · 역할부여 추이 | 예약 메시지 성공·실패 → 앞으로 7일 일정.
 * 섹션은 권한이 없으면(응답 null) 숨긴다(G19).
 */
export function BootcampDashboardView({
  bootcampId,
  search,
  onSearch,
  onPickCohort,
  canReadTasks,
}: {
  bootcampId: string;
  search: BootcampViewSearch;
  onSearch: (next: BootcampViewSearch) => void;
  onPickCohort: (cohortId: string) => void;
  canReadTasks: boolean;
}) {
  const days = search.days ?? 14;
  const board = useQuery(bootcampDashboardQuery(bootcampId, days));
  const roles = useQuery({ ...bootcampRoleStatsQuery(bootcampId, days), enabled: canReadTasks });

  if (board.isPending)
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    );
  if (board.isError) return <ErrorState onRetry={() => void board.refetch()} />;
  const b = board.data;
  return (
    <>
      <Summary board={b} />
      <CohortTable
        rows={b.cohorts}
        showEnded={!!search.ended}
        onShowEnded={(ended) => onSearch({ ...search, ended: ended || undefined })}
        onPick={onPickCohort}
      />
      {b.messages || roles.data ? (
        <section aria-label="실행 추이" className="flex flex-col gap-3">
          <div className="flex items-center gap-3">
            <h3 className="flex-1 text-h3 text-foreground">실행 추이</h3>
            <Segmented
              label="기간"
              value={String(days)}
              onChange={(v) => onSearch({ ...search, days: Number(v) as DashboardDays })}
              options={DAYS_OPTIONS.map((d) => ({ value: String(d), label: `${d}일` }))}
              className="w-56"
            />
          </div>
          <div className="grid grid-cols-2 items-start gap-4">
            {roles.data ? <RoleTrend stats={roles.data} /> : <div />}
            {b.messages ? <MessageTrend stats={b.messages} /> : null}
          </div>
        </section>
      ) : null}
      <UpcomingCard scope={{ bootcamp: bootcampId }} showCohort onPickCohort={onPickCohort} />
    </>
  );
}

function Summary({ board: b }: { board: BootcampDashboard }) {
  const s = b.summary;
  const tiles = [
    s.cohorts ? (
      <StatTile
        key="cohorts"
        icon={Layers}
        label="종료 안 된 기수"
        value={`${s.cohorts.total}개`}
        hint={`준비 ${s.cohorts.preparing} · 모집 ${s.cohorts.recruiting} · 진행 ${s.cohorts.in_progress} · 서버 미연결 ${s.unlinked_count ?? 0}`}
      />
    ) : null,
    s.today_executions ? (
      <StatTile
        key="today"
        icon={PlayCircle}
        label="오늘 실행"
        value={`${s.today_executions.total}건`}
        hint={`완료 ${s.today_executions.completed} · 실패 ${s.today_executions.failed} · 대기·진행 ${s.today_executions.pending + s.today_executions.in_progress}`}
      />
    ) : null,
    s.unmatched_count !== null ? (
      <StatTile
        key="unmatched"
        icon={UserX}
        label="명단에 없는 멤버"
        value={`${s.unmatched_count}명`}
        hint="역할부여 기간 기수의 최근 실행 기준"
      />
    ) : null,
  ].filter(Boolean);
  if (tiles.length === 0) return null;
  return <div className="grid grid-cols-3 gap-4">{tiles}</div>;
}

const COHORT_COLUMNS =
  "grid grid-cols-[minmax(0,0.8fr)_minmax(0,0.9fr)_minmax(0,1.3fr)_minmax(0,1.3fr)_minmax(0,1.6fr)_minmax(0,1.8fr)_minmax(0,0.5fr)] items-center gap-3";

function CohortTable({
  rows,
  showEnded,
  onShowEnded,
  onPick,
}: {
  rows: BootcampCohortRow[];
  showEnded: boolean;
  onShowEnded: (on: boolean) => void;
  onPick: (cohortId: string) => void;
}) {
  const names = useGuildNames();
  const shown = showEnded ? rows : rows.filter((r) => r.stage !== "FINISHED");
  const ended = rows.length - rows.filter((r) => r.stage !== "FINISHED").length;
  return (
    <DashCard
      title="기수별 현황"
      icon={Users}
      actions={
        <label className="inline-flex items-center gap-2 text-body-sm text-muted-foreground">
          <Switch checked={showEnded} onCheckedChange={onShowEnded} aria-label="종료 기수도 보기" />
          종료 기수도 보기{ended > 0 ? ` (${ended})` : ""}
        </label>
      }
    >
      {shown.length === 0 ? (
        <EmptyState icon={Users} title="보여 줄 기수가 없어요" description="종료 기수는 위 스위치로 볼 수 있어요." />
      ) : (
        <div role="table" aria-label="기수별 현황" className="overflow-hidden rounded-xl border border-border">
          <HeadRow
            columns={COHORT_COLUMNS}
            labels={["기수", "단계", "기간", "디스코드 서버", "역할부여", "다음 예정 작업", "실패"]}
            right={[6]}
          />
          {shown.map((r) => (
            <button
              key={r.cohort.id}
              type="button"
              role="row"
              aria-label={`${r.cohort.cohort_number}기`}
              onClick={() => onPick(r.cohort.id)}
              className={cn(
                COHORT_COLUMNS,
                "w-full border-b border-border px-4 py-2.5 text-left text-body outline-none last:border-b-0 hover:bg-muted/50 focus-visible:bg-muted/50",
              )}
            >
              <span role="cell" className="text-body-strong text-foreground">
                {r.cohort.cohort_number}기
              </span>
              <span role="cell">
                <Badge variant={STAGE_VARIANT[r.stage]}>{STAGE_LABELS[r.stage]}</Badge>
              </span>
              <span role="cell" className="text-body-sm text-muted-foreground">
                {formatKst(r.start_date, "yy.MM.dd")} ~ {formatKst(r.end_date, "yy.MM.dd")}
              </span>
              <span role="cell" className="truncate text-body-sm">
                {r.discord_guild_id ? (
                  <span className="text-foreground">{names?.get(r.discord_guild_id) ?? r.discord_guild_id}</span>
                ) : (
                  <span className="text-muted-foreground">미연결</span>
                )}
              </span>
              <span role="cell" className="text-body-sm text-foreground">
                <RoleCell row={r} />
              </span>
              <span role="cell" className="min-w-0 text-body-sm">
                {r.next_automation ? (
                  <span className="flex flex-col">
                    <span className="truncate text-foreground">{r.next_automation.task.name}</span>
                    <span className="text-caption text-muted-foreground">{formatKstDayTime(r.next_automation.at)}</span>
                  </span>
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </span>
              <span
                role="cell"
                className={cn("text-right text-body-strong", r.failed_executions ? "text-destructive-text" : "")}
              >
                {r.failed_executions ?? "—"}
              </span>
            </button>
          ))}
        </div>
      )}
    </DashCard>
  );
}

function RoleCell({ row: r }: { row: BootcampCohortRow }) {
  const role = r.role;
  if (!role) return <span className="text-muted-foreground">—</span>;
  if (role.target_count === null)
    return <span className="text-muted-foreground">{role.executions ? `실행 ${role.executions}회` : "실행 없음"}</span>;
  return (
    <span className="flex flex-col">
      <span>
        매칭 {role.matched_count ?? 0}/{role.target_count}
        {role.granted ? ` · 부여 ${role.granted}` : ""}
      </span>
      {role.unmatched_count ? (
        <span className="text-caption text-warning-text">명단에 없음 {role.unmatched_count}</span>
      ) : null}
    </span>
  );
}

function RoleTrend({ stats }: { stats: RoleStats }) {
  const t = stats.totals;
  return (
    <DashCard title="역할부여 추이" icon={ListChecks}>
      <DailyBars
        label="날짜별 역할부여"
        days={stats.daily.map((d) => ({
          date: d.date,
          segments: [
            { label: "부여", value: d.granted, className: "bg-primary" },
            { label: "실패", value: d.failed_executions, className: "bg-destructive" },
          ],
        }))}
        legend={[
          { label: "부여", value: t.granted, className: "bg-primary" },
          { label: "실패한 실행", value: t.failed_executions, className: "bg-destructive" },
        ]}
      />
      <p className="text-caption text-muted-foreground">
        실행 {t.executions}회 · 기수 {t.cohort_count}개 (지금 역할부여 기간 {t.active_cohort_count}개)
      </p>
    </DashCard>
  );
}

const TASK_COLUMNS = "grid grid-cols-[minmax(0,1.6fr)_repeat(2,minmax(0,0.5fr))_minmax(0,1.4fr)] items-center gap-3";

function MessageTrend({ stats }: { stats: MessageStats }) {
  const t = stats.totals;
  const rate = t.executions ? Math.round((t.completed / t.executions) * 100) : null;
  return (
    <DashCard
      title="예약 메시지 성공·실패"
      icon={MessageSquareText}
      actions={rate !== null ? <span className="text-body-sm text-muted-foreground">성공률 {rate}%</span> : undefined}
    >
      <DailyBars
        label="날짜별 예약 메시지"
        days={stats.daily.map((d) => ({
          date: d.date,
          segments: [
            { label: "성공", value: d.completed, className: "bg-success" },
            { label: "실패", value: d.failed, className: "bg-destructive" },
          ],
        }))}
        legend={[
          { label: "성공", value: t.completed, className: "bg-success" },
          { label: "실패", value: t.failed, className: "bg-destructive" },
        ]}
      />
      {stats.tasks.length === 0 ? (
        <p className="text-body-sm text-muted-foreground">이 기간에 보낸 예약 메시지가 없어요.</p>
      ) : (
        <div role="table" aria-label="작업별 예약 메시지" className="overflow-hidden rounded-xl border border-border">
          <HeadRow columns={TASK_COLUMNS} labels={["작업", "성공", "실패", "마지막 실행"]} right={[1, 2]} />
          {stats.tasks.map((s) => (
            <div
              key={s.task.id}
              role="row"
              aria-label={s.task.name}
              className={cn(TASK_COLUMNS, "border-b border-border px-4 py-2.5 text-body last:border-b-0")}
            >
              <span role="cell" className="truncate text-body-strong text-foreground">
                {s.task.name}
              </span>
              <span role="cell" className="text-right text-foreground">
                {s.completed}
              </span>
              <span role="cell" className={cn("text-right", s.failed ? "text-destructive-text" : "text-foreground")}>
                {s.failed}
              </span>
              <span role="cell" className="flex min-w-0 flex-col text-body-sm">
                <span className="text-foreground">
                  {formatKstDayTime(s.last_executed_at)} · {EXECUTION_STATUS_LABELS[s.last_status]}
                </span>
                {s.last_failure_reason ? (
                  <span className="truncate text-caption text-muted-foreground">
                    마지막 실패: {FAILURE_REASON_LABELS[s.last_failure_reason]}
                  </span>
                ) : null}
              </span>
            </div>
          ))}
        </div>
      )}
    </DashCard>
  );
}

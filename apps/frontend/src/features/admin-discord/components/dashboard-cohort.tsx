import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ChevronRight, History, LayoutTemplate, ListChecks, PlayCircle, Server, ShieldCheck } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { StatTile } from "@/components/stat-tile";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { formatKst, formatKstDayTime } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { botHealthQuery, guildsQuery, healthProblems, type DiscordGuild } from "../api";
import { FAILURE_CATEGORY_LABELS } from "../bot-tasks";
import {
  bootcampDashboardQuery,
  cohortRoleStatsQuery,
  DEFAULT_DAYS,
  PERIOD_STATE_LABELS,
  PHASE_LABELS,
  recentExecutionsQuery,
  type RoleStats,
} from "../dashboard";
import { applicationsQuery } from "../guild-template-apply";
import { ExecutionBadge } from "./bot-task-parts";
import { ApplicationStatusBadge } from "./guild-template-apply-tab";
import { DailyBars, DashCard, HeadRow } from "./dashboard-parts";
import { UpcomingCard } from "./dashboard-upcoming";
import { GuildAvatar } from "./parts";

const RECENT_APPLICATIONS = 5;

export interface CohortPermissions {
  guild: boolean;
  task: boolean;
  template: boolean;
}

/**
 * 기수 대시보드 (F164·G41, 기존 API만): 서버·봇 상태 → 역할부여 현황 → 예정 작업 | 최근 실행 → 서버 템플릿 적용 이력.
 * 권한이 없는 카드는 숨긴다.
 */
export function CohortDashboardView({
  cohortId,
  bootcampId,
  can,
}: {
  cohortId: string;
  bootcampId: string | null;
  can: CohortPermissions;
}) {
  return (
    <>
      {can.guild ? <ServerCard cohortId={cohortId} bootcampId={bootcampId} /> : null}
      {can.task ? <RoleCard cohortId={cohortId} /> : null}
      <div className="grid grid-cols-2 items-start gap-4">
        <UpcomingCard scope={{ cohort: cohortId }} />
        {can.task ? <RecentExecutions cohortId={cohortId} /> : null}
      </div>
      {can.template && can.guild ? <Applications cohortId={cohortId} bootcampId={bootcampId} /> : null}
    </>
  );
}

/**
 * 기수에 연결된 서버: 서버 ID는 과정 대시보드 행(서버 조회 권한)에서, 이름·인원은 봇이 들어간 서버 목록에서.
 * 연결은 됐지만 봇이 그 서버에 없으면 `missingId`만 있다.
 */
function useCohortGuild(
  cohortId: string,
  bootcampId: string | null,
): { guild: DiscordGuild | null; missingId: string | null; pending: boolean; error: boolean; retry: () => void } {
  const guilds = useQuery(guildsQuery);
  const board = useQuery({ ...bootcampDashboardQuery(bootcampId ?? "", DEFAULT_DAYS), enabled: !!bootcampId });
  const linkedId = board.data?.cohorts.find((r) => r.cohort.id === cohortId)?.discord_guild_id ?? null;
  const guild = guilds.data?.find((g) => (linkedId ? g.id === linkedId : g.cohort?.id === cohortId)) ?? null;
  return {
    guild,
    missingId: !guild && linkedId ? linkedId : null,
    pending: guilds.isPending || (!!bootcampId && board.isPending),
    error: guilds.isError || board.isError,
    retry: () => {
      void guilds.refetch();
      void board.refetch();
    },
  };
}

function ServerCard({ cohortId, bootcampId }: { cohortId: string; bootcampId: string | null }) {
  const { guild, missingId, pending, error, retry } = useCohortGuild(cohortId, bootcampId);
  return (
    <DashCard
      title="서버·봇 상태"
      icon={Server}
      actions={
        guild ? (
          <Button asChild variant="outline" size="sm">
            <Link to="/admin/discord/guilds" search={{ guild: guild.id }}>
              서버 보기
            </Link>
          </Button>
        ) : undefined
      }
    >
      {pending ? (
        <div className="flex justify-center py-4">
          <Spinner />
        </div>
      ) : error ? (
        <ErrorState onRetry={retry} />
      ) : guild ? (
        <div className="flex items-center gap-4">
          <GuildAvatar guild={guild} />
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <span className="truncate text-body-strong text-foreground">{guild.name}</span>
            <span className="text-body-sm text-muted-foreground">
              {[
                guild.approximate_member_count !== null ? `멤버 ${guild.approximate_member_count}명` : null,
                guild.approximate_presence_count !== null ? `접속 ${guild.approximate_presence_count}명` : null,
              ]
                .filter(Boolean)
                .join(" · ") || "멤버 수를 읽지 못했어요"}
            </span>
          </div>
          <BotHealthSummary guildId={guild.id} />
        </div>
      ) : missingId ? (
        <div className="flex items-center gap-4 rounded-xl border border-dashed border-border px-4 py-4">
          <span className="flex-1 text-body text-muted-foreground">
            연결된 서버(ID {missingId})에 봇이 들어가 있지 않아 정보를 읽지 못했어요.
          </span>
          <Button asChild variant="outline" size="sm">
            <Link to="/admin/discord/guilds">서버 목록 보기</Link>
          </Button>
        </div>
      ) : (
        <div className="flex items-center gap-4 rounded-xl border border-dashed border-border px-4 py-4">
          <span className="flex-1 text-body text-muted-foreground">이 기수에 연결된 디스코드 서버가 없어요.</span>
          <Button asChild variant="outline" size="sm">
            <Link to="/admin/discord/guilds" search={{ linked: "unlinked" }}>
              서버 연결하러 가기
            </Link>
          </Button>
        </div>
      )}
    </DashCard>
  );
}

function BotHealthSummary({ guildId }: { guildId: string }) {
  const health = useQuery(botHealthQuery(guildId));
  if (health.isPending) return <Spinner />;
  if (health.isError || !health.data) return <Badge variant="secondary">봇 점검을 못 했어요</Badge>;
  const problems = healthProblems(health.data);
  return (
    <Link
      to="/admin/discord/guilds"
      search={{ guild: guildId }}
      className="inline-flex items-center gap-2 rounded-lg border border-border px-3 py-2 outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring"
    >
      <ShieldCheck aria-hidden className="size-4 text-muted-foreground" />
      <span className="text-body-sm text-foreground">봇 점검</span>
      <Badge variant={problems ? "warning" : "success"}>{problems ? `문제 ${problems}개` : "문제 없음"}</Badge>
    </Link>
  );
}

const PHASE_COLUMNS =
  "grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_minmax(0,0.8fr)_repeat(3,minmax(0,0.6fr))] items-center gap-3";

function RoleCard({ cohortId }: { cohortId: string }) {
  const stats = useQuery(cohortRoleStatsQuery(cohortId));
  return (
    <DashCard title="역할부여 현황" icon={ListChecks}>
      {stats.isPending ? (
        <div className="flex justify-center py-6">
          <Spinner />
        </div>
      ) : stats.isError ? (
        <ErrorState onRetry={() => void stats.refetch()} />
      ) : (
        <RoleBody stats={stats.data} />
      )}
    </DashCard>
  );
}

function RoleBody({ stats }: { stats: RoleStats }) {
  const t = stats.totals;
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-4 gap-3">
        <StatTile
          label="매칭 / 대상"
          value={t.target_count === null ? "—" : `${t.matched_count ?? 0} / ${t.target_count}`}
          hint="마지막 완료 실행"
        />
        <StatTile
          label="명단에 없는 멤버"
          value={t.unmatched_count === null ? "—" : `${t.unmatched_count}명`}
          hint="마지막 완료 실행"
        />
        <StatTile label="부여한 역할" value={`${t.granted}건`} hint={`${formatKst(stats.period_start, "M.d")} 부터`} />
        <StatTile
          label="실행"
          value={`${t.executions}회`}
          hint={t.last_executed_at ? `마지막 ${formatKstDayTime(t.last_executed_at)}` : "아직 실행 없음"}
        />
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)] items-start gap-4">
        <div role="table" aria-label="역할 단계" className="overflow-hidden rounded-xl border border-border">
          <HeadRow
            columns={PHASE_COLUMNS}
            labels={["단계", "기간", "상태", "실행", "부여", "실패"]}
            right={[3, 4, 5]}
          />
          {stats.phase_rows.map((p) => (
            <div
              key={p.phase}
              role="row"
              aria-label={PHASE_LABELS[p.phase]}
              className={cn(PHASE_COLUMNS, "border-b border-border px-4 py-2.5 text-body last:border-b-0")}
            >
              <span role="cell" className="text-body-strong text-foreground">
                {PHASE_LABELS[p.phase]}
              </span>
              <span role="cell" className="text-body-sm text-muted-foreground">
                {formatKst(p.start_date, "M.d")} ~ {formatKst(p.end_date, "M.d")}
              </span>
              <span role="cell">
                <Badge variant={p.state === "ACTIVE" ? "success" : p.state === "UPCOMING" ? "secondary" : "outline"}>
                  {PERIOD_STATE_LABELS[p.state]}
                </Badge>
              </span>
              <span role="cell" className="text-right text-foreground">
                {p.executions}
              </span>
              <span role="cell" className="text-right text-foreground">
                {p.granted}
              </span>
              <span
                role="cell"
                className={cn("text-right", p.failed_executions ? "text-destructive-text" : "text-foreground")}
              >
                {p.failed_executions}
              </span>
            </div>
          ))}
        </div>
        {stats.daily.length > 0 ? (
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
        ) : (
          <p className="text-body-sm text-muted-foreground">역할부여 기간이 아직 시작하지 않았어요.</p>
        )}
      </div>
    </div>
  );
}

function RecentExecutions({ cohortId }: { cohortId: string }) {
  const list = useQuery(recentExecutionsQuery(cohortId));
  return (
    <DashCard title="최근 실행" icon={PlayCircle}>
      {list.isPending ? (
        <div className="flex justify-center py-6">
          <Spinner />
        </div>
      ) : list.isError ? (
        <ErrorState onRetry={() => void list.refetch()} />
      ) : list.data.items.length === 0 ? (
        <EmptyState icon={PlayCircle} title="이 기수 대상 실행이 아직 없어요" />
      ) : (
        <ul aria-label="최근 실행" className="flex flex-col gap-1.5">
          {list.data.items.map((e) => (
            <li key={e.id}>
              <Link
                to="/admin/discord/tasks"
                search={e.task ? { task: e.task.id, tab: "executions", run_cohort: cohortId } : {}}
                className="flex items-center gap-2.5 rounded-lg border border-border px-3 py-2 outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring"
              >
                <ExecutionBadge status={e.status} />
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate text-body text-foreground">{e.task?.name ?? "삭제된 작업"}</span>
                  <span className="truncate text-caption text-muted-foreground">
                    {[
                      e.created_at ? formatKstDayTime(e.created_at) : null,
                      e.execution_by === "USER" ? "수동" : null,
                      e.dry_run ? "dry run" : null,
                      e.failure_category ? FAILURE_CATEGORY_LABELS[e.failure_category] : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </span>
                <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </DashCard>
  );
}

function Applications({ cohortId, bootcampId }: { cohortId: string; bootcampId: string | null }) {
  const { guild } = useCohortGuild(cohortId, bootcampId);
  const list = useInfiniteQuery(applicationsQuery(cohortId));
  const first = list.data?.pages[0];
  const items = first?.items.slice(0, RECENT_APPLICATIONS) ?? [];
  return (
    <DashCard
      title="서버 템플릿 적용 이력"
      icon={LayoutTemplate}
      actions={
        guild && first && first.total > 0 ? (
          <Button asChild variant="outline" size="sm">
            <Link to="/admin/discord/guilds" search={{ guild: guild.id, tab: "templates" }}>
              모두 보기 ({first.total})
            </Link>
          </Button>
        ) : undefined
      }
    >
      {list.isPending ? (
        <div className="flex justify-center py-6">
          <Spinner />
        </div>
      ) : list.isError ? (
        <ErrorState onRetry={() => void list.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState icon={History} title="이 기수 서버에 적용한 서버 템플릿이 없어요" />
      ) : (
        <ul aria-label="적용 이력" className="flex flex-col gap-1.5">
          {items.map((a) => {
            const body = (
              <>
                <span className="min-w-0 flex-1 truncate text-body text-foreground">{a.template_name}</span>
                <ApplicationStatusBadge status={a.status} />
                <span className="shrink-0 text-body-sm text-muted-foreground">
                  {[
                    a.created_at ? formatKstDayTime(a.created_at) : null,
                    a.requested_by?.name ?? null,
                    `생성 ${a.summary.create} · 변경 ${a.summary.update}`,
                    a.failed ? `실패 ${a.failed}` : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </>
            );
            const box = "flex items-center gap-2.5 rounded-lg border border-border px-3 py-2";
            return (
              <li key={a.id}>
                {guild ? (
                  <Link
                    to="/admin/discord/guilds"
                    search={{ guild: guild.id, tab: "templates", application: a.id }}
                    className={cn(box, "outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring")}
                  >
                    {body}
                  </Link>
                ) : (
                  <div className={box}>{body}</div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </DashCard>
  );
}

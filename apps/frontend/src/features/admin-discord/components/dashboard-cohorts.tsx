import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { History, Users } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { STAGE_LABELS, type CohortStage } from "../bot-tasks";
import { BOT_STATE_LABELS, BOT_STATE_VARIANT, recentExecutionsQuery, type CohortStatusRow } from "../dashboard";
import { ExecutionBadge, KindBadge } from "./bot-task-parts";
import { DashCard } from "./dashboard-parts";
import { ApplicationStatusBadge } from "./guild-template-apply-tab";

const STAGE_VARIANT = {
  IN_PROGRESS: "success",
  RECRUITING: "info",
  PREPARING: "secondary",
  FINISHED: "outline",
} as const;

export function StageBadge({ stage }: { stage: CohortStage }) {
  return <Badge variant={STAGE_VARIANT[stage]}>{STAGE_LABELS[stage]}</Badge>;
}

const day = (d: string) => formatKst(d, "yy.M.d");

/** 어긋난 멤버: 명단에 없음 · 닉네임 형식 오류 · 다른 기수 · 부여 실패 (0은 뺀다) */
function mismatchParts(run: NonNullable<CohortStatusRow["last_role_run"]>): string[] {
  return [
    run.unmatched_count ? `명단에 없음 ${run.unmatched_count}` : null,
    run.invalid_nickname_count ? `닉네임 오류 ${run.invalid_nickname_count}` : null,
    run.other_cohort_count ? `다른 기수 ${run.other_cohort_count}` : null,
    run.grant_failed_count ? `부여 실패 ${run.grant_failed_count}` : null,
  ].filter((v): v is string => v !== null);
}

// ------------------------------------------------------------------ 기수별 현황 표 (F165)
export function CohortStatusTable({
  rows,
  selected,
  onSelect,
}: {
  rows: CohortStatusRow[];
  selected: string | undefined;
  onSelect: (cohortId: string) => void;
}) {
  const guild = rows.some((r) => r.guild);
  const role = rows.some((r) => r.role_readable);
  const application = rows.some((r) => r.application_readable);
  const columns = [
    { label: "기수", width: "8rem", show: true },
    { label: "기간", width: "9.5rem", show: true },
    { label: "디스코드 서버", width: "minmax(0,1.3fr)", show: guild },
    { label: "명단 대비", width: "minmax(0,1fr)", show: role },
    { label: "어긋난 멤버", width: "minmax(0,1.2fr)", show: role },
    { label: "서버 구성", width: "minmax(0,1fr)", show: application },
  ].filter((c) => c.show);
  const grid = { gridTemplateColumns: columns.map((c) => c.width).join(" ") };
  return (
    <DashCard title="기수별 현황" icon={Users}>
      {rows.length === 0 ? (
        <EmptyState icon={Users} title="종료 전 기수가 없어요" description="모집·베이스캠프·진행 중인 기수만 보여요." />
      ) : (
        <div role="table" aria-label="기수별 현황" className="overflow-hidden rounded-xl border border-border">
          <div
            role="row"
            style={grid}
            className="grid gap-3 border-b border-border bg-muted px-4 py-2 text-caption text-muted-foreground"
          >
            {columns.map((c) => (
              <span key={c.label} role="columnheader">
                {c.label}
              </span>
            ))}
          </div>
          <div role="rowgroup" className="divide-y divide-border">
            {rows.map((r) => (
              <button
                key={r.cohort.id}
                type="button"
                role="row"
                aria-label={`${r.cohort.cohort_number}기`}
                aria-current={selected === r.cohort.id ? "true" : undefined}
                onClick={() => onSelect(r.cohort.id)}
                style={grid}
                className={cn(
                  "grid w-full items-center gap-3 px-4 py-3 text-left text-body outline-none hover:bg-muted/40 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
                  selected === r.cohort.id && "bg-sidebar-accent/60",
                )}
              >
                <span role="cell" className="flex flex-col items-start gap-1">
                  <span className="text-body-strong text-foreground">{r.cohort.cohort_number}기</span>
                  <StageBadge stage={r.stage} />
                </span>
                <span role="cell" className="text-body-sm text-muted-foreground tabular-nums">
                  {day(r.start_date)} ~ {day(r.end_date)}
                </span>
                {guild ? (
                  <span role="cell" className="flex min-w-0 flex-col items-start gap-1">
                    {r.guild ? (
                      <>
                        <span className="max-w-full truncate text-foreground">
                          {r.guild.name ?? r.guild.guild_id ?? "—"}
                          {r.guild.member_count !== null ? (
                            <span className="text-body-sm text-muted-foreground"> · 멤버 {r.guild.member_count}명</span>
                          ) : null}
                        </span>
                        <Badge variant={BOT_STATE_VARIANT[r.guild.bot_state]}>
                          {BOT_STATE_LABELS[r.guild.bot_state]}
                        </Badge>
                      </>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </span>
                ) : null}
                {role ? <RosterCell row={r} /> : null}
                {role ? <MismatchCell row={r} /> : null}
                {application ? (
                  <span role="cell" className="flex min-w-0 flex-col items-start gap-1">
                    {!r.application_readable ? (
                      <span className="text-muted-foreground">—</span>
                    ) : r.last_application ? (
                      <>
                        <ApplicationStatusBadge status={r.last_application.status} />
                        <span className="max-w-full truncate text-body-sm text-muted-foreground">
                          {r.last_application.template_name} · {formatKst(r.last_application.created_at, "M.d")}
                        </span>
                      </>
                    ) : (
                      <span className="text-body-sm text-muted-foreground">적용 안 함</span>
                    )}
                  </span>
                ) : null}
              </button>
            ))}
          </div>
        </div>
      )}
    </DashCard>
  );
}

function RosterCell({ row }: { row: CohortStatusRow }) {
  const run = row.last_role_run;
  if (!row.role_readable)
    return (
      <span role="cell" className="text-muted-foreground">
        —
      </span>
    );
  return (
    <span role="cell" className="flex min-w-0 flex-col gap-0.5">
      <span className="text-foreground">
        {row.roster_count !== null ? `명단 ${row.roster_count}명` : "명단 —"}
        {run ? ` · 일치 ${run.matched_count}` : ""}
      </span>
      <span className="truncate text-body-sm text-muted-foreground">
        {run ? `${formatKst(run.executed_at, "M.d HH:mm")} 역할부여 기준` : "역할부여 기록 없음"}
      </span>
    </span>
  );
}

function MismatchCell({ row }: { row: CohortStatusRow }) {
  const run = row.last_role_run;
  if (!row.role_readable || !run)
    return (
      <span role="cell" className="text-muted-foreground">
        —
      </span>
    );
  const parts = mismatchParts(run);
  return (
    <span role="cell" className={cn("min-w-0 truncate", parts.length ? "text-foreground" : "text-muted-foreground")}>
      {parts.length ? parts.join(" · ") : "없음"}
    </span>
  );
}

// ------------------------------------------------------------------ 기수 패널 (F165)
export function CohortPanel({
  row,
  bootcampName,
  onClose,
}: {
  row: CohortStatusRow;
  bootcampName: string;
  onClose: () => void;
}) {
  const guild = row.guild;
  const run = row.last_role_run;
  const application = row.last_application;
  const linkedGuild = guild?.bot_state === "REGISTERED" ? guild.guild_id : null;
  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined}>
        <PanelHead
          title={`${bootcampName} ${row.cohort.cohort_number}기`}
          description={`${day(row.start_date)} ~ ${day(row.end_date)}`}
          badges={<StageBadge stage={row.stage} />}
          onClose={onClose}
        />
        <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
          {guild ? (
            <PanelSection
              title="디스코드 서버"
              actions={
                linkedGuild ? (
                  <Button variant="ghost" size="sm" asChild>
                    <Link to="/admin/discord/guilds" search={{ guild: linkedGuild }}>
                      서버 보기
                    </Link>
                  </Button>
                ) : guild.bot_state === "UNLINKED" ? (
                  <Button variant="ghost" size="sm" asChild>
                    <Link to="/admin/discord/guilds" search={{ linked: "unlinked" }}>
                      서버 연결하러 가기
                    </Link>
                  </Button>
                ) : null
              }
            >
              <PanelRow label="서버">{guild.name ?? guild.guild_id ?? "—"}</PanelRow>
              <PanelRow label="봇">
                <Badge variant={BOT_STATE_VARIANT[guild.bot_state]}>{BOT_STATE_LABELS[guild.bot_state]}</Badge>
              </PanelRow>
              <PanelRow label="멤버">{guild.member_count !== null ? `${guild.member_count}명` : "—"}</PanelRow>
            </PanelSection>
          ) : null}
          {row.role_readable ? (
            <PanelSection title="역할부여">
              <PanelRow label="명단" help="진행 중 기수의 과정-기수 명단 인원(중도포기·이동 제외)이에요.">
                {row.roster_count !== null ? `${row.roster_count}명` : "—"}
              </PanelRow>
              {run ? (
                <>
                  <PanelRow label="마지막 실행">{formatKst(run.executed_at, "M.d (EEE) HH:mm")}</PanelRow>
                  <PanelRow label="대상 멤버" help="실행할 때 아직 역할이 없던 서버 멤버 수예요.">
                    {run.target_count}명
                  </PanelRow>
                  <PanelRow label="명단 일치">
                    {run.matched_count}명 · 부여 {run.granted_count}명
                  </PanelRow>
                  <PanelRow label="어긋난 멤버">{mismatchParts(run).join(" · ") || "없음"}</PanelRow>
                </>
              ) : (
                <PanelRow label="마지막 실행">완료한 역할부여가 없어요</PanelRow>
              )}
            </PanelSection>
          ) : null}
          {row.application_readable ? (
            <PanelSection
              title="서버 구성"
              actions={
                application && guild?.guild_id ? (
                  <Button variant="ghost" size="sm" asChild>
                    <Link
                      to="/admin/discord/guilds"
                      search={{ guild: guild.guild_id, tab: "templates", application: application.id }}
                    >
                      적용 보기
                    </Link>
                  </Button>
                ) : null
              }
            >
              {application ? (
                <>
                  <PanelRow label="마지막 적용">{application.template_name}</PanelRow>
                  <PanelRow label="상태">
                    <ApplicationStatusBadge status={application.status} />
                  </PanelRow>
                  <PanelRow label="요청">{formatKst(application.created_at, "M.d (EEE) HH:mm")}</PanelRow>
                </>
              ) : (
                <PanelRow label="마지막 적용">서버 템플릿을 적용한 적이 없어요</PanelRow>
              )}
            </PanelSection>
          ) : null}
          {row.role_readable ? <RecentExecutions cohortId={row.cohort.id} /> : null}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function RecentExecutions({ cohortId }: { cohortId: string }) {
  const recent = useQuery(recentExecutionsQuery(cohortId));
  return (
    <PanelSection title="최근 실행" icon={History}>
      {recent.isPending ? (
        <div className="flex justify-center py-4">
          <Spinner />
        </div>
      ) : recent.isError ? (
        <ErrorState onRetry={() => void recent.refetch()} />
      ) : recent.data.items.length === 0 ? (
        <span className="text-body-sm text-muted-foreground">실행한 작업이 없어요</span>
      ) : (
        <ul aria-label="최근 실행" className="-mx-1 flex flex-col">
          {recent.data.items.map((e) => {
            const when = e.scheduled_at ?? e.created_at ?? "";
            const body = (
              <>
                <span className="w-24 shrink-0 text-body-sm text-muted-foreground tabular-nums">
                  {formatKst(when, "M.d HH:mm")}
                </span>
                <span className="min-w-0 flex-1 truncate text-body text-foreground">
                  {e.task?.name ?? "삭제된 작업"}
                </span>
                {e.task ? <KindBadge kind={e.task.task_type} /> : null}
                {e.execution_by === "USER" ? <span className="text-caption text-muted-foreground">수동</span> : null}
                <ExecutionBadge status={e.status} />
              </>
            );
            const box = "flex items-center gap-2.5 rounded-lg px-1 py-2";
            return (
              <li key={e.id}>
                {e.task ? (
                  <Link
                    to="/admin/discord/tasks"
                    search={{ task: e.task.id, tab: "executions", run_cohort: cohortId }}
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
    </PanelSection>
  );
}

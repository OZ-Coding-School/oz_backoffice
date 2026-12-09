import { useQuery } from "@tanstack/react-query";
import { CalendarClock } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Badge } from "@/components/ui/badge";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import {
  AUTOMATION_LABELS,
  EVENT_LABELS,
  PHASE_LABELS,
  upcomingQuery,
  type UpcomingAutomation,
  type UpcomingCohortEvent,
  type UpcomingScope,
} from "../dashboard";
import { DashCard } from "./dashboard-parts";

type Item =
  | { kind: "automation"; date: string; at: string | null; item: UpcomingAutomation }
  | { kind: "event"; date: string; at: null; item: UpcomingCohortEvent };

/**
 * 앞으로 7일 일정 (F164): 날짜별로 자동화(예약 메시지·역할부여)와 기수 일정(모집 시작·개강·종강).
 * 과정 대시보드에서는 기수 이름을 붙이고 누르면 그 기수 대시보드로 간다.
 */
export function UpcomingCard({
  scope,
  showCohort = false,
  onPickCohort,
  className,
}: {
  scope: UpcomingScope;
  showCohort?: boolean;
  onPickCohort?: (cohortId: string) => void;
  className?: string;
}) {
  const upcoming = useQuery(upcomingQuery(scope));
  const u = upcoming.data;
  const items: Item[] = u
    ? [
        ...(u.automations ?? []).map((a) => ({ kind: "automation" as const, date: a.date, at: a.at, item: a })),
        ...(u.cohort_events ?? []).map((e) => ({ kind: "event" as const, date: e.date, at: null, item: e })),
      ].sort((a, b) => a.date.localeCompare(b.date) || (a.at ?? "~").localeCompare(b.at ?? "~"))
    : [];
  const byDate = new Map<string, Item[]>();
  for (const i of items) byDate.set(i.date, [...(byDate.get(i.date) ?? []), i]);

  return (
    <DashCard
      title="앞으로 7일 일정"
      icon={CalendarClock}
      className={className}
      actions={
        u ? (
          <span className="text-body-sm text-muted-foreground">
            {formatKst(u.today, "M.d")} ~ {formatKst(u.until, "M.d")}
          </span>
        ) : undefined
      }
    >
      {upcoming.isPending ? (
        <div className="flex justify-center py-6">
          <Spinner />
        </div>
      ) : upcoming.isError ? (
        <ErrorState onRetry={() => void upcoming.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState icon={CalendarClock} title="앞으로 7일 동안 예정된 일정이 없어요" />
      ) : (
        <ol aria-label="일정" className="flex flex-col gap-3">
          {[...byDate].map(([date, list]) => (
            <li key={date} className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-3">
              <span className="pt-2 text-body-sm text-muted-foreground">
                {date === u?.today ? "오늘" : formatKst(date, "M.d (EEE)")}
              </span>
              <ul className="flex flex-col gap-1.5">
                {list.map((i, n) => (
                  <Row key={n} entry={i} showCohort={showCohort} onPickCohort={onPickCohort} />
                ))}
              </ul>
            </li>
          ))}
        </ol>
      )}
    </DashCard>
  );
}

function Row({
  entry,
  showCohort,
  onPickCohort,
}: {
  entry: Item;
  showCohort: boolean;
  onPickCohort?: (cohortId: string) => void;
}) {
  const cohort = entry.item.cohort;
  const title =
    entry.kind === "automation"
      ? entry.item.task.name
      : `${cohort.bootcamp_name} ${cohort.cohort_number}기 ${EVENT_LABELS[entry.item.kind]}`;
  const badge =
    entry.kind === "automation" ? (
      <Badge variant={entry.item.kind === "MESSAGE" ? "violet" : "info"}>{AUTOMATION_LABELS[entry.item.kind]}</Badge>
    ) : (
      <Badge variant="secondary">기수 일정</Badge>
    );
  const sub = [
    entry.at ? formatKst(entry.at, "HH:mm") : null,
    entry.kind === "automation" && entry.item.phase ? PHASE_LABELS[entry.item.phase] : null,
    showCohort && entry.kind === "automation" ? `${cohort.cohort_number}기` : null,
  ].filter(Boolean);
  const body = (
    <>
      {badge}
      <span className="min-w-0 flex-1 truncate text-body text-foreground">{title}</span>
      {sub.length ? <span className="shrink-0 text-body-sm text-muted-foreground">{sub.join(" · ")}</span> : null}
    </>
  );
  const box = "flex w-full items-center gap-2.5 rounded-lg border border-border px-3 py-2 text-left";
  return (
    <li>
      {showCohort && onPickCohort ? (
        <button
          type="button"
          onClick={() => onPickCohort(cohort.id)}
          className={cn(box, "outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring")}
        >
          {body}
        </button>
      ) : (
        <div className={box}>{body}</div>
      )}
    </li>
  );
}

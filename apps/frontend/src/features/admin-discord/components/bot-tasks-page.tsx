import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { Bot, Plus, Search } from "lucide-react";
import { useEffect, useState } from "react";

import { ApiError } from "@/api/errors";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission, staffAccessQuery } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";
import { useDebounced } from "@/lib/use-debounced";
import { cn } from "@/lib/utils";

import { useGuildNames } from "../api";
import {
  KIND_LABELS,
  KIND_ORDER,
  scheduleSummary,
  taskKind,
  tasksQuery,
  type BotTaskListItem,
  type TaskFilter,
  type TaskKind,
  type ExecutionStatus,
  type TaskKindCounts,
} from "../bot-tasks";
import type { WizardStep } from "../task-draft";
import { BotTaskSheet, NewTaskSheet } from "./bot-task-sheet";
import { KindBadge } from "./bot-task-parts";

export type BotTaskSheetTab = "targets" | "executions";

export interface BotTasksSearch {
  type?: TaskKind;
  active?: "on" | "off";
  q?: string;
  /** 작업 패널 (`new`는 등록 위저드) */
  task?: number | "new";
  tab?: BotTaskSheetTab;
  /** 등록·수정 위저드 단계 (F127). 작업 ID와 함께 있으면 수정 */
  step?: WizardStep;
  /** 실행 이력 탭 걸러 보기 (F129): 상태·기수 */
  run_status?: ExecutionStatus;
  run_cohort?: string;
}

const ACTIVE_OPTIONS = [
  { value: "all", label: "전체" },
  { value: "on", label: "켜짐" },
  { value: "off", label: "꺼짐" },
] as const;

// 칸 폭을 고정하고 남는 폭은 작업 이름 칸이 받는다
const COLUMNS = "grid grid-cols-[minmax(0,1fr)_96px_168px_132px_176px_120px] items-center gap-4";

/** 디스코드 › 봇 작업 (FD-4a·F126): 종류 탭 + 건수 · 켜짐 · 검색, 표 → 넓은 패널(정보 · 대상 · 최근 실행) */
export function BotTasksPage({ search }: { search: BotTasksSearch }) {
  const navigate = useNavigate();
  const filter: TaskFilter = {
    ...(search.type ? { kind: search.type } : {}),
    ...(search.active ? { active: search.active === "on" } : {}),
    ...(search.q ? { q: search.q } : {}),
  };
  const list = useInfiniteQuery(tasksQuery(filter));
  const guildNames = useGuildNames();
  const access = useQuery(staffAccessQuery);
  const canManage = !!access.data && hasPermission(access.data, "discord.task.manage");
  const [q, setQ] = useState(search.q ?? "");
  const debounced = useDebounced(q.trim());
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const counts = list.data?.pages[0]?.counts;

  const go = (next: Partial<BotTasksSearch>, replace = false) =>
    void navigate({ to: "/admin/discord/tasks", search: { ...search, ...next }, replace });

  useEffect(() => {
    if ((search.q ?? "") === debounced) return;
    void navigate({ to: "/admin/discord/tasks", search: { ...search, q: debounced || undefined }, replace: true });
  }, [debounced, search, navigate]);

  const filtered = !!(search.active || search.q || search.type);
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={Bot}
        title="봇 작업"
        description="기수 서버의 역할부여·예약 메시지와 수료생 서버 역할부여를 정해진 일정에 실행해요."
        actions={
          canManage ? (
            <Button asChild>
              <Link
                to="/admin/discord/tasks"
                search={{
                  ...search,
                  task: "new",
                  step: "kind",
                  tab: undefined,
                  run_status: undefined,
                  run_cohort: undefined,
                }}
              >
                <Plus />
                작업 등록
              </Link>
            </Button>
          ) : null
        }
      />
      <div className="flex items-center gap-3">
        <Segmented
          label="켜짐"
          value={search.active ?? "all"}
          onChange={(v) =>
            go({
              active: v === "all" ? undefined : v,
              task: undefined,
              tab: undefined,
              run_status: undefined,
              run_cohort: undefined,
              step: undefined,
            })
          }
          options={ACTIVE_OPTIONS}
          className="w-56"
        />
        <div className="flex-1" />
        <div className="relative w-65">
          <Search aria-hidden className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            aria-label="작업 검색"
            placeholder="작업 이름 검색"
            value={q}
            maxLength={50}
            onChange={(e) => setQ(e.target.value)}
            className="pl-9"
          />
        </div>
      </div>
      <KindTabs search={search} counts={counts} />
      {list.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : list.isError ? (
        <ErrorState
          {...(list.error instanceof ApiError ? { description: list.error.message } : {})}
          onRetry={() => void list.refetch()}
        />
      ) : items.length === 0 ? (
        <EmptyState icon={Bot} title={filtered ? "조건에 맞는 작업이 없어요" : "봇 작업이 없어요"} />
      ) : (
        <div className="flex flex-col gap-1">
          <div
            role="table"
            aria-label="봇 작업"
            className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
          >
            <div role="row" className={cn(COLUMNS, "bg-muted px-4 py-2.5 text-caption text-muted-foreground")}>
              {["작업", "종류", "일정", "대상", "대상 상태", "다음 실행"].map((h) => (
                <span key={h} role="columnheader">
                  {h}
                </span>
              ))}
            </div>
            {items.map((t) => (
              <TaskRow
                key={t.id}
                task={t}
                search={search}
                active={t.id === search.task}
                guildName={t.guild_target ? (guildNames?.get(t.guild_target.guild_id) ?? null) : null}
              />
            ))}
          </div>
          {list.hasNextPage ? (
            <LoadMore
              loading={list.isFetchingNextPage}
              label="작업을 더 불러오는 중…"
              onVisible={() => void list.fetchNextPage()}
            />
          ) : null}
        </div>
      )}
      {search.task === "new" ? (
        <NewTaskSheet
          step={search.step}
          onStep={(step) => go({ step })}
          onDone={(id) =>
            go({ task: id, step: undefined, tab: undefined, run_status: undefined, run_cohort: undefined })
          }
        />
      ) : search.task !== undefined ? (
        <BotTaskSheet
          id={search.task}
          search={search}
          onClose={() =>
            go({ task: undefined, tab: undefined, run_status: undefined, run_cohort: undefined, step: undefined })
          }
        />
      ) : null}
    </div>
  );
}

/** 종류 탭: 전체 · 역할부여 · 예약 메시지 · 수료생 서버 + 건수 (G28·F126) */
function KindTabs({ search, counts }: { search: BotTasksSearch; counts: TaskKindCounts | undefined }) {
  const tabs: { value: TaskKind | undefined; label: string; n: number | undefined }[] = [
    {
      value: undefined,
      label: "전체",
      n: counts ? counts.ROLE_AUTOMATION + counts.RESERVATION_MESSAGE + counts.ALUMNI : undefined,
    },
    ...KIND_ORDER.map((k) => ({ value: k, label: KIND_LABELS[k], n: counts?.[k] })),
  ];
  return (
    <nav aria-label="종류">
      <ul className="flex gap-1 border-b border-border">
        {tabs.map((t) => (
          <li key={t.label}>
            <Link
              to="/admin/discord/tasks"
              search={{
                ...search,
                type: t.value,
                task: undefined,
                tab: undefined,
                run_status: undefined,
                run_cohort: undefined,
                step: undefined,
              }}
              aria-current={search.type === t.value ? "page" : undefined}
              aria-label={t.n === undefined ? t.label : `${t.label} ${t.n}`}
              className={cn(
                "-mb-px inline-flex h-10 items-center gap-1.5 border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                search.type === t.value
                  ? "border-primary text-primary-text"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {t.label}
              {t.n !== undefined ? <span>{t.n}</span> : null}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function TaskRow({
  task: t,
  search,
  active,
  guildName,
}: {
  task: BotTaskListItem;
  search: BotTasksSearch;
  active: boolean;
  guildName: string | null;
}) {
  const c = t.target_status_counts;
  return (
    <div
      role="row"
      aria-label={t.name}
      className={cn(COLUMNS, "relative border-t border-border px-4 py-3 hover:bg-accent/60", active && "bg-accent/60")}
    >
      <span role="cell" className="flex min-w-0 flex-col">
        <span className="flex min-w-0 items-center gap-2">
          <Link
            to="/admin/discord/tasks"
            search={{
              ...search,
              task: t.id,
              tab: undefined,
              run_status: undefined,
              run_cohort: undefined,
              step: undefined,
            }}
            className="truncate text-body-strong text-foreground after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-ring"
          >
            {t.name}
          </Link>
          {t.is_active ? null : <Badge variant="secondary">꺼짐</Badge>}
        </span>
        {t.description ? <span className="truncate text-caption text-muted-foreground">{t.description}</span> : null}
      </span>
      <span role="cell">
        <KindBadge kind={taskKind(t)} />
      </span>
      <span role="cell" className="truncate text-body text-foreground">
        {scheduleSummary(t, (at) => formatKst(at, "yy.MM.dd HH:mm"))}
      </span>
      <span role="cell" className="truncate text-body text-foreground tabular-nums">
        {t.target_type === "ALUMNI" ? (
          <span className={cn(!t.guild_target?.is_active && "text-muted-foreground")}>
            {guildName ?? "수료생 서버"}
            {t.guild_target?.is_active ? "" : " (꺼짐)"}
          </span>
        ) : t.target_count ? (
          `${t.active_target_count} / ${t.target_count}개 기수`
        ) : (
          <span className="text-muted-foreground">대상 없음</span>
        )}
      </span>
      <span role="cell" className="text-body text-foreground tabular-nums">
        {t.target_type === "ALUMNI" ? (
          <span className="text-muted-foreground">—</span>
        ) : t.target_count ? (
          <span className="flex gap-2">
            <span>대기 {c.waiting}</span>
            <span>진행 {c.in_progress}</span>
            <span className="text-muted-foreground">종료 {c.ended}</span>
          </span>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </span>
      <span role="cell" className="text-body text-foreground tabular-nums">
        {t.next_run_at ? formatKst(t.next_run_at, "MM.dd HH:mm") : <span className="text-muted-foreground">없음</span>}
      </span>
    </div>
  );
}

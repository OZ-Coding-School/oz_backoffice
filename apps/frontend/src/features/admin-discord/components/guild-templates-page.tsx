import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { LayoutTemplate, Plus, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { ApiError } from "@/api/errors";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { staffAccessQuery } from "@/features/staff/api";
import { pickableCohorts } from "@/features/staff/current-cohort";
import { formatKst } from "@/lib/datetime";
import { useDebounced } from "@/lib/use-debounced";
import { cn } from "@/lib/utils";

import {
  roleCount,
  GUILD_TEMPLATE_SCOPE_LABELS,
  GUILD_TEMPLATE_SCOPES,
  canCreateGuildTemplate,
  guildTemplatesQuery,
  type GuildTemplateFilter,
  type GuildTemplateScope,
  type GuildTemplateScopeCounts,
  type GuildTemplateSummary,
} from "../guild-templates";
import { GuildTemplateScopeBadge } from "./guild-template-parts";
import { GuildTemplateSheet } from "./guild-template-sheet";
import type { TemplateStep } from "../guild-template-wizard";

export type GuildTemplateTab = "roles" | "channels";

export interface GuildTemplatesSearch extends GuildTemplateFilter {
  /** 템플릿 패널 (`new`는 추가) */
  template?: string;
  /** 추가할 때 복제할 템플릿 (F132) */
  copy?: string;
  /** 패널 탭 (없으면 정보) */
  tab?: GuildTemplateTab;
  /** 등록·수정 위저드 단계 (F138, 있으면 위저드) */
  step?: TemplateStep;
}

const ALL = "all";
// 칸 폭을 고정하고 남는 폭은 템플릿 이름 칸이 받는다
const COLUMNS = "grid grid-cols-[minmax(0,1fr)_72px_180px_200px_80px_88px] items-center gap-4";

/** 디스코드 › 서버 템플릿 (FD-6a·F131): 범위 탭 + 건수 · 과정 · 검색, 표 → 넓은 패널 */
export function GuildTemplatesPage({ search }: { search: GuildTemplatesSearch }) {
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  const filter: GuildTemplateFilter = {
    ...(search.scope ? { scope: search.scope } : {}),
    ...(search.bootcamp ? { bootcamp: search.bootcamp } : {}),
    ...(search.q ? { q: search.q } : {}),
  };
  const list = useInfiniteQuery(guildTemplatesQuery(filter));
  const [q, setQ] = useState(search.q ?? "");
  const debounced = useDebounced(q.trim());
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const counts = list.data?.pages[0]?.counts;
  const bootcamps = useMemo(() => {
    const seen = new Map<string, string>();
    for (const c of pickableCohorts(access.data?.cohorts ?? [])) seen.set(c.bootcamp_id, c.bootcamp_name);
    return [...seen].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name, "ko"));
  }, [access.data]);

  const go = (next: Partial<GuildTemplatesSearch>, replace = false) =>
    void navigate({ to: "/admin/discord/guild-templates", search: { ...search, ...next }, replace });

  // 검색어는 입력이 멈추면 주소에 반영한다
  useEffect(() => {
    if ((search.q ?? "") === debounced) return;
    void navigate({
      to: "/admin/discord/guild-templates",
      search: { ...search, q: debounced || undefined },
      replace: true,
    });
  }, [debounced, search, navigate]);

  const filtered = !!(search.scope || search.bootcamp || search.q);
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={LayoutTemplate}
        title="서버 템플릿"
        description="새 기수 서버에 만들 역할·카테고리·채널 구성이에요. {기수}처럼 변수를 넣으면 기수마다 이름을 바꿔 만들어요."
        actions={
          access.data && canCreateGuildTemplate(access.data) ? (
            <Button asChild>
              <Link
                to="/admin/discord/guild-templates"
                search={{ ...search, template: "new", copy: undefined, tab: undefined, step: "info" }}
              >
                <Plus aria-hidden className="size-4" />
                템플릿 추가
              </Link>
            </Button>
          ) : null
        }
      />
      <div className="flex items-center gap-3">
        <Select
          value={search.bootcamp ?? ALL}
          onValueChange={(v) => go({ bootcamp: v === ALL ? undefined : v, template: undefined, tab: undefined })}
        >
          <SelectTrigger aria-label="과정" className="w-64">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>모든 과정</SelectItem>
            {bootcamps.map((b) => (
              <SelectItem key={b.id} value={b.id}>
                {b.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <div className="flex-1" />
        <div className="relative w-65">
          <Search aria-hidden className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            aria-label="템플릿 검색"
            placeholder="템플릿 이름 검색"
            value={q}
            maxLength={50}
            onChange={(e) => setQ(e.target.value)}
            className="pl-9"
          />
        </div>
      </div>
      <ScopeTabs search={search} counts={counts} />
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
        <EmptyState
          icon={LayoutTemplate}
          title={filtered ? "조건에 맞는 템플릿이 없어요" : "서버 템플릿이 없어요"}
          {...(!filtered
            ? { description: "기수 서버에 만들 구성을 템플릿으로 만들어 두면 새 기수마다 그대로 적용해요." }
            : {})}
        />
      ) : (
        <div className="flex flex-col gap-1">
          <div
            role="table"
            aria-label="서버 템플릿"
            className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
          >
            <div role="row" className={cn(COLUMNS, "bg-muted px-4 py-2.5 text-caption text-muted-foreground")}>
              {["템플릿", "범위", "과정", "구성", "적용 기수", "수정일"].map((h) => (
                <span key={h} role="columnheader">
                  {h}
                </span>
              ))}
            </div>
            {items.map((t) => (
              <TemplateRow key={t.id} template={t} search={search} active={t.id === search.template} />
            ))}
          </div>
          {list.hasNextPage ? (
            <LoadMore
              loading={list.isFetchingNextPage}
              label="템플릿을 더 불러오는 중…"
              onVisible={() => void list.fetchNextPage()}
            />
          ) : null}
        </div>
      )}
      {search.template ? (
        <GuildTemplateSheet
          id={search.template}
          search={search}
          onClose={() => go({ template: undefined, copy: undefined, tab: undefined, step: undefined })}
        />
      ) : null}
    </div>
  );
}

/** 범위 탭: 전체 · 과정 · 공통 + 건수 (과정·공통 필터만 뺀 같은 조건, G30) */
function ScopeTabs({ search, counts }: { search: GuildTemplatesSearch; counts: GuildTemplateScopeCounts | undefined }) {
  const tabs: { value: GuildTemplateScope | undefined; label: string; n: number | undefined }[] = [
    { value: undefined, label: "전체", n: counts?.ALL },
    ...GUILD_TEMPLATE_SCOPES.map((s) => ({ value: s, label: GUILD_TEMPLATE_SCOPE_LABELS[s], n: counts?.[s] })),
  ];
  return (
    <nav aria-label="범위">
      <ul className="flex gap-1 border-b border-border">
        {tabs.map((t) => (
          <li key={t.label}>
            <Link
              to="/admin/discord/guild-templates"
              search={{ ...search, scope: t.value, template: undefined, tab: undefined }}
              aria-current={search.scope === t.value ? "page" : undefined}
              aria-label={t.n === undefined ? t.label : `${t.label} ${t.n}`}
              className={cn(
                "-mb-px inline-flex h-10 items-center gap-1.5 border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                search.scope === t.value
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

function TemplateRow({
  template: t,
  search,
  active,
}: {
  template: GuildTemplateSummary;
  search: GuildTemplatesSearch;
  active: boolean;
}) {
  return (
    <div
      role="row"
      aria-label={t.name}
      className={cn(COLUMNS, "relative border-t border-border px-4 py-3 hover:bg-accent/60", active && "bg-accent/60")}
    >
      <span role="cell" className="flex min-w-0 flex-col">
        <Link
          to="/admin/discord/guild-templates"
          search={{ ...search, template: t.id, tab: undefined }}
          className="truncate text-body-strong text-foreground after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-ring"
        >
          {t.name}
        </Link>
        {t.description ? <span className="truncate text-caption text-muted-foreground">{t.description}</span> : null}
      </span>
      <span role="cell">
        <GuildTemplateScopeBadge bootcampId={t.bootcamp_id} />
      </span>
      <span
        role="cell"
        className={cn("truncate text-body", t.bootcamp_name ? "text-foreground" : "text-muted-foreground")}
      >
        {t.bootcamp_name ?? "모든 과정"}
      </span>
      <span role="cell" className="truncate text-body text-foreground tabular-nums">
        {`역할 ${roleCount(t)} · 카테고리 ${t.counts.categories} · 채널 ${t.counts.channels}`}
      </span>
      <span role="cell" className="text-body text-foreground tabular-nums">
        {t.applied_cohort_count ? `${t.applied_cohort_count}개` : <span className="text-muted-foreground">—</span>}
      </span>
      <span role="cell" className="text-body text-muted-foreground tabular-nums">
        {t.updated_at ? formatKst(t.updated_at, "yy.MM.dd") : "—"}
      </span>
    </div>
  );
}

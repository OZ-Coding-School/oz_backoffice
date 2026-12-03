import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { MessageSquareText, Plus, Search } from "lucide-react";
import { useEffect, useState } from "react";

import { ApiError } from "@/api/errors";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { CohortChooser } from "@/features/staff/components/cohort-picker";
import { hasPermission, staffAccessQuery } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";
import { useDebounced } from "@/lib/use-debounced";
import { cn } from "@/lib/utils";

import {
  CATEGORY_LABELS,
  CATEGORY_ORDER,
  SCOPE_LABELS,
  SCOPE_ORDER,
  scopeTarget,
  templatesQuery,
  type MessageTemplate,
  type TemplateCategory,
  type TemplateFilter,
  type TemplateScope,
} from "../message-templates";
import { ScopeBadge } from "./template-parts";
import { TemplateSheet } from "./template-sheet";

export interface TemplatesSearch extends TemplateFilter {
  /** 템플릿 패널 (`new`는 추가) */
  template?: string;
}

const ALL = "all";
// 칸 폭을 고정하고 남는 폭은 템플릿 이름 칸이 받는다
const COLUMNS = "grid grid-cols-[minmax(0,1fr)_80px_180px_128px_64px_104px] items-center gap-4";

/** 디스코드 › 메시지 템플릿 (FD-3·F122): 범위 탭 + 건수 · 과정/기수 · 분류 · 검색, 표 → 넓은 패널 */
export function MessageTemplatesPage({ search }: { search: TemplatesSearch }) {
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  const canManage = !!access.data && hasPermission(access.data, "discord.message_template.manage");
  const filter: TemplateFilter = {
    ...(search.scope ? { scope: search.scope } : {}),
    ...(search.category ? { category: search.category } : {}),
    ...(search.bootcamp ? { bootcamp: search.bootcamp } : {}),
    ...(search.cohort ? { cohort: search.cohort } : {}),
    ...(search.q ? { q: search.q } : {}),
  };
  const list = useInfiniteQuery(templatesQuery(filter));
  const [q, setQ] = useState(search.q ?? "");
  const debounced = useDebounced(q.trim());
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const counts = list.data?.pages[0]?.counts;

  const go = (next: Partial<TemplatesSearch>, replace = false) =>
    void navigate({ to: "/admin/discord/message-templates", search: { ...search, ...next }, replace });

  // 검색어는 입력이 멈추면 주소에 반영한다
  useEffect(() => {
    if ((search.q ?? "") === debounced) return;
    void navigate({
      to: "/admin/discord/message-templates",
      search: { ...search, q: debounced || undefined },
      replace: true,
    });
  }, [debounced, search, navigate]);

  const filtered = !!(search.category || search.bootcamp || search.cohort || search.q);
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={MessageSquareText}
        title="메시지 템플릿"
        description="예약 메시지 작업에 쓰는 본문이에요. {기수}처럼 변수를 넣으면 보낼 때 기수마다 바꿔 보내요."
        actions={
          canManage ? (
            <Button asChild>
              <Link to="/admin/discord/message-templates" search={{ ...search, template: "new" }}>
                <Plus aria-hidden className="size-4" />
                템플릿 추가
              </Link>
            </Button>
          ) : null
        }
      />
      <div className="flex items-center gap-3">
        <CohortChooser
          variant="field"
          label="과정 / 기수"
          allLabel="모든 과정·기수"
          remember={false}
          cohorts={access.data?.cohorts ?? []}
          value={search.cohort}
          bootcampValue={search.bootcamp}
          onPick={(c) => go({ cohort: c?.id, bootcamp: undefined, template: undefined })}
          onPickBootcamp={(b) => go({ bootcamp: b.id, cohort: undefined, template: undefined })}
        />
        <Select
          value={search.category ?? ALL}
          onValueChange={(v) => go({ category: v === ALL ? undefined : (v as TemplateCategory), template: undefined })}
        >
          <SelectTrigger aria-label="분류" className="w-44">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>모든 분류</SelectItem>
            {CATEGORY_ORDER.map((c) => (
              <SelectItem key={c} value={c}>
                {CATEGORY_LABELS[c]}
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
          icon={MessageSquareText}
          title={filtered || search.scope ? "조건에 맞는 템플릿이 없어요" : "메시지 템플릿이 없어요"}
          {...(!filtered && !search.scope && canManage
            ? { description: "[템플릿 추가]로 자주 보내는 안내문을 만들어 두면 예약 메시지 작업에서 골라 써요." }
            : {})}
        />
      ) : (
        <div className="flex flex-col gap-1">
          <div
            role="table"
            aria-label="메시지 템플릿"
            className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
          >
            <div role="row" className={cn(COLUMNS, "bg-muted px-4 py-2.5 text-caption text-muted-foreground")}>
              {["템플릿", "범위", "과정·기수", "분류", "변수", "수정일"].map((h) => (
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
        <TemplateSheet
          id={search.template}
          search={search}
          onCreated={(id) => go({ template: id }, true)}
          onClose={() => go({ template: undefined })}
        />
      ) : null}
    </div>
  );
}

/** 범위 탭: 전체 보기 · 공통 · 과정 · 기수 + 건수 (범위 필터만 뺀 같은 조건, G26) */
function ScopeTabs({ search, counts }: { search: TemplatesSearch; counts: Record<TemplateScope, number> | undefined }) {
  const tabs: { value: TemplateScope | undefined; label: string; n: number | undefined }[] = [
    { value: undefined, label: "전체 보기", n: counts ? counts.ALL + counts.BOOTCAMP + counts.COHORT : undefined },
    ...SCOPE_ORDER.map((s) => ({ value: s, label: SCOPE_LABELS[s], n: counts?.[s] })),
  ];
  return (
    <nav aria-label="범위">
      <ul className="flex gap-1 border-b border-border">
        {tabs.map((t) => (
          <li key={t.label}>
            <Link
              to="/admin/discord/message-templates"
              search={{ ...search, scope: t.value, template: undefined }}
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
  template: MessageTemplate;
  search: TemplatesSearch;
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
          to="/admin/discord/message-templates"
          search={{ ...search, template: t.id }}
          className="truncate text-body-strong text-foreground after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-ring"
        >
          {t.name}
        </Link>
        {t.description ? <span className="truncate text-caption text-muted-foreground">{t.description}</span> : null}
      </span>
      <span role="cell">
        <ScopeBadge scope={t.scope} />
      </span>
      <span
        role="cell"
        className={cn("truncate text-body", t.scope === "ALL" ? "text-muted-foreground" : "text-foreground")}
      >
        {scopeTarget(t)}
      </span>
      <span role="cell">
        <Badge variant="outline">{CATEGORY_LABELS[t.category]}</Badge>
      </span>
      <span role="cell" className="text-body text-foreground tabular-nums">
        {t.variables.length ? `${t.variables.length}개` : <span className="text-muted-foreground">—</span>}
      </span>
      <span role="cell" className="text-body text-muted-foreground tabular-nums">
        {t.updated_at ? formatKst(t.updated_at, "yy.MM.dd") : "—"}
      </span>
    </div>
  );
}

import { FolderClosed, Hash, Shield, Volume2 } from "lucide-react";
import { useId, useState, type ReactNode } from "react";

import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";

import {
  ACTION_LABELS,
  ACTION_ORDER,
  groupItems,
  ITEM_STATUS_LABELS,
  type AppliedItem,
  type PlanAction,
  type PlanItem,
  type PlanSummary,
} from "../guild-template-apply";
import { RoleDot } from "./guild-template-parts";

const ACTION_VARIANTS: Record<PlanAction, BadgeProps["variant"]> = {
  CREATE: "success",
  UPDATE: "info",
  UNCHANGED: "secondary",
  CONFLICT: "warning",
  SKIP: "dashed",
};

const ITEM_STATUS_VARIANTS: Record<NonNullable<AppliedItem["status"]>, BadgeProps["variant"]> = {
  SUCCEEDED: "success",
  FAILED: "destructive",
  SKIPPED: "dashed",
};

export function ActionBadge({ action }: { action: PlanAction }) {
  return <Badge variant={ACTION_VARIANTS[action]}>{ACTION_LABELS[action]}</Badge>;
}

/** 요약 칸: 생성·변경·그대로·충돌·건너뜀 건수 (F135) */
export function PlanSummaryTiles({ summary }: { summary: PlanSummary }) {
  const count: Record<PlanAction, number> = {
    CREATE: summary.create,
    UPDATE: summary.update,
    UNCHANGED: summary.unchanged,
    CONFLICT: summary.conflict,
    SKIP: summary.skip,
  };
  return (
    <dl aria-label="항목 요약" className="grid grid-cols-5 gap-2">
      {ACTION_ORDER.map((a) => (
        <div key={a} className="flex flex-col gap-1 rounded-xl border border-border bg-card px-3 py-2.5">
          <dt className="flex items-center gap-1.5 text-caption text-muted-foreground">
            <span
              aria-hidden
              className={cn(
                "size-2 rounded-full",
                a === "CREATE" && "bg-success",
                a === "UPDATE" && "bg-info",
                a === "UNCHANGED" && "bg-muted-foreground/40",
                a === "CONFLICT" && "bg-warning",
                a === "SKIP" && "border border-dashed border-muted-foreground",
              )}
            />
            {ACTION_LABELS[a]}
          </dt>
          <dd className="text-h3 text-foreground tabular-nums">{count[a]}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * 항목 목록 (F135): 역할 | 카테고리·채널 묶음. 처음엔 '그대로'를 숨기고 스위치로 보인다.
 * 적용 결과면 항목마다 결과 배지(성공·실패·건너뜀, 아직이면 대기)와 사유를 함께 보인다.
 */
export function PlanItemList({
  items,
  results = false,
}: {
  items: readonly (PlanItem | AppliedItem)[];
  results?: boolean;
}) {
  const id = useId();
  const [showUnchanged, setShowUnchanged] = useState(false);
  const unchanged = items.filter((i) => i.action === "UNCHANGED").length;
  const visible = showUnchanged ? items : items.filter((i) => i.action !== "UNCHANGED");
  const { roles, channels } = groupItems(visible);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-2.5">
        <Switch id={`${id}-unchanged`} checked={showUnchanged} onCheckedChange={setShowUnchanged} />
        <label htmlFor={`${id}-unchanged`} className="text-body text-foreground">
          그대로인 항목도 보기
        </label>
        <span className="text-caption text-muted-foreground">{unchanged}개</span>
      </div>
      <ItemGroup title="역할" icon={<Shield aria-hidden className="size-4" />} items={roles} results={results} />
      <ItemGroup
        title="카테고리·채널"
        icon={<FolderClosed aria-hidden className="size-4" />}
        items={channels}
        results={results}
      />
    </div>
  );
}

function ItemGroup({
  title,
  icon,
  items,
  results,
}: {
  title: string;
  icon: ReactNode;
  items: readonly (PlanItem | AppliedItem)[];
  results: boolean;
}) {
  return (
    <section aria-label={title} className="overflow-hidden rounded-xl border border-border bg-card">
      <h4 className="flex items-center gap-2 border-b border-border bg-muted/40 px-4 py-2.5 text-body-strong text-foreground">
        <span className="text-muted-foreground">{icon}</span>
        {title}
        <span className="text-caption text-muted-foreground tabular-nums">{items.length}</span>
      </h4>
      {items.length === 0 ? (
        <p className="px-4 py-3 text-body text-muted-foreground">바뀌는 항목이 없어요.</p>
      ) : (
        <ul className="divide-y divide-border">
          {items.map((item) => (
            <ItemRow key={item.id} item={item} results={results} />
          ))}
        </ul>
      )}
    </section>
  );
}

function ItemRow({ item, results }: { item: PlanItem | AppliedItem; results: boolean }) {
  const status = "status" in item ? item.status : null;
  const error = "error" in item ? item.error : null;
  const note = [item.changes.length ? `바뀔 설정: ${item.changes.join(", ")}` : null, item.reason]
    .filter(Boolean)
    .join(" · ");
  return (
    <li aria-label={itemLabel(item)} className="flex items-start gap-3 px-4 py-2.5">
      <span className="mt-0.5 shrink-0">
        <ActionBadge action={item.action} />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex min-w-0 items-center gap-1.5 text-body text-foreground">
          <ItemIcon item={item} />
          {item.parent ? <span className="shrink-0 text-muted-foreground">{item.parent} ›</span> : null}
          <span className="min-w-0 truncate">{item.name}</span>
          {item.repeat_label ? <Badge variant="info">{`여러 개 · ${item.repeat_label}`}</Badge> : null}
        </span>
        {note ? <span className="text-caption text-muted-foreground">{note}</span> : null}
        {error ? <span className="text-caption text-destructive-text">{error}</span> : null}
      </div>
      {results ? (
        <span className="mt-0.5 shrink-0">
          {status ? (
            <Badge variant={ITEM_STATUS_VARIANTS[status]}>{ITEM_STATUS_LABELS[status]}</Badge>
          ) : (
            <Badge variant="outline">대기</Badge>
          )}
        </span>
      ) : null}
    </li>
  );
}

function ItemIcon({ item }: { item: PlanItem }) {
  if (item.kind === "ROLE") return <RoleDot color={item.color ?? null} />;
  if (item.kind === "CATEGORY") return <FolderClosed aria-hidden className="size-4 shrink-0 text-muted-foreground" />;
  if (item.kind === "CHANNEL")
    return item.channel_type === "VOICE" ? (
      <Volume2 aria-hidden className="size-4 shrink-0 text-muted-foreground" />
    ) : (
      <Hash aria-hidden className="size-4 shrink-0 text-muted-foreground" />
    );
  return <Shield aria-hidden className="size-4 shrink-0 text-muted-foreground" />;
}

function itemLabel(item: PlanItem): string {
  const where = item.parent ? `${item.parent} › ${item.name}` : item.name;
  return `${ACTION_LABELS[item.action]} ${where}`;
}

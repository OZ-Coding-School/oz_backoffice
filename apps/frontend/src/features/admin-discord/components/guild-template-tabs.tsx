import { ChevronDown, ChevronRight, Folder, Hash, Lock, Volume2, type LucideIcon } from "lucide-react";
import { useState } from "react";

import { PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

import { DANGEROUS_PERMISSIONS, PERMISSION_GROUPS, PERMISSION_LABELS } from "../api";
import { groupOverrideStyle } from "../guild-template-draft";
import {
  fillGroupValue,
  groupRepeatLabel,
  groupRoleEntries,
  groupVariable,
  isPrivate,
  type GuildTemplateContent,
  type TemplateCategory,
  type TemplateChannel,
  type TemplateOverwrite,
  type TemplateRoleStyle,
} from "../guild-templates";
import {
  OverwriteBadge,
  OverwriteRoleName,
  RoleDot,
  TemplateText,
  TreeGroupDivider,
  TreeSectionLabel,
} from "./guild-template-parts";

const ICONS: Record<"TEXT" | "VOICE" | "CATEGORY", LucideIcon> = { TEXT: Hash, VOICE: Volume2, CATEGORY: Folder };
const TYPE_LABELS = { TEXT: "텍스트 채널", VOICE: "음성 채널", CATEGORY: "카테고리" } as const;
const OVERWRITE_HELP = "상속은 카테고리·서버 기본 권한을 따라요. @everyone은 서버의 모든 멤버예요.";

/** 그룹마다 만드는 항목 (G36): 그룹형 템플릿에서만 */
const repeated = (x: { per_group?: boolean } | null | undefined) => !!x?.per_group;

/** 역할 목록의 한 줄: 기본 템플릿의 역할 또는 그룹 역할(그룹 역할 · 역할 구분별, G36·G37) */
type RoleEntry = {
  key: string;
  name: string;
  style: TemplateRoleStyle;
  /** 그룹 역할이면 역할 구분(없으면 null), 기본 템플릿의 역할이면 undefined */
  roleKind?: string | null;
  /** 만들어질 그룹 역할이면 그 예시 그룹과 따로 둔 설정 여부 (G38·F152) */
  value?: string;
  own?: boolean;
};

const rowClass = (active: boolean) =>
  cn(
    "flex h-8 w-full min-w-0 items-center gap-2 rounded-md px-2 text-left text-body text-foreground outline-none transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring",
    active && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
  );

/** 역할 탭: 왼쪽 위치 높은 순 목록(그룹형은 그룹 역할만, G39) + 오른쪽 고른 역할 (F131·F150) */
export function TemplateRolesTab({ content }: { content: GuildTemplateContent }) {
  // 그룹형에는 공통 역할이 없다 (G39)
  const common: RoleEntry[] = content.group
    ? []
    : (content.roles ?? []).map((r) => ({ key: r.key, name: r.name, style: r }));
  const grouped: RoleEntry[] = groupRoleEntries(content).map((g) => ({
    key: g.ref,
    name: g.name,
    style: g.style,
    roleKind: g.roleKind,
  }));
  // 만들어질 그룹 역할: 예시 그룹마다 그룹 역할 → 역할 구분, 따로 둔 설정이 있으면 그 설정 (F152)
  const variable = groupVariable(content);
  const expanded: RoleEntry[] = (content.group?.example_values ?? [])
    .map((v) => v.trim())
    .filter(Boolean)
    .flatMap((value) =>
      grouped.map((g) => {
        const own = groupOverrideStyle(content, value, g.roleKind ?? null);
        return {
          ...g,
          key: `x:${value}\n${g.key}`,
          name: variable ? fillGroupValue(g.name, variable, value) : g.name,
          style: own ?? g.style,
          value,
          own: !!own,
        };
      }),
    );
  const all = [...common, ...grouped, ...expanded];
  const [selected, setSelected] = useState<string | undefined>(all[0]?.key);
  const role = all.find((r) => r.key === selected);
  if (all.length === 0) {
    return <p className="p-6 text-body text-muted-foreground">템플릿에 역할이 없어요.</p>;
  }
  const item = (r: RoleEntry) => (
    <li key={r.key}>
      <button
        type="button"
        aria-current={r.key === selected ? "true" : undefined}
        onClick={() => setSelected(r.key)}
        className={rowClass(r.key === selected)}
      >
        <RoleDot color={r.style.color ?? null} />
        <TemplateText text={r.name} className="min-w-0 flex-1 truncate" />
        {r.own ? <span className="shrink-0 text-caption text-primary">따로</span> : null}
      </button>
    </li>
  );
  const subLabel = (title: string, caption: string) => (
    <div className="flex flex-col gap-0.5 px-2">
      <h4 className="text-caption-strong text-muted-foreground">{title}</h4>
      <span className="text-caption text-muted-foreground">{caption}</span>
    </div>
  );
  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex w-72 shrink-0 flex-col gap-2 overflow-y-auto border-r border-border p-4">
        <p className="px-2 text-caption text-muted-foreground">위에 있을수록 높은 역할이에요</p>
        <nav aria-label="역할 목록" className="flex flex-col gap-2">
          {common.length ? <ul className="flex flex-col gap-0.5">{common.map(item)}</ul> : null}
          {grouped.length ? (
            <>
              <TreeSectionLabel>{`그룹 역할 · ${groupRepeatLabel(content)}`}</TreeSectionLabel>
              {subLabel("새 그룹 기본값", "이름 규칙과 기본 설정 · 따로 두지 않은 역할과 적용할 때 더한 그룹이 따라요")}
              <ul aria-label="새 그룹 기본값 목록" className="flex flex-col gap-0.5">
                {grouped.map(item)}
              </ul>
              {expanded.length ? (
                <>
                  <div className="border-t border-border pt-2">
                    {subLabel("만들어질 그룹 역할", `예시 ${variable ?? "그룹"}마다 · 따로 둔 역할은 '따로'`)}
                  </div>
                  <ul aria-label="만들어질 그룹 역할 목록" className="flex flex-col gap-0.5">
                    {expanded.map(item)}
                  </ul>
                </>
              ) : null}
            </>
          ) : null}
        </nav>
      </div>
      <div className="min-w-0 flex-1 overflow-y-auto p-6">
        {role ? <RoleView key={role.key} content={content} entry={role} /> : null}
      </div>
    </div>
  );
}

/** 예시 값으로 만들어지는 이름에 보여 줄 그룹 수 */
const SHOWN_GROUPS = 3;

function RoleView({ content, entry }: { content: GuildTemplateContent; entry: RoleEntry }) {
  const r = entry.style;
  const variable = groupVariable(content);
  const isGroup = entry.roleKind !== undefined;
  const examples = (content.group?.example_values ?? []).map((v) => v.trim()).filter(Boolean);
  const granted = new Set(r.permissions ?? []);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex min-w-0 items-center gap-2">
        <RoleDot color={r.color ?? null} />
        <h3 className="truncate text-h3 text-foreground">
          <TemplateText text={entry.name} />
        </h3>
      </div>
      <PanelSection title="기본 정보">
        {entry.value !== undefined ? (
          <>
            <PanelRow label={variable ?? "그룹"}>{entry.value}</PanelRow>
            <PanelRow label="역할 구분">
              {entry.roleKind ?? <span className="text-muted-foreground">없음 (그룹 역할)</span>}
            </PanelRow>
            <PanelRow label="설정" help="따로 두지 않으면 새 그룹 기본값을 따라요.">
              {entry.own ? "따로 설정" : "기본값 따름"}
            </PanelRow>
          </>
        ) : isGroup ? (
          <>
            <PanelRow label="만드는 개수">그룹마다</PanelRow>
            <PanelRow
              label="역할 구분"
              help="같은 그룹 안에서 역할을 나눈 이름이에요. 채널 권한에서 '같은 그룹의 ○○ 역할'로 써요."
            >
              {entry.roleKind ?? <span className="text-muted-foreground">없음 (그룹 역할)</span>}
            </PanelRow>
            {variable && examples.length ? (
              <PanelRow label="예시 이름" top="text">
                <span className="font-normal">
                  {`${examples
                    .slice(0, SHOWN_GROUPS)
                    .map((v) => fillGroupValue(entry.name, variable, v))
                    .join(", ")}${examples.length > SHOWN_GROUPS ? ` … 총 ${examples.length}개` : ""}`}
                </span>
              </PanelRow>
            ) : null}
          </>
        ) : null}
        <PanelRow label="색">
          {r.color ? (
            <span className="flex items-center gap-2 font-normal">
              <RoleDot color={r.color} />
              <span className="tabular-nums">{r.color}</span>
            </span>
          ) : (
            <span className="font-normal text-muted-foreground">기본 색</span>
          )}
        </PanelRow>
        <PanelRow label="따로 표시" help="멤버 목록에서 이 역할을 가진 멤버를 따로 묶어 보여 줘요.">
          {r.hoist ? "예" : "아니요"}
        </PanelRow>
        <PanelRow label="멘션 허용" help="모든 멤버가 @역할로 이 역할을 멘션할 수 있어요.">
          {r.mentionable ? "예" : "아니요"}
        </PanelRow>
      </PanelSection>
      <PanelSection title={`권한 ${granted.size}개`}>
        {granted.size === 0 ? (
          <p className="text-body text-muted-foreground">켠 권한이 없어요.</p>
        ) : (
          <dl className="flex flex-col gap-3">
            {PERMISSION_GROUPS.map((g) => {
              const on = g.items.filter((p) => granted.has(p));
              if (on.length === 0) return null;
              return (
                <div key={g.title} className="grid grid-cols-[96px_minmax(0,1fr)] gap-3">
                  <dt className="text-body text-muted-foreground">{g.title}</dt>
                  <dd className="flex flex-wrap gap-1.5">
                    {on.map((p) => (
                      <Badge key={p} variant={DANGEROUS_PERMISSIONS.has(p) ? "warning" : "outline"}>
                        {PERMISSION_LABELS[p]}
                      </Badge>
                    ))}
                  </dd>
                </div>
              );
            })}
          </dl>
        )}
      </PanelSection>
    </div>
  );
}

/** 채널 트리의 항목: 카테고리 키 또는 (카테고리 키 | 없음, 순번)의 채널 */
type Picked =
  | { kind: "category"; category: TemplateCategory }
  | { kind: "channel"; channel: TemplateChannel; category: TemplateCategory | null };

function pickId(category: string | null, index?: number): string {
  return index === undefined ? `cat:${category}` : `ch:${category ?? ""}:${index}`;
}

function findPicked(content: GuildTemplateContent, id: string | undefined): Picked | undefined {
  if (!id) return undefined;
  const loose = content.channels ?? [];
  for (const [i, ch] of loose.entries())
    if (pickId(null, i) === id) return { kind: "channel", channel: ch, category: null };
  for (const cat of content.categories ?? []) {
    if (pickId(cat.key) === id) return { kind: "category", category: cat };
    for (const [i, ch] of (cat.channels ?? []).entries()) {
      if (pickId(cat.key, i) === id) return { kind: "channel", channel: ch, category: cat };
    }
  }
  return undefined;
}

function firstId(content: GuildTemplateContent): string | undefined {
  if ((content.channels ?? []).length) return pickId(null, 0);
  const cat = content.categories?.[0];
  return cat ? pickId(cat.key) : undefined;
}

/** 채널 탭: 왼쪽 카테고리 트리 + 오른쪽 고른 카테고리·채널의 권한 (F131) */
export function TemplateChannelsTab({ content }: { content: GuildTemplateContent }) {
  const [selected, setSelected] = useState<string | undefined>(() => firstId(content));
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const loose = content.channels ?? [];
  const categories = content.categories ?? [];
  if (loose.length === 0 && categories.length === 0) {
    return <p className="p-6 text-body text-muted-foreground">템플릿에 카테고리·채널이 없어요.</p>;
  }
  const picked = findPicked(content, selected);
  const toggle = (key: string) =>
    setClosed((old) => {
      const next = new Set(old);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  // 공통 다음에 그룹마다 (F149): 공통 목록 안 그룹마다 채널은 구분선 아래
  const channelItems = (list: TemplateChannel[], cat: TemplateCategory | null) =>
    list.flatMap((ch, i) => {
      const id = pickId(cat?.key ?? null, i);
      const row = (
        <li key={id}>
          <TreeItem
            type={ch.type}
            name={ch.name}
            locked={isPrivate(cat && ch.sync_permissions ? (cat.overwrites ?? []) : (ch.overwrites ?? []))}
            active={selected === id}
            onSelect={() => setSelected(id)}
          />
        </li>
      );
      return repeated(ch) && !repeated(list[i - 1])
        ? [<TreeGroupDivider key="divider" content={content} />, row]
        : [row];
    });
  const commonCats = content.group ? categories.filter((k) => !repeated(k)) : categories;
  const groupCats = content.group ? categories.filter(repeated) : [];
  const categoryItem = (cat: TemplateCategory) => {
    const open = !closed.has(cat.key);
    return (
      <li key={cat.key}>
        <div className="flex items-center">
          <button
            type="button"
            aria-expanded={open}
            aria-label={`${cat.name} ${open ? "접기" : "펼치기"}`}
            onClick={() => toggle(cat.key)}
            className="inline-flex size-6 shrink-0 items-center justify-center rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
          >
            {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
          </button>
          <TreeItem
            type="CATEGORY"
            name={cat.name}
            locked={isPrivate(cat.overwrites ?? [])}
            active={selected === pickId(cat.key)}
            onSelect={() => setSelected(pickId(cat.key))}
          />
        </div>
        {open ? <ul className="flex flex-col gap-0.5 pl-6">{channelItems(cat.channels ?? [], cat)}</ul> : null}
      </li>
    );
  };

  return (
    <div className="flex min-h-0 flex-1">
      <div className="w-72 shrink-0 overflow-y-auto border-r border-border p-4">
        <nav aria-label="채널 목록">
          {content.group ? <TreeSectionLabel>공통</TreeSectionLabel> : null}
          {loose.length ? <ul className="flex flex-col gap-0.5">{channelItems(loose, null)}</ul> : null}
          {commonCats.length ? (
            <ul className={cn("flex flex-col gap-2", loose.length && "mt-2")}>{commonCats.map(categoryItem)}</ul>
          ) : null}
          {content.group ? (
            <>
              <div className="mt-4">
                <TreeSectionLabel>{groupRepeatLabel(content)}</TreeSectionLabel>
              </div>
              {groupCats.length ? (
                <ul className="flex flex-col gap-2">{groupCats.map(categoryItem)}</ul>
              ) : (
                <p className="px-2 text-caption text-muted-foreground">그룹마다 만드는 카테고리가 없어요.</p>
              )}
            </>
          ) : null}
        </nav>
      </div>
      <div className="min-w-0 flex-1 overflow-y-auto p-6">
        {picked ? <PickedView content={content} picked={picked} /> : null}
      </div>
    </div>
  );
}

function TreeItem({
  type,
  name,
  locked,
  active,
  onSelect,
}: {
  type: "TEXT" | "VOICE" | "CATEGORY";
  name: string;
  locked: boolean;
  active: boolean;
  onSelect: () => void;
}) {
  const Icon = ICONS[type];
  return (
    <button
      type="button"
      aria-current={active ? "true" : undefined}
      onClick={onSelect}
      className={cn(
        "flex h-8 w-full min-w-0 items-center gap-2 rounded-md px-2 text-left outline-none transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring",
        type === "CATEGORY" ? "text-body-strong text-muted-foreground" : "text-body text-foreground",
        active && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
      )}
    >
      <Icon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      <TemplateText text={name} className="min-w-0 flex-1 truncate" />
      {locked ? <Lock aria-label="비공개" className="size-3.5 shrink-0 text-muted-foreground" /> : null}
    </button>
  );
}

function PickedView({ content, picked }: { content: GuildTemplateContent; picked: Picked }) {
  const isCategory = picked.kind === "category";
  const node = isCategory ? picked.category : picked.channel;
  const type = isCategory ? "CATEGORY" : picked.channel.type;
  const Icon = ICONS[type];
  const synced = !isCategory && picked.category !== null && picked.channel.sync_permissions;
  const overwrites: TemplateOverwrite[] = synced
    ? (picked.category?.overwrites ?? [])
    : ((isCategory ? picked.category.overwrites : picked.channel.overwrites) ?? []);
  // 여러 개 만드는 카테고리 안 채널은 카테고리를 따라 만들어진다
  const parent = !isCategory && repeated(picked.category) ? picked.category : null;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex min-w-0 items-center gap-2">
        <Icon aria-hidden className="size-5 shrink-0 text-muted-foreground" />
        <h3 className="truncate text-h3 text-foreground">
          <TemplateText text={node.name} />
        </h3>
        {isPrivate(overwrites) ? <Lock aria-label="비공개" className="size-4 shrink-0 text-muted-foreground" /> : null}
      </div>
      <PanelSection title="기본 정보">
        <PanelRow label="종류">{TYPE_LABELS[type]}</PanelRow>
        {!isCategory ? (
          <PanelRow label="카테고리">
            {picked.category ? <TemplateText text={picked.category.name} /> : "카테고리 없음"}
          </PanelRow>
        ) : (
          <PanelRow label="채널">{`${(picked.category.channels ?? []).length}개`}</PanelRow>
        )}
        {!isCategory && picked.channel.type === "TEXT" ? (
          <PanelRow label="주제" top="text">
            {picked.channel.topic ? (
              <TemplateText text={picked.channel.topic} className="font-normal whitespace-pre-wrap" />
            ) : (
              <span className="font-normal text-muted-foreground">—</span>
            )}
          </PanelRow>
        ) : null}
        <PanelRow label="만드는 개수">
          {repeated(node) ? "그룹마다" : parent ? "카테고리를 따라 그룹마다" : "하나만"}
        </PanelRow>
      </PanelSection>
      <PanelSection title="역할별 권한">
        {synced ? <p className="text-body text-muted-foreground">카테고리 권한을 그대로 따라요.</p> : null}
        {overwrites.length === 0 ? (
          <p className="text-body text-muted-foreground">따로 정한 권한이 없어요. 서버 기본 권한을 따라요.</p>
        ) : (
          <div role="table" aria-label="역할별 권한" className="overflow-hidden rounded-md border border-border">
            <div
              role="row"
              className="grid grid-cols-[minmax(0,1fr)_96px_96px] bg-muted px-3 py-2 text-caption text-muted-foreground"
            >
              <span role="columnheader">역할</span>
              <span role="columnheader">채널 보기</span>
              <span role="columnheader">메시지 보내기</span>
            </div>
            {overwrites.map((o) => (
              <div
                key={o.role}
                role="row"
                className="grid grid-cols-[minmax(0,1fr)_96px_96px] items-center border-t border-border px-3 py-2 text-body text-foreground"
              >
                <span role="cell" className="min-w-0">
                  <OverwriteRoleName content={content} role={o.role} />
                </span>
                <span role="cell">
                  <OverwriteBadge value={o.view_channel} />
                </span>
                <span role="cell">
                  <OverwriteBadge value={o.send_messages} />
                </span>
              </div>
            ))}
          </div>
        )}
        <p className="text-caption text-muted-foreground">{OVERWRITE_HELP}</p>
      </PanelSection>
    </div>
  );
}

import { ChevronDown, ChevronRight, Folder, Hash, Volume2, type LucideIcon } from "lucide-react";
import { useState } from "react";

import { PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

import { DANGEROUS_PERMISSIONS, PERMISSION_GROUPS, PERMISSION_LABELS } from "../api";
import {
  isPrivate,
  type GuildTemplateContent,
  type TemplateCategory,
  type TemplateChannel,
  type TemplateOverwrite,
  type TemplateRole,
} from "../guild-templates";
import { OverwriteBadge, OverwriteRoleName, RoleDot, TemplateText } from "./guild-template-parts";

const ICONS: Record<"TEXT" | "VOICE" | "CATEGORY", LucideIcon> = { TEXT: Hash, VOICE: Volume2, CATEGORY: Folder };
const TYPE_LABELS = { TEXT: "텍스트 채널", VOICE: "음성 채널", CATEGORY: "카테고리" } as const;
const OVERWRITE_HELP = "상속은 카테고리·서버 기본 권한을 따라요. @everyone은 서버의 모든 멤버예요.";

function repeatLabel(content: GuildTemplateContent, key: string | null | undefined): string | null {
  if (!key) return null;
  return (content.repeat_sets ?? []).find((s) => s.key === key)?.label ?? key;
}

function RepeatBadge({ content, repeat }: { content: GuildTemplateContent; repeat: string | null | undefined }) {
  const label = repeatLabel(content, repeat);
  return label ? <Badge variant="info">{`반복 · ${label}`}</Badge> : null;
}

/** 역할 탭: 왼쪽 위치 높은 순 목록 + 오른쪽 고른 역할 (F131) */
export function TemplateRolesTab({ content }: { content: GuildTemplateContent }) {
  const roles = content.roles ?? [];
  const [selected, setSelected] = useState<string | undefined>(roles[0]?.key);
  const role = roles.find((r) => r.key === selected);
  if (roles.length === 0) {
    return <p className="p-6 text-body text-muted-foreground">템플릿에 역할이 없어요.</p>;
  }
  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex w-72 shrink-0 flex-col gap-2 overflow-y-auto border-r border-border p-4">
        <p className="px-2 text-caption text-muted-foreground">위에 있을수록 높은 역할이에요</p>
        <nav aria-label="역할 목록">
          <ul className="flex flex-col gap-0.5">
            {roles.map((r) => (
              <li key={r.key}>
                <button
                  type="button"
                  aria-current={r.key === selected ? "true" : undefined}
                  onClick={() => setSelected(r.key)}
                  className={cn(
                    "flex h-8 w-full min-w-0 items-center gap-2 rounded-md px-2 text-left text-body text-foreground outline-none transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring",
                    r.key === selected && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
                  )}
                >
                  <RoleDot color={r.color ?? null} />
                  <TemplateText text={r.name} className="min-w-0 flex-1 truncate" />
                  {r.repeat ? <Badge variant="info">반복</Badge> : null}
                </button>
              </li>
            ))}
          </ul>
        </nav>
      </div>
      <div className="min-w-0 flex-1 overflow-y-auto p-6">
        {role ? <RoleView content={content} role={role} /> : null}
      </div>
    </div>
  );
}

function RoleView({ content, role: r }: { content: GuildTemplateContent; role: TemplateRole }) {
  const granted = new Set(r.permissions ?? []);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex min-w-0 items-center gap-2">
        <RoleDot color={r.color ?? null} />
        <h3 className="truncate text-h3 text-foreground">
          <TemplateText text={r.name} />
        </h3>
        <RepeatBadge content={content} repeat={r.repeat} />
      </div>
      <PanelSection title="기본 정보">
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
        <PanelRow label="반복">{repeatLabel(content, r.repeat) ?? "한 번만 만들어요"}</PanelRow>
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

  return (
    <div className="flex min-h-0 flex-1">
      <div className="w-72 shrink-0 overflow-y-auto border-r border-border p-4">
        <nav aria-label="채널 목록">
          <ul className="flex flex-col gap-0.5">
            {loose.map((ch, i) => (
              <li key={pickId(null, i)}>
                <TreeItem
                  type={ch.type}
                  name={ch.name}
                  repeat={!!ch.repeat}
                  locked={isPrivate(ch.overwrites ?? [])}
                  active={selected === pickId(null, i)}
                  onSelect={() => setSelected(pickId(null, i))}
                />
              </li>
            ))}
            {categories.map((cat) => {
              const open = !closed.has(cat.key);
              return (
                <li key={cat.key} className="mt-2 first:mt-0">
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
                      repeat={!!cat.repeat}
                      locked={isPrivate(cat.overwrites ?? [])}
                      active={selected === pickId(cat.key)}
                      onSelect={() => setSelected(pickId(cat.key))}
                    />
                  </div>
                  {open ? (
                    <ul className="flex flex-col gap-0.5 pl-6">
                      {(cat.channels ?? []).map((ch, i) => (
                        <li key={pickId(cat.key, i)}>
                          <TreeItem
                            type={ch.type}
                            name={ch.name}
                            repeat={!!ch.repeat}
                            locked={isPrivate(ch.sync_permissions ? (cat.overwrites ?? []) : (ch.overwrites ?? []))}
                            active={selected === pickId(cat.key, i)}
                            onSelect={() => setSelected(pickId(cat.key, i))}
                          />
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </li>
              );
            })}
          </ul>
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
  repeat,
  locked,
  active,
  onSelect,
}: {
  type: "TEXT" | "VOICE" | "CATEGORY";
  name: string;
  repeat: boolean;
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
      {locked ? <Badge variant="secondary">비공개</Badge> : null}
      {repeat ? <Badge variant="info">반복</Badge> : null}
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
  // 카테고리가 반복되면 그 안 채널도 함께 반복된다
  const parentRepeat = !isCategory ? picked.category?.repeat : null;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex min-w-0 items-center gap-2">
        <Icon aria-hidden className="size-5 shrink-0 text-muted-foreground" />
        <h3 className="truncate text-h3 text-foreground">
          <TemplateText text={node.name} />
        </h3>
        {isPrivate(overwrites) ? <Badge variant="secondary">비공개</Badge> : null}
        <RepeatBadge content={content} repeat={node.repeat} />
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
        <PanelRow label="반복">
          {repeatLabel(content, node.repeat) ??
            (parentRepeat ? `카테고리와 함께 반복 · ${repeatLabel(content, parentRepeat)}` : "한 번만 만들어요")}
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

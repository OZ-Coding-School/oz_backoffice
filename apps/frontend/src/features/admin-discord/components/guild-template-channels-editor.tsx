import { ChevronDown, ChevronRight, Folder, GripVertical, Hash, Plus, Trash2, Volume2, X } from "lucide-react";
import { useId, useState, type DragEvent, type KeyboardEvent, type ReactNode } from "react";

import { PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { HelpTip } from "@/components/ui/help-tip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { move } from "@/features/admin-positions/order";
import { cn } from "@/lib/utils";

import { OVERWRITE_LABELS, OVERWRITE_ORDER, type OverwriteValue } from "../api";
import {
  MAX_CATEGORIES,
  MAX_CHANNELS,
  MAX_CHANNELS_PER_CATEGORY,
  MAX_OVERWRITES,
  newKey,
  overwriteRoleOptions,
  ownKeys,
  TOPIC_LIMIT,
} from "../guild-template-draft";
import {
  EVERYONE,
  isPrivate,
  overwriteRole,
  ownRoles,
  repeatLabel,
  type GuildTemplateContent,
  type ItemRepeats,
  type TemplateCategory,
  type TemplateChannel,
  type TemplateOverwrite,
  type TemplateOwnRole,
} from "../guild-templates";
import { followRepeats, setOwnRole, useTemplateEditing } from "../guild-template-wizard";
import { AddCard, ItemRepeatField, NameField } from "./guild-template-fields";
import { OverwriteRoleName, TemplateText } from "./guild-template-parts";
import { RoleLookRows, RolePermissions } from "./guild-template-roles-editor";

const OVERWRITE_OPTIONS = OVERWRITE_ORDER.map((v) => ({ value: v, label: OVERWRITE_LABELS[v] }));
const TYPE_OPTIONS = [
  { value: "TEXT", label: "텍스트" },
  { value: "VOICE", label: "음성" },
] as const;
const NONE = "__none";
const OVERWRITE_HELP = "상속은 카테고리·서버 기본 권한을 따라요. @everyone은 서버의 모든 멤버예요.";

/** 고른 항목: 카테고리(키) 또는 채널(카테고리 키 | 없음, 순번) */
type Sel = { kind: "category"; key: string } | { kind: "channel"; cat: string | null; index: number };
/** 끌고 있는 줄: 같은 목록(묶음) 안에서만 옮긴다 */
type Drag = { group: string; index: number };

const channelsOf = (c: GuildTemplateContent, cat: string | null): TemplateChannel[] =>
  cat === null ? (c.channels ?? []) : ((c.categories ?? []).find((k) => k.key === cat)?.channels ?? []);

function withChannels(c: GuildTemplateContent, cat: string | null, channels: TemplateChannel[]): GuildTemplateContent {
  if (cat === null) return { ...c, channels };
  return { ...c, categories: (c.categories ?? []).map((k) => (k.key === cat ? { ...k, channels } : k)) };
}

const totalChannels = (c: GuildTemplateContent) =>
  (c.channels ?? []).length + (c.categories ?? []).reduce((n, k) => n + (k.channels ?? []).length, 0);

function firstSel(c: GuildTemplateContent): Sel | null {
  if ((c.channels ?? []).length) return { kind: "channel", cat: null, index: 0 };
  const k = c.categories?.[0];
  return k ? { kind: "category", key: k.key } : null;
}

/**
 * 위저드 카테고리·채널 단계 (F134·F139): 왼쪽 트리 맨 위 점선 [카테고리 추가]·[채널 추가](고른 카테고리 끝),
 * 카테고리끼리·같은 목록 채널끼리 끌기·↑↓, 오른쪽은 고른 카테고리·채널을 바로 고친다.
 * 여러 개 만드는 카테고리·채널은 그 자리에서 전용 역할을 만든다.
 */
export function ChannelsEditor({ superAdmin }: { superAdmin: boolean }) {
  const { content, setContent } = useTemplateEditing();
  const loose = content.channels ?? [];
  const categories = content.categories ?? [];
  const [sel, setSel] = useState<Sel | null>(() => firstSel(content));
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [drag, setDrag] = useState<Drag | null>(null);
  const [removing, setRemoving] = useState<TemplateCategory | null>(null);

  const selCategory = sel?.kind === "category" ? categories.find((k) => k.key === sel.key) : undefined;
  const selChannel = sel?.kind === "channel" ? channelsOf(content, sel.cat)[sel.index] : undefined;
  // 고른 카테고리 (채널을 골랐으면 그 채널의 카테고리)
  const targetCat = sel?.kind === "category" ? sel.key : sel?.kind === "channel" ? sel.cat : null;
  const total = totalChannels(content);

  const addCategory = () => {
    const key = newKey(
      "cat",
      categories.map((k) => k.key),
    );
    setContent({
      ...content,
      categories: [
        ...categories,
        { key, name: "", overwrites: [], channels: [], range_repeat: null, list_repeat: null, own_role: null },
      ],
    });
    setSel({ kind: "category", key });
  };
  const addChannel = () => {
    const cat =
      targetCat !== null && channelsOf(content, targetCat).length < MAX_CHANNELS_PER_CATEGORY ? targetCat : null;
    const list = channelsOf(content, cat);
    const channel: TemplateChannel = {
      type: "TEXT",
      name: "",
      topic: null,
      sync_permissions: cat !== null,
      overwrites: [],
      range_repeat: null,
      list_repeat: null,
      own_role: null,
    };
    setContent(withChannels(content, cat, [...list, channel]));
    setSel({ kind: "channel", cat, index: list.length });
    if (cat) setClosed((old) => new Set([...old].filter((k) => k !== cat)));
  };
  const updateChannel = (cat: string | null, index: number, patch: Partial<TemplateChannel>) =>
    setContent(
      withChannels(
        content,
        cat,
        channelsOf(content, cat).map((ch, i) => (i === index ? { ...ch, ...patch } : ch)),
      ),
    );
  const moveChannel = (cat: string | null, index: number, to: string | null) => {
    const ch = channelsOf(content, cat)[index];
    if (!ch || cat === to) return;
    const removed = withChannels(
      content,
      cat,
      channelsOf(content, cat).filter((_, i) => i !== index),
    );
    // 카테고리 밖으로 옮기면 동기화를 끈다, 카테고리 안으로 옮기면 그대로 둔다
    const moved = { ...ch, sync_permissions: to !== null && ch.sync_permissions };
    const target = channelsOf(removed, to);
    setContent(withChannels(removed, to, [...target, moved]));
    setSel({ kind: "channel", cat: to, index: target.length });
  };
  const removeChannel = (cat: string | null, index: number) => {
    const list = channelsOf(content, cat).filter((_, i) => i !== index);
    const next = withChannels(content, cat, list);
    setContent(next);
    setSel(
      list.length
        ? { kind: "channel", cat, index: Math.min(index, list.length - 1) }
        : cat
          ? { kind: "category", key: cat }
          : firstSel(next),
    );
  };
  const removeCategory = (key: string) => {
    const next = { ...content, categories: categories.filter((k) => k.key !== key) };
    setContent(next);
    setSel(firstSel(next));
    setRemoving(null);
  };
  const updateCategory = (key: string, patch: Partial<TemplateCategory>) =>
    setContent({ ...content, categories: categories.map((k) => (k.key === key ? { ...k, ...patch } : k)) });

  // 순서 바꾸기: 카테고리 밖 채널 · 카테고리 · 같은 카테고리 채널 묶음마다
  const reorder = (group: string, from: number, to: number) => {
    if (group === "cats") {
      setContent({ ...content, categories: move(categories, from, to) });
      if (sel?.kind === "category") setSel(sel);
      return;
    }
    const cat = group === "loose" ? null : group.slice(4);
    setContent(withChannels(content, cat, move(channelsOf(content, cat), from, to)));
    // 고른 채널이 옮겨지면 따라간다
    if (sel?.kind === "channel" && sel.cat === cat) {
      const ids = move(
        channelsOf(content, cat).map((_, i) => i),
        from,
        to,
      );
      setSel({ kind: "channel", cat, index: ids.indexOf(sel.index) });
    }
  };
  const sortable = (group: string, index: number, count: number, label: string) => ({
    dragging: drag?.group === group && drag.index === index,
    onDragOver: (e: DragEvent) => {
      if (!drag || drag.group !== group) return;
      e.preventDefault();
      if (drag.index !== index) {
        reorder(group, drag.index, index);
        setDrag({ group, index });
      }
    },
    grip: (
      <button
        type="button"
        draggable
        data-grip={`${group}:${index}`}
        aria-label={`${label} 순서 옮기기 (위·아래 화살표)`}
        onDragStart={(e) => {
          e.dataTransfer.effectAllowed = "move";
          setDrag({ group, index });
        }}
        onDragEnd={() => setDrag(null)}
        onKeyDown={(e: KeyboardEvent) => {
          const to = e.key === "ArrowUp" ? index - 1 : e.key === "ArrowDown" ? index + 1 : null;
          if (to === null || to < 0 || to >= count) return;
          e.preventDefault();
          reorder(group, index, to);
          requestAnimationFrame(() =>
            document.querySelector<HTMLButtonElement>(`[data-grip="${group}:${to}"]`)?.focus(),
          );
        }}
        className="inline-flex size-6 shrink-0 cursor-grab items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring active:cursor-grabbing"
      >
        <GripVertical aria-hidden className="size-4" />
      </button>
    ),
  });

  const channelRow = (ch: TemplateChannel, cat: TemplateCategory | null, i: number, count: number) => {
    const s = sortable(cat ? `cat:${cat.key}` : "loose", i, count, ch.name || "이름 없는 채널");
    const active = sel?.kind === "channel" && sel.cat === (cat?.key ?? null) && sel.index === i;
    return (
      <li
        key={i}
        onDragOver={s.onDragOver}
        onDrop={(e) => e.preventDefault()}
        className={cn("flex items-center gap-1 rounded-md", s.dragging && "bg-card shadow-md ring-1 ring-primary")}
      >
        {s.grip}
        <TreeButton
          type={ch.type}
          name={ch.name}
          repeat={repeated(ch)}
          locked={isPrivate(cat && ch.sync_permissions ? (cat.overwrites ?? []) : (ch.overwrites ?? []))}
          active={active}
          onSelect={() => setSel({ kind: "channel", cat: cat?.key ?? null, index: i })}
        />
      </li>
    );
  };

  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex w-80 shrink-0 flex-col gap-3 overflow-y-auto border-r border-border p-4">
        <p className="px-2 text-caption text-muted-foreground">
          카테고리·채널을 만들고 앞 단계 역할로 볼 수 있는 사람을 정해요. 팀마다 만드는 카테고리·채널은 '여러 개
          만들기'를 켜고 전용 역할을 함께 만들어요.
        </p>
        <div className="grid grid-cols-2 gap-2">
          {categories.length < MAX_CATEGORIES ? <AddCard label="카테고리 추가" onClick={addCategory} /> : null}
          {total < MAX_CHANNELS ? <AddCard label="채널 추가" onClick={addChannel} /> : null}
        </div>
        <p className="px-2 text-caption text-muted-foreground">
          카테고리 {categories.length}/{MAX_CATEGORIES} · 채널 {total}/{MAX_CHANNELS} · 채널 추가는 고른 카테고리 끝에
        </p>
        <nav aria-label="채널 목록">
          {loose.length ? (
            <ul aria-label="카테고리 밖 채널" className="flex flex-col gap-0.5">
              {loose.map((ch, i) => channelRow(ch, null, i, loose.length))}
            </ul>
          ) : null}
          <ul aria-label="카테고리" className="mt-2 flex flex-col gap-2">
            {categories.map((cat, ci) => {
              const open = !closed.has(cat.key);
              const s = sortable("cats", ci, categories.length, cat.name || "이름 없는 카테고리");
              const channels = cat.channels ?? [];
              return (
                <li
                  key={cat.key}
                  onDragOver={s.onDragOver}
                  onDrop={(e) => e.preventDefault()}
                  className={cn("rounded-md", s.dragging && "bg-card shadow-md ring-1 ring-primary")}
                >
                  <div className="flex items-center gap-1">
                    {s.grip}
                    <button
                      type="button"
                      aria-expanded={open}
                      aria-label={`${cat.name || "이름 없는 카테고리"} ${open ? "접기" : "펼치기"}`}
                      onClick={() =>
                        setClosed((old) => {
                          const next = new Set(old);
                          if (next.has(cat.key)) next.delete(cat.key);
                          else next.add(cat.key);
                          return next;
                        })
                      }
                      className="inline-flex size-6 shrink-0 items-center justify-center rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                    </button>
                    <TreeButton
                      type="CATEGORY"
                      name={cat.name}
                      repeat={repeated(cat)}
                      locked={isPrivate(cat.overwrites ?? [])}
                      active={sel?.kind === "category" && sel.key === cat.key}
                      onSelect={() => setSel({ kind: "category", key: cat.key })}
                    />
                  </div>
                  {open && channels.length ? (
                    <ul aria-label={`${cat.name || "이름 없는 카테고리"} 채널`} className="flex flex-col gap-0.5 pl-7">
                      {channels.map((ch, i) => channelRow(ch, cat, i, channels.length))}
                    </ul>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </nav>
      </div>
      <div className="min-w-0 flex-1 overflow-y-auto p-6">
        {selCategory ? (
          <CategoryFields
            key={`cat:${selCategory.key}`}
            content={content}
            category={selCategory}
            superAdmin={superAdmin}
            onUpdate={(patch) => updateCategory(selCategory.key, patch)}
            onReplace={(next, base) =>
              setContent({
                ...base,
                categories: (base.categories ?? []).map((k) => (k.key === selCategory.key ? next : k)),
              })
            }
            onRemove={() =>
              (selCategory.channels ?? []).length ? setRemoving(selCategory) : removeCategory(selCategory.key)
            }
          />
        ) : selChannel && sel?.kind === "channel" ? (
          <ChannelFields
            key={`ch:${sel.cat ?? ""}:${sel.index}`}
            content={content}
            channel={selChannel}
            category={categories.find((k) => k.key === sel.cat) ?? null}
            superAdmin={superAdmin}
            onUpdate={(patch) => updateChannel(sel.cat, sel.index, patch)}
            onReplace={(next, base) =>
              setContent(
                withChannels(
                  base,
                  sel.cat,
                  channelsOf(base, sel.cat).map((ch, i) => (i === sel.index ? next : ch)),
                ),
              )
            }
            onMove={(to) => moveChannel(sel.cat, sel.index, to)}
            onRemove={() => removeChannel(sel.cat, sel.index)}
          />
        ) : (
          <p className="text-body text-muted-foreground">
            카테고리·채널이 없어요. 왼쪽 [카테고리 추가]·[채널 추가]로 만들어요.
          </p>
        )}
      </div>
      {removing ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setRemoving(null))}>
          <DialogContent className="flex max-w-110 flex-col gap-4 p-6">
            <DialogTitle className="text-h2 text-foreground">카테고리를 뺄까요?</DialogTitle>
            <DialogDescription className="text-body text-muted-foreground">
              {`${removing.name.trim() || "이름 없는 카테고리"} 안의 채널 ${(removing.channels ?? []).length}개도 함께 빠져요. [저장]하기 전에는 서버에 반영되지 않아요.`}
            </DialogDescription>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setRemoving(null)}>
                취소
              </Button>
              <Button type="button" variant="destructive" onClick={() => removeCategory(removing.key)}>
                빼기
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}

const ICONS = { TEXT: Hash, VOICE: Volume2, CATEGORY: Folder } as const;

function TreeButton({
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
        "flex h-8 min-w-0 flex-1 items-center gap-2 rounded-md px-2 text-left outline-none transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring",
        type === "CATEGORY" ? "text-body-strong text-muted-foreground" : "text-body text-foreground",
        active && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
      )}
    >
      <Icon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      {name.trim() ? (
        <TemplateText text={name} className="min-w-0 flex-1 truncate" />
      ) : (
        <span className="min-w-0 flex-1 truncate font-normal text-muted-foreground">이름 없음</span>
      )}
      {locked ? <Badge variant="secondary">비공개</Badge> : null}
      {repeat ? <Badge variant="info">여러 개</Badge> : null}
    </button>
  );
}

function FieldsHead({ icon, title, action }: { icon: ReactNode; title: ReactNode; action: ReactNode }) {
  return (
    <div className="flex min-w-0 items-center gap-2">
      {icon}
      <h3 className="min-w-0 flex-1 truncate text-h3 text-foreground">{title}</h3>
      {action}
    </div>
  );
}

function CategoryFields({
  content,
  category: k,
  superAdmin,
  onUpdate,
  onReplace,
  onRemove,
}: {
  content: GuildTemplateContent;
  category: TemplateCategory;
  superAdmin: boolean;
  onUpdate: (patch: Partial<TemplateCategory>) => void;
  /** 여러 개 만들기·전용 역할을 바꾸면 항목과 구성(새 여러 개 만들기)을 함께 바꾼다 */
  onReplace: (next: TemplateCategory, base: GuildTemplateContent) => void;
  onRemove: () => void;
}) {
  const id = useId();
  return (
    <section aria-label="카테고리 편집" className="flex flex-col gap-4">
      <FieldsHead
        icon={<Folder aria-hidden className="size-5 shrink-0 text-muted-foreground" />}
        title={k.name.trim() ? <TemplateText text={k.name} /> : "새 카테고리"}
        action={
          <Button type="button" variant="ghost" size="sm" onClick={onRemove}>
            <Trash2 />
            카테고리 빼기
          </Button>
        }
      />
      <RepeatSection
        label="카테고리"
        hint="팀·트랙마다 카테고리를 만들 때 여러 개를 골라요. 안쪽 채널도 카테고리를 따라 함께 만들어져요."
        item={k}
        superAdmin={superAdmin}
        onReplace={onReplace}
        basic={
          <PanelSection title="기본 정보">
            <PanelRow label="이름" htmlFor={`${id}-name`} top="text">
              <NameField
                id={`${id}-name`}
                label="카테고리 이름"
                value={k.name}
                onChange={(name) => onUpdate({ name })}
                repeats={k}
                placeholder="예: {기수} 공지"
              />
            </PanelRow>
            <PanelRow label="채널">{`${(k.channels ?? []).length}개`}</PanelRow>
          </PanelSection>
        }
      >
        <OverwritesField
          content={content}
          own={ownKeys(k)}
          overwrites={k.overwrites ?? []}
          onChange={(overwrites) => onUpdate({ overwrites })}
        />
      </RepeatSection>
    </section>
  );
}

function ChannelFields({
  content,
  channel: ch,
  category,
  superAdmin,
  onUpdate,
  onReplace,
  onMove,
  onRemove,
}: {
  content: GuildTemplateContent;
  channel: TemplateChannel;
  category: TemplateCategory | null;
  superAdmin: boolean;
  onUpdate: (patch: Partial<TemplateChannel>) => void;
  onReplace: (next: TemplateChannel, base: GuildTemplateContent) => void;
  onMove: (to: string | null) => void;
  onRemove: () => void;
}) {
  const id = useId();
  const Icon = ICONS[ch.type];
  // 여러 개 만드는 카테고리 안 채널은 카테고리를 따라 만들어진다
  const inherited = repeated(category) ? category : null;
  const context = inherited ?? ch;
  const synced = !!category && ch.sync_permissions;
  const basic = (
    <PanelSection title="기본 정보">
      <PanelRow label="종류">
        <Segmented
          label="채널 종류"
          value={ch.type}
          onChange={(type) => onUpdate({ type })}
          options={TYPE_OPTIONS}
          className="w-48"
        />
      </PanelRow>
      <PanelRow label="이름" htmlFor={`${id}-name`} top="text">
        <NameField
          id={`${id}-name`}
          label="채널 이름"
          value={ch.name}
          onChange={(name) => onUpdate({ name })}
          repeats={context}
          placeholder="예: 공지"
        />
      </PanelRow>
      <PanelRow label="카테고리" htmlFor={`${id}-cat`}>
        <Select value={category?.key ?? NONE} onValueChange={(v) => onMove(v === NONE ? null : v)}>
          <SelectTrigger id={`${id}-cat`} className="w-72 font-normal">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={NONE}>카테고리 없음</SelectItem>
            {(content.categories ?? []).map((k) => (
              <SelectItem
                key={k.key}
                value={k.key}
                disabled={k.key !== category?.key && (k.channels ?? []).length >= MAX_CHANNELS_PER_CATEGORY}
              >
                {k.name.trim() || "이름 없는 카테고리"}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </PanelRow>
      {ch.type === "TEXT" ? (
        <PanelRow label="주제" htmlFor={`${id}-topic`} top="text">
          <NameField
            id={`${id}-topic`}
            label="채널 주제"
            value={ch.topic ?? ""}
            onChange={(topic) => onUpdate({ topic: topic || null })}
            repeats={context}
            placeholder="채널 위에 보이는 설명 (선택)"
            multiline
            limit={TOPIC_LIMIT}
          />
        </PanelRow>
      ) : null}
      {inherited ? (
        <PanelRow label="만드는 개수">{`카테고리를 따라 여러 개 · ${repeatLabel(content, inherited)}`}</PanelRow>
      ) : null}
      {inherited?.own_role ? (
        <PanelRow label="전용 역할">
          <span className="flex flex-col gap-0.5">
            <TemplateText text={inherited.own_role.name} />
            <span className="text-caption font-normal text-muted-foreground">
              카테고리의 전용 역할이에요. 아래 권한에 고를 수 있어요.
            </span>
          </span>
        </PanelRow>
      ) : null}
    </PanelSection>
  );
  const rest = (
    <>
      {category ? (
        <PanelSection title="역할별 권한">
          <div className="flex items-center gap-2.5">
            <Switch
              id={`${id}-sync`}
              checked={synced}
              onCheckedChange={(sync_permissions) => onUpdate({ sync_permissions })}
            />
            <label htmlFor={`${id}-sync`} className="text-body text-foreground">
              카테고리 권한을 그대로 따르기
            </label>
          </div>
          {synced ? <p className="text-body text-muted-foreground">카테고리 권한을 그대로 따라요.</p> : null}
        </PanelSection>
      ) : null}
      {synced ? null : (
        <OverwritesField
          content={content}
          own={inherited ? ownKeys(inherited) : ownKeys(ch)}
          overwrites={ch.overwrites ?? []}
          onChange={(overwrites) => onUpdate({ overwrites })}
        />
      )}
    </>
  );
  return (
    <section aria-label="채널 편집" className="flex flex-col gap-4">
      <FieldsHead
        icon={<Icon aria-hidden className="size-5 shrink-0 text-muted-foreground" />}
        title={ch.name.trim() ? <TemplateText text={ch.name} /> : "새 채널"}
        action={
          <Button type="button" variant="ghost" size="sm" onClick={onRemove}>
            <Trash2 />
            채널 빼기
          </Button>
        }
      />
      {inherited ? (
        <>
          {basic}
          {rest}
        </>
      ) : (
        <RepeatSection
          label="채널"
          hint="팀·트랙마다 채널을 만들 때 여러 개를 골라요."
          item={ch}
          superAdmin={superAdmin}
          onReplace={onReplace}
          basic={basic}
        >
          {rest}
        </RepeatSection>
      )}
    </section>
  );
}

/**
 * 역할별 권한 (원본 규칙): 비공개 스위치(@everyone 보기 거부, 켜면 보기 상속 역할은 허용으로),
 * 역할마다 채널 보기 | 메시지 보내기, 템플릿 역할은 하나씩 만드는 역할 + 이 항목의 전용 역할만(G31),
 * 서버 역할은 이름 직접 입력(변수 금지).
 */
function OverwritesField({
  content,
  own,
  overwrites,
  onChange,
}: {
  content: GuildTemplateContent;
  /** 이 항목(또는 상위 카테고리)의 전용 역할 키 */
  own: string[];
  overwrites: TemplateOverwrite[];
  onChange: (next: TemplateOverwrite[]) => void;
}) {
  const id = useId();
  const [serverRole, setServerRole] = useState("");
  const present = new Set(overwrites.map((o) => o.role));
  const privateOn = isPrivate(overwrites);
  const full = overwrites.length >= MAX_OVERWRITES;
  const options = [
    ...(present.has(EVERYONE) ? [] : [{ value: EVERYONE, label: "@everyone" }]),
    ...ownRoles(content)
      .filter((r) => own.includes(r.key) && !present.has(r.key))
      .map((r) => ({ value: r.key, label: `${r.name || "이름 없는 역할"} (전용 역할)` })),
    ...overwriteRoleOptions(content)
      .filter((r) => !present.has(r.key))
      .map((r) => ({ value: r.key, label: r.name || "이름 없는 역할" })),
  ];
  const add = (role: string) =>
    onChange([
      ...overwrites,
      { role, view_channel: role !== EVERYONE && privateOn ? "allow" : "inherit", send_messages: "inherit" },
    ]);
  const set = (role: string, field: "view_channel" | "send_messages", value: OverwriteValue) =>
    onChange(overwrites.map((o) => (o.role === role ? { ...o, [field]: value } : o)));
  const setPrivate = (on: boolean) => {
    const others = overwrites
      .filter((o) => o.role !== EVERYONE)
      .map((o) => (on && o.view_channel === "inherit" ? { ...o, view_channel: "allow" as const } : o));
    const everyone = overwrites.find((o) => o.role === EVERYONE) ?? {
      role: EVERYONE,
      view_channel: "inherit" as const,
      send_messages: "inherit" as const,
    };
    onChange([{ ...everyone, view_channel: on ? "deny" : "inherit" }, ...others]);
  };
  const serverName = serverRole.trim();
  const serverHasVariable = /[{}]/.test(serverName);
  const hidden = privateOn
    ? overwrites
        .filter((o) => o.role !== EVERYONE && o.view_channel === "inherit")
        .map((o) => roleText(content, o.role))
    : [];

  return (
    <PanelSection title={`역할별 권한 ${overwrites.length}/${MAX_OVERWRITES}`}>
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-2.5">
          <Switch id={`${id}-private`} checked={privateOn} onCheckedChange={setPrivate} />
          <label htmlFor={`${id}-private`} className="text-body whitespace-nowrap text-foreground">
            비공개로 만들기
          </label>
        </div>
        <span className="text-caption text-muted-foreground">
          @everyone 보기 거부 — 볼 역할에 '허용'을 주세요. 봇 역할은 적용할 때 자동으로 허용돼요.
        </span>
      </div>
      <p className="text-caption text-muted-foreground">{OVERWRITE_HELP}</p>
      {overwrites.length ? (
        <ul aria-label="역할별 권한" className="flex flex-col gap-2">
          {overwrites.map((o) => {
            const label = roleText(content, o.role);
            return (
              <li
                key={o.role}
                aria-label={label}
                className="flex flex-col gap-3 rounded-lg border border-border bg-muted/40 p-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="min-w-0 text-body-strong text-foreground">
                    <OverwriteRoleName content={content} role={o.role} />
                  </span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    aria-label={`${label} 빼기`}
                    className="px-2"
                    onClick={() => onChange(overwrites.filter((x) => x.role !== o.role))}
                  >
                    <X />
                  </Button>
                </div>
                <div className="grid grid-cols-[minmax(0,1fr)_1px_minmax(0,1fr)] gap-4">
                  <div className="flex flex-col gap-1.5">
                    <span className="text-caption text-muted-foreground">채널 보기</span>
                    <Segmented<OverwriteValue>
                      label={`${label} 채널 보기`}
                      value={o.view_channel}
                      onChange={(v) => set(o.role, "view_channel", v)}
                      options={OVERWRITE_OPTIONS}
                    />
                  </div>
                  <span aria-hidden className="self-stretch bg-border" />
                  <div className="flex flex-col gap-1.5">
                    <span className="text-caption text-muted-foreground">메시지 보내기</span>
                    <Segmented<OverwriteValue>
                      label={`${label} 메시지 보내기`}
                      value={o.send_messages}
                      onChange={(v) => set(o.role, "send_messages", v)}
                      options={OVERWRITE_OPTIONS}
                    />
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-body text-muted-foreground">따로 정한 권한이 없어요. 서버 기본 권한을 따라요.</p>
      )}
      {full ? null : (
        <div className="flex flex-wrap items-center gap-2">
          <Select value="" onValueChange={add} disabled={options.length === 0}>
            <SelectTrigger aria-label="템플릿 역할 추가" className="w-60 font-normal">
              <SelectValue placeholder={options.length ? "+ 템플릿 역할 추가" : "더 고를 역할이 없어요"} />
            </SelectTrigger>
            <SelectContent>
              {options.map((o) => (
                <SelectItem key={o.value} value={o.value}>
                  {o.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Input
            aria-label="서버 역할 이름"
            value={serverRole}
            placeholder="서버에 있는 역할 이름 (예: 캠프원)"
            aria-invalid={serverHasVariable}
            onChange={(e) => setServerRole(e.target.value)}
            className="w-56"
          />
          <Button
            type="button"
            variant="outline"
            disabled={!serverName || present.has(serverName) || serverHasVariable}
            onClick={() => {
              add(serverName);
              setServerRole("");
            }}
          >
            <Plus />
            서버 역할
          </Button>
        </div>
      )}
      {hidden.length ? (
        <Alert
          variant="warning"
          title={`비공개라 채널 보기가 '상속'인 역할은 볼 수 없어요: ${hidden.join(", ")}. 볼 수 있게 하려면 '허용'으로 바꾸세요.`}
        />
      ) : null}
      {serverHasVariable ? (
        <Alert
          variant="error"
          title="서버 역할 이름에는 변수를 쓸 수 없어요. 변수가 들어간 역할은 역할 탭에서 만들고 템플릿 역할에서 고르세요."
        />
      ) : null}
      <p className="text-caption text-muted-foreground">
        서버 역할은 적용할 때 서버에서 같은 이름의 역할을 찾고, 없으면 그 권한만 건너뛰어요.
      </p>
    </PanelSection>
  );
}

const repeated = (x: ItemRepeats | null | undefined) => !!(x?.range_repeat || x?.list_repeat);

/**
 * 여러 개 만들기 + 항목마다 전용 역할 (F139): 스위치 + 숫자 범위·값 목록 두 줄,
 * 여러 개 만드는 항목이면 전용 역할 스위치(켜면 이름 미리 채움 + 비공개·허용 권한 자동).
 */
function RepeatSection<T extends TemplateCategory | TemplateChannel>({
  label,
  hint,
  item,
  superAdmin,
  onReplace,
  basic,
  children,
}: {
  label: "카테고리" | "채널";
  hint: string;
  item: T;
  superAdmin: boolean;
  onReplace: (next: T, base: GuildTemplateContent) => void;
  /** 개수를 정한 뒤 맨 먼저 나오는 기본 정보 */
  basic: ReactNode;
  /** 전용 역할 다음에 나오는 칸 (권한) */
  children: ReactNode;
}) {
  const id = useId();
  const { content } = useTemplateEditing();
  const own = item.own_role ?? null;
  const setOwn = (patch: Partial<TemplateOwnRole>) =>
    own ? onReplace({ ...item, own_role: { ...own, ...patch } }, content) : undefined;
  return (
    <>
      <ItemRepeatField
        label={`이 ${label}`}
        item={item}
        hint={hint}
        clearWarning={
          own
            ? `전용 역할 ${own.name.trim() || "이름 없는 역할"}과 그 권한도 함께 빠져요. 템플릿을 저장하기 전에는 반영되지 않아요.`
            : undefined
        }
        onChange={(next, base) => onReplace(followRepeats(base, item, next), base)}
      >
        {basic}
        {repeated(item) ? (
          <PanelSection title="전용 역할">
            <div className="flex items-center gap-2.5">
              <Switch
                id={`${id}-own`}
                checked={!!own}
                onCheckedChange={(on) => onReplace(setOwnRole(content, item, on), content)}
              />
              <label htmlFor={`${id}-own`} className="text-body text-foreground">
                {`${label}마다 전용 역할도 만들기`}
              </label>
              <HelpTip label="전용 역할">
                {`만든 ${label}마다 그 ${label}만 볼 수 있는 역할을 하나씩 만들어요. 켜면 비공개로 바꾸고 전용 역할에 채널 보기·메시지 보내기를 허용해요.`}
              </HelpTip>
            </div>
            {own ? (
              <>
                <PanelRow label="역할 이름" htmlFor={`${id}-own-name`} top="text">
                  <NameField
                    id={`${id}-own-name`}
                    label="전용 역할 이름"
                    value={own.name}
                    onChange={(name) => setOwn({ name })}
                    repeats={item}
                    placeholder="예: {팀 번호}팀"
                  />
                </PanelRow>
                <RoleLookRows role={own} onUpdate={setOwn} />
              </>
            ) : null}
          </PanelSection>
        ) : null}
        {own ? (
          <RolePermissions
            title="전용 역할 권한"
            permissions={own.permissions ?? []}
            superAdmin={superAdmin}
            onChange={(permissions) => setOwn({ permissions })}
          />
        ) : null}
        {children}
      </ItemRepeatField>
    </>
  );
}

function roleText(content: GuildTemplateContent, role: string): string {
  const r = overwriteRole(content, role);
  if (r.kind === "everyone") return "@everyone";
  if (r.kind === "template") return r.role.name || "이름 없는 역할";
  return r.name;
}

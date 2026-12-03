import { useQuery } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import {
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Folder,
  Hash,
  Megaphone,
  MessagesSquare,
  Plus,
  Radio,
  Volume2,
  X,
  type LucideIcon,
} from "lucide-react";
import { useId, useMemo, useState } from "react";
import { toast } from "sonner";

import { ErrorState } from "@/components/error-state";
import { PanelActions, PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { DiscardDialog } from "@/features/admin-org/components/shared";
import { errorText } from "@/features/admin-org/text";
import { cn } from "@/lib/utils";

import {
  CHANNEL_TYPE_LABELS,
  channelsQuery,
  OVERWRITE_LABELS,
  OVERWRITE_ORDER,
  rolesQuery,
  TOPIC_TYPES,
  useCreateChannel,
  useDeleteChannel,
  useUpdateChannel,
  type ChannelTree,
  type ChannelType,
  type DiscordCategory,
  type DiscordChannel,
  type DiscordRole,
  type OverwriteValue,
  type RoleOverwrite,
} from "../api";

const ICONS: Record<ChannelType, LucideIcon> = {
  TEXT: Hash,
  VOICE: Volume2,
  CATEGORY: Folder,
  ANNOUNCEMENT: Megaphone,
  STAGE: Radio,
  FORUM: MessagesSquare,
  OTHER: CircleHelp,
};
const NEW_TYPES = ["TEXT", "VOICE", "CATEGORY"] as const;
type NewType = (typeof NEW_TYPES)[number];
const NO_CATEGORY = "none";
const OTHER_OVERWRITES =
  "멤버별 설정이나 보기·보내기 외의 권한 설정도 있어요. 여기서는 역할별 보기·보내기만 바꾸고 나머지는 그대로 둬요.";
const OVERWRITE_HELP = "상속은 카테고리·서버 기본 권한을 따라요. @everyone은 서버의 모든 멤버예요.";

type Node = DiscordChannel | DiscordCategory;
const OVERWRITE_OPTIONS = OVERWRITE_ORDER.map((v) => ({ value: v, label: OVERWRITE_LABELS[v] }));

function findNode(tree: ChannelTree, id: string | undefined): Node | undefined {
  if (!id) return undefined;
  for (const c of tree.categories) {
    if (c.id === id) return c;
    const ch = c.channels.find((x) => x.id === id);
    if (ch) return ch;
  }
  return tree.uncategorized.find((x) => x.id === id);
}

/** 채널 탭 (F120): 왼쪽 트리 + 오른쪽 고른 채널의 조회·수정 칸. 추가도 오른쪽 칸에서 */
export function ChannelsTab({
  guildId,
  selected,
  canManage,
  onSelect,
}: {
  guildId: string;
  selected: string | undefined;
  canManage: boolean;
  onSelect: (id: string | undefined) => void;
}) {
  const tree = useQuery(channelsQuery(guildId));
  const roles = useQuery(rolesQuery(guildId));
  const [mode, setMode] = useState<"view" | "edit" | "create">("view");
  const [deleting, setDeleting] = useState(false);

  if (tree.isPending) {
    return (
      <div className="flex flex-1 justify-center py-10">
        <Spinner />
      </div>
    );
  }
  if (tree.isError) {
    return (
      <div className="p-6">
        <ErrorState description={errorText(tree.error)} onRetry={() => void tree.refetch()} />
      </div>
    );
  }
  const node = findNode(tree.data, selected);
  const roleList = roles.data ?? [];
  const select = (id: string | undefined) => {
    setMode("view");
    onSelect(id);
  };

  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex w-72 shrink-0 flex-col gap-3 overflow-y-auto border-r border-border p-4">
        {canManage ? (
          <button
            type="button"
            onClick={() => {
              onSelect(undefined);
              setMode("create");
            }}
            className={cn(
              "flex items-center justify-center gap-2 rounded-xl border border-dashed border-primary/40 bg-sidebar-accent/40 px-4 py-3 text-body-strong text-sidebar-accent-foreground outline-none transition-colors hover:border-primary/70 hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring",
              mode === "create" && "border-primary/70 bg-sidebar-accent",
            )}
          >
            <Plus aria-hidden className="size-4" />
            채널 추가
          </button>
        ) : null}
        <Tree tree={tree.data} selected={mode === "create" ? undefined : selected} onSelect={select} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col overflow-y-auto p-6">
        {mode === "create" ? (
          <ChannelForm
            key="create"
            guildId={guildId}
            tree={tree.data}
            roles={roleList}
            onDone={(id) => select(id)}
            onCancel={() => setMode("view")}
          />
        ) : node && mode === "edit" ? (
          <ChannelForm
            key={node.id}
            guildId={guildId}
            tree={tree.data}
            roles={roleList}
            node={node}
            onDone={() => setMode("view")}
            onCancel={() => setMode("view")}
          />
        ) : node ? (
          <ChannelView
            node={node}
            tree={tree.data}
            roles={roleList}
            canManage={canManage}
            onEdit={() => setMode("edit")}
            onDelete={() => setDeleting(true)}
          />
        ) : (
          <p className="py-16 text-center text-body text-muted-foreground">
            왼쪽에서 채널이나 카테고리를 고르면 설정을 볼 수 있어요.
          </p>
        )}
      </div>
      {deleting && node ? (
        <DeleteDialog
          guildId={guildId}
          node={node}
          onClose={() => setDeleting(false)}
          onDeleted={() => {
            setDeleting(false);
            select(undefined);
          }}
        />
      ) : null}
    </div>
  );
}

function Tree({
  tree,
  selected,
  onSelect,
}: {
  tree: ChannelTree;
  selected: string | undefined;
  onSelect: (id: string) => void;
}) {
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const toggle = (id: string) =>
    setClosed((old) => {
      const next = new Set(old);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  if (tree.categories.length === 0 && tree.uncategorized.length === 0) {
    return <p className="py-6 text-center text-caption text-muted-foreground">채널이 없어요.</p>;
  }
  return (
    <nav aria-label="채널 목록">
      <ul className="flex flex-col gap-0.5">
        {tree.uncategorized.map((c) => (
          <li key={c.id}>
            <TreeItem node={c} active={c.id === selected} onSelect={onSelect} />
          </li>
        ))}
        {tree.categories.map((cat) => {
          const open = !closed.has(cat.id);
          return (
            <li key={cat.id} className="mt-2 first:mt-0">
              <div className="flex items-center">
                <button
                  type="button"
                  aria-expanded={open}
                  aria-label={`${cat.name} ${open ? "접기" : "펼치기"}`}
                  onClick={() => toggle(cat.id)}
                  className="inline-flex size-6 shrink-0 items-center justify-center rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                </button>
                <TreeItem node={cat} active={cat.id === selected} onSelect={onSelect} category />
              </div>
              {open ? (
                <ul className="flex flex-col gap-0.5 pl-6">
                  {cat.channels.map((c) => (
                    <li key={c.id}>
                      <TreeItem node={c} active={c.id === selected} onSelect={onSelect} />
                    </li>
                  ))}
                </ul>
              ) : null}
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function TreeItem({
  node,
  active,
  onSelect,
  category = false,
}: {
  node: Node;
  active: boolean;
  onSelect: (id: string) => void;
  category?: boolean;
}) {
  const Icon = ICONS[node.type];
  return (
    <button
      type="button"
      aria-current={active ? "true" : undefined}
      onClick={() => onSelect(node.id)}
      className={cn(
        "flex h-8 w-full min-w-0 items-center gap-2 rounded-md px-2 text-left outline-none transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring",
        category ? "text-body-strong text-muted-foreground" : "text-body text-foreground",
        active && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
      )}
    >
      <Icon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      <span className="truncate">{node.name}</span>
    </button>
  );
}

function RoleName({ roleId, roles }: { roleId: string; roles: DiscordRole[] }) {
  const role = roles.find((r) => r.id === roleId);
  return (
    <span className="flex min-w-0 items-center gap-2">
      <span
        aria-hidden
        className="size-2.5 shrink-0 rounded-full bg-muted-foreground/50"
        // 역할 색은 Discord 값이라 토큰이 아니다
        style={role?.color ? { backgroundColor: role.color } : undefined}
      />
      <span className="truncate">{role ? role.name : `알 수 없는 역할 (${roleId})`}</span>
    </span>
  );
}

function ChannelView({
  node,
  tree,
  roles,
  canManage,
  onEdit,
  onDelete,
}: {
  node: Node;
  tree: ChannelTree;
  roles: DiscordRole[];
  canManage: boolean;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const Icon = ICONS[node.type];
  const isCategory = node.type === "CATEGORY";
  const parent = node.parent_id ? tree.categories.find((c) => c.id === node.parent_id) : undefined;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <Icon aria-hidden className="size-5 shrink-0 text-muted-foreground" />
          <h3 className="truncate text-h3 text-foreground">{node.name}</h3>
          <Badge variant="secondary">{CHANNEL_TYPE_LABELS[node.type]}</Badge>
        </div>
        {canManage ? <PanelActions onEdit={onEdit} onDelete={onDelete} /> : null}
      </div>
      <PanelSection title="기본 정보">
        <PanelRow label="ID">
          <span className="font-normal tabular-nums">{node.id}</span>
        </PanelRow>
        {isCategory ? (
          <PanelRow label="채널">{"channels" in node ? `${node.channels.length}개` : "—"}</PanelRow>
        ) : (
          <PanelRow label="카테고리">{parent ? parent.name : "없음"}</PanelRow>
        )}
        {TOPIC_TYPES.has(node.type) ? (
          <PanelRow label="토픽" top="text">
            <span className="font-normal whitespace-pre-wrap">{node.topic || "—"}</span>
          </PanelRow>
        ) : null}
      </PanelSection>
      <PanelSection title="역할별 권한">
        {node.role_overwrites.length === 0 ? (
          <p className="text-body text-muted-foreground">
            역할별 설정이 없어요. {isCategory ? "서버 기본 권한" : "카테고리·서버 기본 권한"}을 따라요.
          </p>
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
            {node.role_overwrites.map((o) => (
              <div
                key={o.role_id}
                role="row"
                className="grid grid-cols-[minmax(0,1fr)_96px_96px] items-center border-t border-border px-3 py-2 text-body text-foreground"
              >
                <span role="cell">
                  <RoleName roleId={o.role_id} roles={roles} />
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
        {node.has_other_overwrites ? <Alert variant="info" title={OTHER_OVERWRITES} /> : null}
      </PanelSection>
    </div>
  );
}

function OverwriteBadge({ value }: { value: OverwriteValue }) {
  const variant = value === "allow" ? "success" : value === "deny" ? "destructive" : "secondary";
  return <Badge variant={variant}>{OVERWRITE_LABELS[value]}</Badge>;
}

function sameOverwrites(a: RoleOverwrite[], b: RoleOverwrite[]): boolean {
  const key = (l: RoleOverwrite[]) =>
    JSON.stringify(
      l
        .map((o) => [o.role_id, o.view_channel, o.send_messages])
        .sort((x, y) => String(x[0]).localeCompare(String(y[0]))),
    );
  return key(a) === key(b);
}

/** 추가·수정 칸: 종류(추가만) · 이름 · 카테고리 · 토픽 · 역할별 보기/보내기 */
function ChannelForm({
  guildId,
  tree,
  roles,
  node,
  onDone,
  onCancel,
}: {
  guildId: string;
  tree: ChannelTree;
  roles: DiscordRole[];
  node?: Node;
  onDone: (createdId?: string) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const create = useCreateChannel(guildId);
  const update = useUpdateChannel(guildId, node?.id ?? "");
  const [type, setType] = useState<ChannelType>(node?.type ?? "TEXT");
  const [name, setName] = useState(node?.name ?? "");
  const [parentId, setParentId] = useState(node?.parent_id ?? NO_CATEGORY);
  const [topic, setTopic] = useState(node?.topic ?? "");
  const [overwrites, setOverwrites] = useState<RoleOverwrite[]>(node?.role_overwrites ?? []);
  const [error, setError] = useState<string | null>(null);
  const pending = create.isPending || update.isPending;
  const isCategory = type === "CATEGORY";
  const hasTopic = node ? TOPIC_TYPES.has(type) : type === "TEXT";

  const dirty = node
    ? name !== node.name ||
      topic !== (node.topic ?? "") ||
      parentId !== (node.parent_id ?? NO_CATEGORY) ||
      !sameOverwrites(overwrites, node.role_overwrites)
    : type !== "TEXT" || !!name || !!topic || parentId !== NO_CATEGORY || overwrites.length > 0;
  const blocker = useBlocker({
    shouldBlockFn: () => dirty && !pending,
    enableBeforeUnload: () => dirty,
    withResolver: true,
  });

  const unused = useMemo(() => roles.filter((r) => !overwrites.some((o) => o.role_id === r.id)), [roles, overwrites]);
  const setOverwrite = (roleId: string, field: "view_channel" | "send_messages", value: OverwriteValue) =>
    setOverwrites((old) => old.map((o) => (o.role_id === roleId ? { ...o, [field]: value } : o)));

  const onSubmit = async () => {
    setError(null);
    const trimmed = name.trim();
    if (!trimmed) {
      setError("이름을 입력해 주세요.");
      return;
    }
    const parent = isCategory || parentId === NO_CATEGORY ? null : parentId;
    const nextTopic = hasTopic && topic.trim() ? topic.trim() : null;
    try {
      if (node) {
        if (!dirty) return onDone();
        await update.mutateAsync({
          ...(trimmed !== node.name ? { name: trimmed } : {}),
          ...(hasTopic && nextTopic !== (node.topic || null) ? { topic: nextTopic } : {}),
          ...(!isCategory && parent !== node.parent_id ? { parent_id: parent } : {}),
          ...(!sameOverwrites(overwrites, node.role_overwrites) ? { role_overwrites: overwrites } : {}),
        });
        toast.success(`${trimmed} 설정을 저장했어요`);
        onDone();
      } else {
        const saved = await create.mutateAsync({
          type: type as NewType,
          name: trimmed,
          parent_id: parent,
          topic: nextTopic,
          role_overwrites: overwrites,
        });
        toast.success(`${trimmed} ${isCategory ? "카테고리를" : "채널을"} 만들었어요`);
        onDone(saved.id);
      }
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <form
      aria-label={node ? `${node.name} 수정` : "채널 추가"}
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit();
      }}
      className="flex flex-col gap-4"
    >
      <h3 className="text-h3 text-foreground">{node ? `${node.name} 수정` : "채널 추가"}</h3>
      <PanelSection title="기본 정보">
        {node ? null : (
          <PanelRow label="종류">
            <Segmented<NewType>
              label="종류"
              value={type as NewType}
              onChange={setType}
              options={NEW_TYPES.map((t) => ({ value: t, label: CHANNEL_TYPE_LABELS[t] }))}
            />
          </PanelRow>
        )}
        <PanelRow label="이름" htmlFor={`${id}-name`}>
          <Input
            id={`${id}-name`}
            value={name}
            maxLength={100}
            placeholder={isCategory ? "카테고리 이름" : "채널 이름"}
            onChange={(e) => setName(e.target.value)}
            className="font-normal"
          />
        </PanelRow>
        {isCategory ? null : (
          <PanelRow label="카테고리" htmlFor={`${id}-parent`}>
            <Select value={parentId} onValueChange={setParentId}>
              <SelectTrigger id={`${id}-parent`} className="font-normal">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NO_CATEGORY}>카테고리 없음</SelectItem>
                {tree.categories.map((c) => (
                  <SelectItem key={c.id} value={c.id}>
                    {c.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </PanelRow>
        )}
        {hasTopic ? (
          <PanelRow label="토픽" htmlFor={`${id}-topic`} top>
            <Textarea
              id={`${id}-topic`}
              value={topic}
              maxLength={1024}
              rows={3}
              placeholder="채널 위에 보이는 설명 (선택)"
              onChange={(e) => setTopic(e.target.value)}
              className="font-normal"
            />
          </PanelRow>
        ) : null}
      </PanelSection>
      <PanelSection title="역할별 권한">
        <p className="text-caption text-muted-foreground">{OVERWRITE_HELP}</p>
        {overwrites.length > 0 ? (
          <ul aria-label="역할별 권한" className="flex flex-col gap-2">
            {overwrites.map((o) => {
              const label = roles.find((r) => r.id === o.role_id)?.name ?? o.role_id;
              return (
                <li key={o.role_id} className="flex flex-col gap-3 rounded-lg border border-border bg-muted/40 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="min-w-0 text-body-strong text-foreground">
                      <RoleName roleId={o.role_id} roles={roles} />
                    </span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      aria-label={`${label} 빼기`}
                      className="px-2"
                      onClick={() => setOverwrites((old) => old.filter((x) => x.role_id !== o.role_id))}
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
                        onChange={(v) => setOverwrite(o.role_id, "view_channel", v)}
                        options={OVERWRITE_OPTIONS}
                      />
                    </div>
                    <span aria-hidden className="self-stretch bg-border" />
                    <div className="flex flex-col gap-1.5">
                      <span className="text-caption text-muted-foreground">메시지 보내기</span>
                      <Segmented<OverwriteValue>
                        label={`${label} 메시지 보내기`}
                        value={o.send_messages}
                        onChange={(v) => setOverwrite(o.role_id, "send_messages", v)}
                        options={OVERWRITE_OPTIONS}
                      />
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-body text-muted-foreground">역할별 설정이 없어요. 아래에서 역할을 추가하세요.</p>
        )}
        <Select
          value=""
          onValueChange={(roleId) =>
            setOverwrites((old) => [...old, { role_id: roleId, view_channel: "inherit", send_messages: "inherit" }])
          }
          disabled={unused.length === 0}
        >
          <SelectTrigger aria-label="역할 추가" className="w-60 font-normal">
            <SelectValue placeholder={unused.length === 0 ? "더 고를 역할이 없어요" : "역할 추가"} />
          </SelectTrigger>
          <SelectContent>
            {unused.map((r) => (
              <SelectItem key={r.id} value={r.id}>
                {r.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {node?.has_other_overwrites ? <Alert variant="info" title={OTHER_OVERWRITES} /> : null}
      </PanelSection>
      {error ? <Alert variant="error" title={error} /> : null}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onCancel}>
          취소
        </Button>
        <Button type="submit" disabled={pending || (!!node && !dirty)}>
          {node ? "저장" : "만들기"}
        </Button>
      </div>
      <DiscardDialog blocker={blocker} />
    </form>
  );
}

/** 삭제: 이름을 똑같이 입력해야 지운다 */
function DeleteDialog({
  guildId,
  node,
  onClose,
  onDeleted,
}: {
  guildId: string;
  node: Node;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const id = useId();
  const remove = useDeleteChannel(guildId, node.id);
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const isCategory = node.type === "CATEGORY";
  const onConfirm = async () => {
    setError(null);
    try {
      await remove.mutateAsync(confirm);
      toast.success(`${node.name}을(를) 삭제했어요`);
      onDeleted();
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">
          {isCategory ? "카테고리를" : "채널을"} 삭제할까요?
        </DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {isCategory
            ? "디스코드에서 카테고리가 지워져요. 안에 있던 채널은 지워지지 않고 카테고리 밖으로 나와요."
            : "디스코드에서 채널과 그 안의 메시지가 모두 지워지고 되돌릴 수 없어요."}
        </DialogDescription>
        <div className="flex flex-col gap-2">
          <label htmlFor={`${id}-confirm`} className="text-body text-foreground">
            확인을 위해 <span className="text-body-strong">{node.name}</span>을(를) 입력하세요
          </label>
          <Input id={`${id}-confirm`} value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
        </div>
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button
            variant="destructive"
            disabled={confirm !== node.name || remove.isPending}
            onClick={() => void onConfirm()}
          >
            삭제
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

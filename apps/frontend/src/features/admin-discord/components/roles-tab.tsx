import { useQuery } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import { ChevronDown, ChevronRight, GripVertical, Lock, Plus } from "lucide-react";
import { useId, useMemo, useState, type DragEvent, type KeyboardEvent } from "react";
import { toast } from "sonner";

import { ErrorState } from "@/components/error-state";
import { PanelActions, PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { HelpTip } from "@/components/ui/help-tip";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { DiscardDialog } from "@/features/admin-org/components/shared";
import { errorText } from "@/features/admin-org/text";
import { move } from "@/features/admin-positions/order";
import { staffAccessQuery } from "@/features/staff/api";
import { cn } from "@/lib/utils";

import {
  DANGEROUS_PERMISSIONS,
  PERMISSION_GROUPS,
  PERMISSION_LABELS,
  rolesQuery,
  useCreateRole,
  useDeleteRole,
  useReorderRoles,
  useUpdateRole,
  type DiscordPermission,
  type DiscordRole,
} from "../api";
import { NameConfirmDialog } from "./parts";

const DANGER_HELP = "서버 전체에 영향을 주는 권한이에요. 최고 관리자만 붙이거나 뗄 수 있어요.";
const DEFAULT_COLOR = "#99aab5";

/** 봇이 고칠 수 없는 역할의 이유 */
function lockReason(r: DiscordRole): string | null {
  if (r.is_everyone) return "@everyone은 모든 멤버의 기본 역할이라 여기서 바꾸지 않아요";
  if (r.managed) return "봇·연동이 관리하는 역할이에요";
  if (!r.manageable) return "봇 역할보다 위에 있어 봇이 바꿀 수 없어요";
  return null;
}

/** 역할 탭 (F121): 왼쪽 위치 높은 순 목록(순서 바꾸기) + 오른쪽 고른 역할의 조회·수정 칸 */
export function RolesTab({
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
  const roles = useQuery(rolesQuery(guildId));
  const [mode, setMode] = useState<"view" | "edit" | "create">("view");
  const [deleting, setDeleting] = useState(false);

  if (roles.isPending) {
    return (
      <div className="flex flex-1 justify-center py-10">
        <Spinner />
      </div>
    );
  }
  if (roles.isError) {
    return (
      <div className="p-6">
        <ErrorState description={errorText(roles.error)} onRetry={() => void roles.refetch()} />
      </div>
    );
  }
  const role = roles.data.find((r) => r.id === selected);
  const select = (id: string | undefined) => {
    setMode("view");
    onSelect(id);
  };

  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex w-72 shrink-0 flex-col border-r border-border">
        <RoleList
          // 서버 목록이 바뀌면(저장·새로고침) 고치던 순서를 버리고 새로 시작한다
          key={roles.data.map((r) => `${r.id}:${r.position}`).join(",")}
          guildId={guildId}
          roles={roles.data}
          selected={mode === "create" ? undefined : selected}
          canManage={canManage}
          creating={mode === "create"}
          onSelect={select}
          onAdd={() => {
            onSelect(undefined);
            setMode("create");
          }}
        />
      </div>
      <div className="flex min-w-0 flex-1 flex-col overflow-y-auto p-6">
        {mode === "create" ? (
          <RoleForm key="create" guildId={guildId} onDone={(id) => select(id)} onCancel={() => setMode("view")} />
        ) : role && mode === "edit" ? (
          <RoleForm
            key={role.id}
            guildId={guildId}
            role={role}
            onDone={() => setMode("view")}
            onCancel={() => setMode("view")}
          />
        ) : role ? (
          <RoleView
            role={role}
            canManage={canManage}
            onEdit={() => setMode("edit")}
            onDelete={() => setDeleting(true)}
          />
        ) : (
          <p className="py-16 text-center text-body text-muted-foreground">
            왼쪽에서 역할을 고르면 설정을 볼 수 있어요.
          </p>
        )}
      </div>
      {deleting && role ? (
        <DeleteRole
          guildId={guildId}
          role={role}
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

/**
 * 역할 목록. 봇이 다룰 수 있는 역할끼리만 순서를 바꾼다: 그 역할들이 차지한 자리에 새 순서대로 넣고,
 * 잠긴 역할(연동·@everyone·봇보다 위)은 제자리에 둔다.
 */
function RoleList({
  guildId,
  roles,
  selected,
  canManage,
  creating,
  onSelect,
  onAdd,
}: {
  guildId: string;
  roles: DiscordRole[];
  selected: string | undefined;
  canManage: boolean;
  creating: boolean;
  onSelect: (id: string) => void;
  onAdd: () => void;
}) {
  const movable = useMemo(() => roles.filter((r) => lockReason(r) === null), [roles]);
  const [order, setOrder] = useState(movable);
  const [dragging, setDragging] = useState<number | null>(null);
  const reorder = useReorderRoles(guildId);
  const changed = order.some((r, i) => movable[i]?.id !== r.id);
  const moved = new Set(order.filter((r, i) => movable[i]?.id !== r.id).map((r) => r.id));
  const blocker = useBlocker({
    shouldBlockFn: () => changed && !reorder.isPending,
    enableBeforeUnload: () => changed,
    withResolver: true,
  });

  // 화면에 보일 순서: 움직일 수 있는 역할 자리에 새 순서를 차례로 넣는다
  const shown = useMemo(() => {
    const queue = [...order];
    return roles.map((r) => (lockReason(r) === null ? (queue.shift() ?? r) : r));
  }, [roles, order]);

  const onDragOver = (e: DragEvent, index: number) => {
    if (dragging === null) return;
    e.preventDefault();
    if (index !== dragging) {
      setOrder((o) => move(o, dragging, index));
      setDragging(index);
    }
  };
  const onKey = (e: KeyboardEvent, index: number) => {
    const to = e.key === "ArrowUp" ? index - 1 : e.key === "ArrowDown" ? index + 1 : null;
    if (to === null || to < 0 || to >= order.length) return;
    e.preventDefault();
    const id = order[index]?.id;
    setOrder((o) => move(o, index, to));
    requestAnimationFrame(() => document.querySelector<HTMLButtonElement>(`[data-grip="${id}"]`)?.focus());
  };
  const onSave = async () => {
    // 움직일 수 있는 역할이 차지하던 위치(높은 순)를 새 순서대로 다시 나눠 준다
    const slots = movable.map((r) => r.position);
    const positions = order
      .map((r, i) => ({ role_id: r.id, position: slots[i] ?? r.position, before: r.position }))
      .filter((p) => p.position !== p.before)
      .map(({ role_id, position }) => ({ role_id, position }));
    try {
      await reorder.mutateAsync(positions);
      toast.success("역할 순서를 저장했어요");
    } catch (e) {
      toast.error(errorText(e));
    }
  };

  return (
    <>
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-4">
        {canManage ? (
          <button
            type="button"
            onClick={onAdd}
            className={cn(
              "flex items-center justify-center gap-2 rounded-xl border border-dashed border-primary/40 bg-sidebar-accent/40 px-4 py-3 text-body-strong text-sidebar-accent-foreground outline-none transition-colors hover:border-primary/70 hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring",
              creating && "border-primary/70 bg-sidebar-accent",
            )}
          >
            <Plus aria-hidden className="size-4" />
            역할 추가
          </button>
        ) : null}
        <ul aria-label="역할 목록" className="flex flex-col gap-0.5">
          {shown.map((r) => {
            const locked = lockReason(r);
            const i = order.findIndex((x) => x.id === r.id);
            return (
              <li
                key={r.id}
                onDragOver={locked ? undefined : (e) => onDragOver(e, i)}
                onDrop={(e) => e.preventDefault()}
                className={cn(
                  "flex items-center gap-1 rounded-md",
                  dragging !== null && dragging === i && "bg-card shadow-md ring-1 ring-primary",
                )}
              >
                {canManage && !locked ? (
                  <button
                    type="button"
                    draggable
                    data-grip={r.id}
                    aria-label={`${r.name} 순서 옮기기 (위·아래 화살표)`}
                    onDragStart={(e) => {
                      e.dataTransfer.effectAllowed = "move";
                      setDragging(i);
                    }}
                    onDragEnd={() => setDragging(null)}
                    onKeyDown={(e) => onKey(e, i)}
                    className="inline-flex size-6 shrink-0 cursor-grab items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring active:cursor-grabbing"
                  >
                    <GripVertical aria-hidden className="size-4" />
                  </button>
                ) : canManage ? (
                  <span
                    role="img"
                    aria-label="순서 고정"
                    className="inline-flex size-6 shrink-0 items-center justify-center text-muted-foreground/70"
                  >
                    <Lock aria-hidden className="size-3.5" />
                  </span>
                ) : null}
                <button
                  type="button"
                  aria-current={r.id === selected ? "true" : undefined}
                  onClick={() => onSelect(r.id)}
                  className={cn(
                    "flex h-8 min-w-0 flex-1 items-center gap-2 rounded-md px-2 text-left text-body text-foreground outline-none transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring",
                    r.id === selected && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
                  )}
                >
                  <RoleDot color={r.color} />
                  <span className={cn("truncate", locked && "text-muted-foreground")}>{r.name}</span>
                  {moved.has(r.id) ? (
                    <Badge variant="info" className="ml-auto shrink-0">
                      바뀜
                    </Badge>
                  ) : null}
                </button>
              </li>
            );
          })}
        </ul>
      </div>
      {changed ? (
        <div className="flex flex-col gap-2 border-t border-border bg-card px-4 py-3">
          <span className="flex items-center gap-2 text-body-strong text-foreground">
            <span aria-hidden className="size-2 rounded-full bg-warning" />
            순서가 바뀌었어요
          </span>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" className="flex-1" onClick={() => setOrder(movable)}>
              되돌리기
            </Button>
            <Button size="sm" className="flex-1" disabled={reorder.isPending} onClick={() => void onSave()}>
              순서 저장
            </Button>
          </div>
        </div>
      ) : null}
      <DiscardDialog blocker={blocker} />
    </>
  );
}

function RoleDot({ color }: { color: string | null }) {
  return (
    <span
      aria-hidden
      className="size-3 shrink-0 rounded-full bg-muted-foreground/50"
      // 역할 색은 Discord 값이라 토큰이 아니다
      style={color ? { backgroundColor: color } : undefined}
    />
  );
}

function RoleView({
  role: r,
  canManage,
  onEdit,
  onDelete,
}: {
  role: DiscordRole;
  canManage: boolean;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const locked = lockReason(r);
  const granted = new Set(r.permissions);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <RoleDot color={r.color} />
          <h3 className="truncate text-h3 text-foreground">{r.name}</h3>
          {r.managed ? <Badge variant="secondary">연동</Badge> : null}
        </div>
        {canManage && !locked ? <PanelActions onEdit={onEdit} onDelete={onDelete} /> : null}
      </div>
      {locked ? <Alert variant="info" title={`${locked}. 수정·삭제는 디스코드에서 해 주세요.`} /> : null}
      <PanelSection title="기본 정보">
        <PanelRow label="ID">
          <span className="font-normal tabular-nums">{r.id}</span>
        </PanelRow>
        <PanelRow label="색">
          {r.color ? (
            <span className="flex items-center gap-2 font-normal">
              <RoleDot color={r.color} />
              {r.color}
            </span>
          ) : (
            "색 없음"
          )}
        </PanelRow>
        <PanelRow label="따로 표시" help="멤버 목록에서 이 역할의 멤버를 따로 묶어 보여 줘요.">
          {r.hoist ? "예" : "아니요"}
        </PanelRow>
        <PanelRow label="멘션 허용" help="누구나 @역할 이름으로 이 역할을 멘션할 수 있어요.">
          {r.mentionable ? "예" : "아니요"}
        </PanelRow>
      </PanelSection>
      <PanelSection title={`권한 ${granted.size}개`}>
        {granted.has("ADMINISTRATOR") ? (
          <Alert variant="warning" title="관리자 권한이 있어 모든 권한을 가진 것과 같아요." />
        ) : null}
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

/** 추가·수정 칸: 이름 · 색 · 따로 표시 · 멘션 · 권한 묶음 (위험 권한은 최고 관리자만) */
function RoleForm({
  guildId,
  role,
  onDone,
  onCancel,
}: {
  guildId: string;
  role?: DiscordRole;
  onDone: (createdId?: string) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const access = useQuery(staffAccessQuery);
  const superAdmin = !!access.data?.is_super_admin;
  const create = useCreateRole(guildId);
  const update = useUpdateRole(guildId, role?.id ?? "");
  const [name, setName] = useState(role?.name ?? "");
  const [color, setColor] = useState<string | null>(role?.color ?? null);
  const [hoist, setHoist] = useState(role?.hoist ?? false);
  const [mentionable, setMentionable] = useState(role?.mentionable ?? false);
  const [perms, setPerms] = useState<Set<DiscordPermission>>(new Set(role?.permissions ?? []));
  const [error, setError] = useState<string | null>(null);
  const pending = create.isPending || update.isPending;

  const before = new Set(role?.permissions ?? []);
  const permsChanged = perms.size !== before.size || [...perms].some((p) => !before.has(p));
  const dirty = role
    ? name !== role.name ||
      color !== role.color ||
      hoist !== role.hoist ||
      mentionable !== role.mentionable ||
      permsChanged
    : !!name || color !== null || hoist || mentionable || perms.size > 0;
  const blocker = useBlocker({
    shouldBlockFn: () => dirty && !pending,
    enableBeforeUnload: () => dirty,
    withResolver: true,
  });

  const toggle = (p: DiscordPermission, on: boolean) =>
    setPerms((old) => {
      const next = new Set(old);
      if (on) next.add(p);
      else next.delete(p);
      return next;
    });

  const onSubmit = async () => {
    setError(null);
    const trimmed = name.trim();
    if (!trimmed) {
      setError("이름을 입력해 주세요.");
      return;
    }
    // 목록 순서를 지켜 보낸다
    const list = PERMISSION_GROUPS.flatMap((g) => g.items).filter((p) => perms.has(p));
    try {
      if (role) {
        if (!dirty) return onDone();
        await update.mutateAsync({
          ...(trimmed !== role.name ? { name: trimmed } : {}),
          ...(color !== role.color ? { color } : {}),
          ...(hoist !== role.hoist ? { hoist } : {}),
          ...(mentionable !== role.mentionable ? { mentionable } : {}),
          ...(permsChanged ? { permissions: list } : {}),
        });
        toast.success(`${trimmed} 역할을 저장했어요`);
        onDone();
      } else {
        const saved = await create.mutateAsync({ name: trimmed, color, hoist, mentionable, permissions: list });
        toast.success(`${trimmed} 역할을 만들었어요`);
        onDone(saved.id);
      }
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <form
      aria-label={role ? `${role.name} 수정` : "역할 추가"}
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit();
      }}
      className="flex flex-col gap-4"
    >
      <h3 className="text-h3 text-foreground">{role ? `${role.name} 수정` : "역할 추가"}</h3>
      <PanelSection title="기본 정보">
        <PanelRow label="이름" htmlFor={`${id}-name`}>
          <Input
            id={`${id}-name`}
            value={name}
            maxLength={100}
            placeholder="역할 이름"
            onChange={(e) => setName(e.target.value)}
            className="font-normal"
          />
        </PanelRow>
        <PanelRow label="색" htmlFor={`${id}-color`}>
          <span className="flex items-center gap-3 font-normal">
            <input
              id={`${id}-color`}
              type="color"
              value={color ?? DEFAULT_COLOR}
              onChange={(e) => setColor(e.target.value)}
              className="h-9 w-12 cursor-pointer rounded-md border border-border bg-background p-1"
            />
            <span className="text-body text-foreground tabular-nums">{color ?? "색 없음"}</span>
            {color ? (
              <Button type="button" variant="ghost" size="sm" onClick={() => setColor(null)}>
                색 없애기
              </Button>
            ) : null}
          </span>
        </PanelRow>
        <PanelRow label="따로 표시" htmlFor={`${id}-hoist`} help="멤버 목록에서 이 역할의 멤버를 따로 묶어 보여 줘요.">
          <Switch id={`${id}-hoist`} checked={hoist} onCheckedChange={setHoist} />
        </PanelRow>
        <PanelRow label="멘션 허용" htmlFor={`${id}-mention`} help="누구나 @역할 이름으로 이 역할을 멘션할 수 있어요.">
          <Switch id={`${id}-mention`} checked={mentionable} onCheckedChange={setMentionable} />
        </PanelRow>
      </PanelSection>
      <PanelSection title={`권한 ${perms.size}개`}>
        {superAdmin ? null : (
          <p className="text-caption text-muted-foreground">'위험' 표시가 붙은 권한은 최고 관리자만 바꿀 수 있어요.</p>
        )}
        {PERMISSION_GROUPS.map((g) => (
          <PermissionGroup
            key={g.title}
            title={g.title}
            items={g.items}
            perms={perms}
            superAdmin={superAdmin}
            onToggle={toggle}
          />
        ))}
      </PanelSection>
      {error ? <Alert variant="error" title={error} /> : null}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onCancel}>
          취소
        </Button>
        <Button type="submit" disabled={pending || (!!role && !dirty)}>
          {role ? "저장" : "만들기"}
        </Button>
      </div>
      <DiscardDialog blocker={blocker} />
    </form>
  );
}

export function PermissionGroup({
  title,
  items,
  perms,
  superAdmin,
  onToggle,
}: {
  title: string;
  items: DiscordPermission[];
  perms: Set<DiscordPermission>;
  superAdmin: boolean;
  onToggle: (p: DiscordPermission, on: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const listId = useId();
  const on = items.filter((p) => perms.has(p)).length;
  return (
    <section className="overflow-hidden rounded-lg border border-border">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-2 bg-muted px-3 py-2.5 text-left outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring"
      >
        {open ? (
          <ChevronDown aria-hidden className="size-4 shrink-0" />
        ) : (
          <ChevronRight aria-hidden className="size-4 shrink-0" />
        )}
        <span className="flex-1 text-body-strong text-foreground">{title}</span>
        <span className="text-caption-strong text-muted-foreground">
          {on}/{items.length}
        </span>
      </button>
      {open ? (
        <ul id={listId} aria-label={`${title} 권한`} className="divide-y divide-border border-t border-border">
          {items.map((p) => {
            const danger = DANGEROUS_PERMISSIONS.has(p);
            const disabled = danger && !superAdmin;
            const cid = `${listId}-${p}`;
            return (
              <li key={p} className="flex min-h-10 items-center gap-3 px-3 py-2">
                <Checkbox
                  id={cid}
                  checked={perms.has(p)}
                  disabled={disabled}
                  onCheckedChange={(v) => onToggle(p, v === true)}
                />
                <label
                  htmlFor={cid}
                  className={cn("flex-1 text-body text-foreground", disabled && "text-muted-foreground")}
                >
                  {PERMISSION_LABELS[p]}
                </label>
                {danger ? (
                  <span className="flex items-center gap-1">
                    <Badge variant="warning">위험</Badge>
                    <HelpTip label={PERMISSION_LABELS[p]}>{DANGER_HELP}</HelpTip>
                  </span>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}

function DeleteRole({
  guildId,
  role,
  onClose,
  onDeleted,
}: {
  guildId: string;
  role: DiscordRole;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const remove = useDeleteRole(guildId, role.id);
  return (
    <NameConfirmDialog
      title="역할을 삭제할까요?"
      description="디스코드에서 역할이 지워지고, 이 역할을 가진 멤버에게서도 빠져요. 이 역할을 쓰는 봇 작업이 있으면 다음 실행 때 다시 만들어질 수 있어요."
      name={role.name}
      onConfirm={(confirm) => remove.mutateAsync(confirm)}
      onClose={onClose}
      onDeleted={onDeleted}
    />
  );
}

import { GripVertical, Trash2, Users } from "lucide-react";
import { useId, useState, type DragEvent, type KeyboardEvent } from "react";

import { PanelRow, PanelSection } from "@/components/panel";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Segmented } from "@/components/ui/segmented";
import { Switch } from "@/components/ui/switch";
import { move } from "@/features/admin-positions/order";
import { cn } from "@/lib/utils";

import { PERMISSION_GROUPS, type DiscordPermission } from "../api";
import {
  groupOverrideStyle,
  MAX_ROLES,
  NEW_ROLE_PERMISSIONS,
  newKey,
  removeRole,
  roleUsage,
  withGroupOverride,
} from "../guild-template-draft";
import {
  EVERYONE,
  fillGroupValue,
  GROUP_KIND_PREFIX,
  GROUP_ROLE,
  groupRoleEntries,
  groupVariable,
  type GroupRoleEntry,
  type TemplateRole,
  type TemplateRoleStyle,
} from "../guild-templates";
import { useTemplateEditing } from "../guild-template-wizard";
import { AddCard, NameField } from "./guild-template-fields";
import { RoleDot, TemplateText } from "./guild-template-parts";
import { PermissionGroup } from "./roles-tab";

const DEFAULT_COLOR = "#99aab5";

const style = (s: TemplateRoleStyle | null | undefined): TemplateRoleStyle => ({
  color: s?.color ?? null,
  hoist: s?.hoist ?? false,
  mentionable: s?.mentionable ?? false,
  permissions: [...(s?.permissions ?? [])],
});

/** 만들어질 그룹 역할 하나 (G38·F151): 예시 그룹 × 그룹 역할·역할 구분 */
interface ExpandedRole {
  id: string;
  value: string;
  entry: GroupRoleEntry;
  /** 따로 둔 설정 (없으면 새 그룹 기본값) */
  own: TemplateRoleStyle | null;
}

const expandedId = (value: string, ref: string) => `x:${value}\n${ref}`;

const EVERYONE_OPTIONS = [
  { value: "keep", label: "그대로 두기" },
  { value: "set", label: "템플릿대로 맞추기" },
] as const;

/**
 * 위저드 역할 단계 (F137·F138·F145): 왼쪽 맨 위 점선 [역할 추가] + 끌기·↑↓로 순서(위가 높은 역할),
 * 맨 아래 고정 줄 @everyone. 그룹형은 공통 역할·@everyone 없이 새 그룹 기본값 · 만들어질 그룹 역할만 (G39·F151).
 * 오른쪽은 고른 역할을 바로 고친다. 쓰는 곳이 있는 역할을 지우면 권한 줄도 함께 지운다는 확인(F133).
 */
export function RolesEditor({ superAdmin }: { superAdmin: boolean }) {
  const { content, setContent } = useTemplateEditing();
  const roles = content.roles ?? [];
  const group = content.group ?? null;
  const groupRoles = groupRoleEntries(content);
  const variable = groupVariable(content);
  // 만들어질 그룹 역할: 예시 그룹마다 그룹 역할 → 역할 구분 (서버가 만드는 순서)
  const expanded: ExpandedRole[] = (group?.example_values ?? [])
    .map((v) => v.trim())
    .filter(Boolean)
    .flatMap((value) =>
      groupRoles.map((entry) => ({
        id: expandedId(value, entry.ref),
        value,
        entry,
        own: groupOverrideStyle(content, value, entry.roleKind),
      })),
    );
  // 그룹형은 공통 역할·@everyone이 없다 (G39)
  const [selected, setSelected] = useState<string | undefined>(
    group ? groupRoles[0]?.ref : (roles[0]?.key ?? EVERYONE),
  );
  const [dragging, setDragging] = useState<number | null>(null);
  const [removing, setRemoving] = useState<TemplateRole | null>(null);
  const everyone = selected === EVERYONE;
  const selectedGroup = groupRoles.find((g) => g.ref === selected);
  const selectedExpanded = expanded.find((x) => x.id === selected);
  const role =
    everyone || selectedGroup || selectedExpanded ? undefined : (roles.find((r) => r.key === selected) ?? roles[0]);
  const setRoles = (next: TemplateRole[]) => setContent({ ...content, roles: next });
  const update = (key: string, patch: Partial<TemplateRole>) =>
    setRoles(roles.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const updateGroupRole = (ref: string, { role_name, ...patch }: GroupRolePatch) => {
    if (!group) return;
    if (ref === GROUP_ROLE) {
      setContent({
        ...content,
        group: {
          ...group,
          ...(role_name === undefined ? {} : { role_name }),
          role: { ...style(group.role), ...patch },
        },
      });
      return;
    }
    const name = ref.slice(GROUP_KIND_PREFIX.length);
    setContent({
      ...content,
      group: {
        ...group,
        role_kinds: (group.role_kinds ?? []).map((k) =>
          k.name === name ? { ...k, ...patch, ...(role_name === undefined ? {} : { role_name }) } : k,
        ),
      },
    });
  };

  const add = () => {
    const key = newKey(
      "role",
      roles.map((r) => r.key),
    );
    setRoles([
      ...roles,
      {
        key,
        name: "",
        color: null,
        hoist: false,
        mentionable: false,
        permissions: [...NEW_ROLE_PERMISSIONS],
      },
    ]);
    setSelected(key);
  };
  const remove = (r: TemplateRole) => {
    const next = removeRole(content, r.key);
    const index = roles.findIndex((x) => x.key === r.key);
    setSelected(
      (next.roles ?? [])[Math.min(index, (next.roles ?? []).length - 1)]?.key ?? groupRoles[0]?.ref ?? EVERYONE,
    );
    setContent(next);
    setRemoving(null);
  };
  const onDragOver = (e: DragEvent, index: number) => {
    if (dragging === null) return;
    e.preventDefault();
    if (index !== dragging) {
      setRoles(move(roles, dragging, index));
      setDragging(index);
    }
  };
  const onKey = (e: KeyboardEvent, index: number) => {
    const to = e.key === "ArrowUp" ? index - 1 : e.key === "ArrowDown" ? index + 1 : null;
    if (to === null || to < 0 || to >= roles.length) return;
    e.preventDefault();
    const key = roles[index]?.key;
    setRoles(move(roles, index, to));
    requestAnimationFrame(() => document.querySelector<HTMLButtonElement>(`[data-role-grip="${key}"]`)?.focus());
  };
  const rowClass = (active: boolean) =>
    cn(
      "flex h-8 min-w-0 flex-1 items-center gap-2 rounded-md px-2 text-left text-body text-foreground outline-none transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring",
      active && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
    );

  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex w-72 shrink-0 flex-col gap-3 overflow-y-auto border-r border-border p-4">
        <p className="px-2 text-caption text-muted-foreground">
          {group
            ? "역할은 그룹마다 만들어져요. 서버에 이미 있는 역할(운영진 등)은 채널 권한에서 이름으로 골라요."
            : "운영진·멘토·수강생처럼 서버에 하나씩 두는 역할을 만들어요."}
        </p>
        {group ? null : (
          <>
            {roles.length < MAX_ROLES ? <AddCard label="역할 추가" onClick={add} /> : null}
            <p className="px-2 text-caption text-muted-foreground">
              위에 있을수록 높은 역할이에요 · {roles.length}/{MAX_ROLES}
            </p>
          </>
        )}
        {group ? null : (
          <ul aria-label="역할 목록" className="flex flex-col gap-0.5">
            {roles.map((r, i) => (
              <li
                key={r.key}
                onDragOver={(e) => onDragOver(e, i)}
                onDrop={(e) => e.preventDefault()}
                className={cn(
                  "flex items-center gap-1 rounded-md",
                  dragging === i && "bg-card shadow-md ring-1 ring-primary",
                )}
              >
                <button
                  type="button"
                  draggable
                  data-role-grip={r.key}
                  aria-label={`${r.name || "이름 없는 역할"} 순서 옮기기 (위·아래 화살표)`}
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
                <button
                  type="button"
                  aria-current={role && r.key === role.key ? "true" : undefined}
                  onClick={() => setSelected(r.key)}
                  className={rowClass(!!role && r.key === role.key)}
                >
                  <RoleDot color={r.color ?? null} />
                  {r.name.trim() ? (
                    <TemplateText text={r.name} className="min-w-0 flex-1 truncate" />
                  ) : (
                    <span className="min-w-0 flex-1 truncate text-muted-foreground">이름 없음</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        )}
        {group ? (
          <>
            <div className="flex flex-col gap-0.5 px-2">
              <h4 className="text-caption-strong text-muted-foreground">새 그룹 기본값</h4>
              <span className="text-caption text-muted-foreground">
                이름 규칙과 기본 설정 · 따로 두지 않은 역할과 적용할 때 더한 그룹이 따라요
              </span>
            </div>
            <ul aria-label="새 그룹 기본값 목록" className="flex flex-col gap-0.5">
              {groupRoles.map((g) => (
                <li key={g.ref} className="flex items-center gap-1 pl-7">
                  <button
                    type="button"
                    aria-current={selectedGroup?.ref === g.ref ? "true" : undefined}
                    onClick={() => setSelected(g.ref)}
                    className={rowClass(selectedGroup?.ref === g.ref)}
                  >
                    <RoleDot color={g.style.color ?? null} />
                    {g.name.trim() ? (
                      <TemplateText text={g.name} className="min-w-0 flex-1 truncate" />
                    ) : (
                      <span className="min-w-0 flex-1 truncate text-muted-foreground">이름 없음</span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
            <div className="flex flex-col gap-0.5 border-t border-border px-2 pt-3">
              <h4 className="text-caption-strong text-muted-foreground">만들어질 그룹 역할</h4>
              <span className="text-caption text-muted-foreground">
                {expanded.length
                  ? `예시 ${variable ?? "그룹"}마다 · 순서는 고정 · 고르면 그 역할만 따로 설정`
                  : `그룹 정보 단계에서 예시 ${variable ?? "그룹"}을 넣으면 보여요.`}
              </span>
            </div>
            {expanded.length ? (
              <ul aria-label="만들어질 그룹 역할 목록" className="flex flex-col gap-0.5">
                {expanded.map((x) => {
                  const look = x.own ?? x.entry.style;
                  const name = variable ? fillGroupValue(x.entry.name, variable, x.value) : x.entry.name;
                  return (
                    <li key={x.id} className="flex items-center gap-1 pl-7">
                      <button
                        type="button"
                        aria-current={selectedExpanded?.id === x.id ? "true" : undefined}
                        onClick={() => setSelected(x.id)}
                        className={rowClass(selectedExpanded?.id === x.id)}
                      >
                        <RoleDot color={look.color ?? null} />
                        <TemplateText text={name} className="min-w-0 flex-1 truncate" />
                        {x.own ? <span className="shrink-0 text-caption text-primary">따로</span> : null}
                      </button>
                    </li>
                  );
                })}
              </ul>
            ) : null}
          </>
        ) : null}
        {group ? null : (
          <button
            type="button"
            aria-current={everyone ? "true" : undefined}
            onClick={() => setSelected(EVERYONE)}
            className={cn(rowClass(everyone), "flex-none border-t border-border pl-9")}
          >
            <Users aria-hidden className="size-4 text-muted-foreground" />
            <span className="flex-1">@everyone</span>
            <span className="text-caption text-muted-foreground">
              {content.everyone_permissions ? "맞추기" : "그대로"}
            </span>
          </button>
        )}
      </div>
      <div className="min-w-0 flex-1 overflow-y-auto p-6">
        {everyone ? (
          <EveryoneFields
            permissions={content.everyone_permissions ?? null}
            superAdmin={superAdmin}
            onChange={(everyone_permissions) => setContent({ ...content, everyone_permissions })}
          />
        ) : selectedExpanded ? (
          <ExpandedRoleFields
            key={selectedExpanded.id}
            role={selectedExpanded}
            variable={variable}
            superAdmin={superAdmin}
            onChange={(next) =>
              setContent(withGroupOverride(content, selectedExpanded.value, selectedExpanded.entry.roleKind, next))
            }
          />
        ) : selectedGroup ? (
          <GroupRoleFields
            key={selectedGroup.ref}
            entry={selectedGroup}
            superAdmin={superAdmin}
            onUpdate={(patch) => updateGroupRole(selectedGroup.ref, patch)}
          />
        ) : role ? (
          <RoleFields
            key={role.key}
            role={role}
            superAdmin={superAdmin}
            onUpdate={(patch) => update(role.key, patch)}
            onRemove={() => (roleUsage(content, role.key) > 0 ? setRemoving(role) : remove(role))}
          />
        ) : (
          <p className="text-body text-muted-foreground">역할이 없어요. 왼쪽 [역할 추가]로 만들어요.</p>
        )}
      </div>
      {removing ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setRemoving(null))}>
          <DialogContent className="flex max-w-110 flex-col gap-4 p-6">
            <DialogTitle className="text-h2 text-foreground">역할을 뺄까요?</DialogTitle>
            <DialogDescription className="text-body text-muted-foreground">
              {`${removing.name.trim() || "이름 없는 역할"}을 쓰는 카테고리·채널 권한 ${roleUsage(content, removing.key)}곳도 함께 빠져요. 템플릿을 저장하기 전에는 반영되지 않아요.`}
            </DialogDescription>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setRemoving(null)}>
                취소
              </Button>
              <Button type="button" variant="destructive" onClick={() => remove(removing)}>
                빼기
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}

function RoleFields({
  role: r,
  superAdmin,
  onUpdate,
  onRemove,
}: {
  role: TemplateRole;
  superAdmin: boolean;
  onUpdate: (patch: Partial<TemplateRole>) => void;
  onRemove: () => void;
}) {
  const id = useId();
  return (
    <section aria-label="역할 편집" className="flex flex-col gap-4">
      <div className="flex min-w-0 items-center gap-2">
        <RoleDot color={r.color ?? null} />
        <h3 className="min-w-0 flex-1 truncate text-h3 text-foreground">
          {r.name.trim() ? <TemplateText text={r.name} /> : "새 역할"}
        </h3>
        <Button type="button" variant="ghost" size="sm" onClick={onRemove}>
          <Trash2 />
          역할 빼기
        </Button>
      </div>
      <PanelSection title="기본 정보">
        <PanelRow label="이름" htmlFor={`${id}-name`} top="text">
          <NameField
            id={`${id}-name`}
            label="역할 이름"
            value={r.name}
            onChange={(name) => onUpdate({ name })}
            placeholder="예: {과정 코드} {기수}"
          />
        </PanelRow>
        <RoleLookRows role={r} onUpdate={onUpdate} />
      </PanelSection>
      <RolePermissions
        permissions={r.permissions ?? []}
        superAdmin={superAdmin}
        onChange={(permissions) => onUpdate({ permissions })}
      />
    </section>
  );
}

type GroupRolePatch = Partial<TemplateRoleStyle> & { role_name?: string };

/** 그룹 역할 (F145·F148): 이름(그룹 변수 필수)·색·따로 표시·멘션·권한. 역할 구분 이름은 그룹 정보 단계에서 */
function GroupRoleFields({
  entry,
  superAdmin,
  onUpdate,
}: {
  entry: GroupRoleEntry;
  superAdmin: boolean;
  onUpdate: (patch: GroupRolePatch) => void;
}) {
  const id = useId();
  const look = style(entry.style);
  const variable = groupVariable(useTemplateEditing().content);
  return (
    <section aria-label="그룹 역할 편집" className="flex flex-col gap-4">
      <div className="flex min-w-0 items-center gap-2">
        <RoleDot color={look.color ?? null} />
        <h3 className="min-w-0 flex-1 truncate text-h3 text-foreground">
          {entry.name.trim() ? <TemplateText text={entry.name} /> : "그룹 역할"}
        </h3>
      </div>
      <p className="text-caption text-muted-foreground">
        {`그룹마다 하나씩 만들어요. 이름에 {${variable ?? "그룹"}}을 넣으면 그룹마다 그 값으로 바뀌어요.`}
      </p>
      <PanelSection title="기본 정보">
        <PanelRow label="이름" htmlFor={`${id}-name`} top="text">
          <NameField
            id={`${id}-name`}
            label="역할 이름"
            value={entry.name}
            onChange={(role_name) => onUpdate({ role_name })}
            perGroup
            placeholder={variable ? `예: {${variable}}${entry.roleKind ? `_${entry.roleKind}` : ""}` : undefined}
          />
        </PanelRow>
        {entry.roleKind !== null ? (
          <PanelRow
            label="역할 구분"
            help="권한에서 '같은 그룹의 이 역할'로 고를 때 쓰는 이름이에요. 그룹 정보 단계에서 바꿔요."
          >
            <span className="font-normal">{entry.roleKind}</span>
          </PanelRow>
        ) : null}
        <RoleLookRows role={look} onUpdate={onUpdate} />
      </PanelSection>
      <RolePermissions
        permissions={look.permissions ?? []}
        superAdmin={superAdmin}
        onChange={(permissions) => onUpdate({ permissions })}
      />
    </section>
  );
}

/**
 * 만들어질 그룹 역할 하나 (G38·F151): 이름은 새 그룹 기본값의 규칙대로, 색·따로 표시·멘션·권한만 이 역할에.
 * 처음엔 기본값을 따르고, 고치면 따로 설정 → [기본값으로 되돌리기]
 */
function ExpandedRoleFields({
  role: x,
  variable,
  superAdmin,
  onChange,
}: {
  role: ExpandedRole;
  variable: string | null;
  superAdmin: boolean;
  onChange: (next: TemplateRoleStyle | null) => void;
}) {
  return (
    <RoleOverrideFields
      label="만들어질 그룹 역할 편집"
      name={variable ? fillGroupValue(x.entry.name, variable, x.value) : x.entry.name}
      caption={`'${x.value}' ${variable ?? "그룹"}의 ${x.entry.roleKind ? `${x.entry.roleKind} 역할` : "그룹 역할"}이에요. 이름은 새 그룹 기본값의 규칙을 따라요.`}
      fallback={x.entry.style}
      own={x.own}
      superAdmin={superAdmin}
      onChange={onChange}
    />
  );
}

/** 그룹 역할 하나의 설정 (역할 단계·적용 위저드 공용, F151·F152): 기본값 따름 ↔ 따로 설정 */
export function RoleOverrideFields({
  label,
  name,
  caption,
  fallback,
  own,
  superAdmin,
  onChange,
}: {
  label: string;
  name: string;
  caption: string;
  /** 따르는 새 그룹 기본값 */
  fallback: TemplateRoleStyle;
  own: TemplateRoleStyle | null;
  superAdmin: boolean;
  onChange: (next: TemplateRoleStyle | null) => void;
}) {
  const look = style(own ?? fallback);
  const patch = (p: Partial<TemplateRoleStyle>) => onChange({ ...look, ...p });
  return (
    <section aria-label={label} className="flex flex-col gap-4">
      <div className="flex min-w-0 items-center gap-2">
        <RoleDot color={look.color ?? null} />
        <h3 className="min-w-0 flex-1 truncate text-h3 text-foreground">
          <TemplateText text={name} />
        </h3>
      </div>
      <p className="text-caption text-muted-foreground">{caption}</p>
      <PanelSection title="기본 정보">
        <PanelRow label="설정" help="처음엔 새 그룹 기본값을 따라요. 고치면 이 역할만 따로 설정돼요.">
          <span className="flex items-center gap-3 font-normal">
            {own ? "따로 설정" : "기본값 따름"}
            {own ? (
              <Button type="button" variant="ghost" size="sm" onClick={() => onChange(null)}>
                기본값으로 되돌리기
              </Button>
            ) : null}
          </span>
        </PanelRow>
        <RoleLookRows role={look} onUpdate={patch} />
      </PanelSection>
      <RolePermissions
        permissions={look.permissions ?? []}
        superAdmin={superAdmin}
        onChange={(permissions) => patch({ permissions })}
      />
    </section>
  );
}

/** @everyone (F138): 그대로 두기 · 템플릿대로 맞추기 + 켠 권한만 남긴다 */
function EveryoneFields({
  permissions,
  superAdmin,
  onChange,
}: {
  permissions: DiscordPermission[] | null;
  superAdmin: boolean;
  onChange: (next: DiscordPermission[] | null) => void;
}) {
  const perms = new Set(permissions ?? []);
  const toggle = (p: DiscordPermission, on: boolean) => {
    const next = new Set(perms);
    if (on) next.add(p);
    else next.delete(p);
    onChange(PERMISSION_GROUPS.flatMap((g) => g.items).filter((x) => next.has(x)));
  };
  return (
    <section aria-label="@everyone 편집" className="flex flex-col gap-4">
      <h3 className="text-h3 text-foreground">@everyone</h3>
      <p className="text-body text-muted-foreground">서버의 모든 멤버가 기본으로 가지는 권한이에요.</p>
      <Segmented
        label="@everyone 권한"
        value={permissions ? "set" : "keep"}
        onChange={(v) => onChange(v === "set" ? [] : null)}
        options={EVERYONE_OPTIONS}
        className="w-80"
      />
      {permissions ? (
        <PanelSection title={`권한 ${perms.size}개`}>
          <p className="text-caption text-muted-foreground">
            {`켠 권한만 남기고 나머지는 꺼요.${superAdmin ? "" : " '위험' 표시가 붙은 권한은 최고 관리자만 바꿀 수 있어요."}`}
          </p>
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
      ) : (
        <p className="text-body text-muted-foreground">적용할 때 서버의 @everyone 권한을 건드리지 않아요.</p>
      )}
    </section>
  );
}

type RoleLook = Pick<TemplateRole, "color" | "hoist" | "mentionable">;

/** 역할의 색·따로 표시·멘션 허용 줄 (역할 단계·전용 역할 공용) */
export function RoleLookRows({ role: r, onUpdate }: { role: RoleLook; onUpdate: (patch: Partial<RoleLook>) => void }) {
  const id = useId();
  return (
    <>
      <PanelRow label="색" htmlFor={`${id}-color`}>
        <span className="flex items-center gap-3 font-normal">
          <input
            id={`${id}-color`}
            type="color"
            value={r.color ?? DEFAULT_COLOR}
            onChange={(e) => onUpdate({ color: e.target.value })}
            className="h-9 w-12 cursor-pointer rounded-md border border-border bg-background p-1"
          />
          <span className="text-body text-foreground tabular-nums">{r.color ?? "기본 색"}</span>
          {r.color ? (
            <Button type="button" variant="ghost" size="sm" onClick={() => onUpdate({ color: null })}>
              색 없애기
            </Button>
          ) : null}
        </span>
      </PanelRow>
      <PanelRow label="따로 표시" htmlFor={`${id}-hoist`} help="멤버 목록에서 이 역할의 멤버를 따로 묶어 보여 줘요.">
        <Switch id={`${id}-hoist`} checked={r.hoist} onCheckedChange={(hoist) => onUpdate({ hoist })} />
      </PanelRow>
      <PanelRow label="멘션 허용" htmlFor={`${id}-mention`} help="누구나 @역할 이름으로 이 역할을 멘션할 수 있어요.">
        <Switch
          id={`${id}-mention`}
          checked={r.mentionable}
          onCheckedChange={(mentionable) => onUpdate({ mentionable })}
        />
      </PanelRow>
    </>
  );
}

/** 역할 자체 권한 (역할 단계·전용 역할 공용): 위험 권한은 최고 관리자만 */
export function RolePermissions({
  title = "권한",
  permissions,
  superAdmin,
  onChange,
}: {
  title?: string;
  permissions: readonly DiscordPermission[];
  superAdmin: boolean;
  onChange: (next: DiscordPermission[]) => void;
}) {
  const perms = new Set(permissions);
  const toggle = (p: DiscordPermission, on: boolean) => {
    const next = new Set(perms);
    if (on) next.add(p);
    else next.delete(p);
    // 권한 목록 순서를 지켜 둔다
    onChange(PERMISSION_GROUPS.flatMap((g) => g.items).filter((x) => next.has(x)));
  };
  return (
    <PanelSection title={`${title} ${perms.size}개`}>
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
  );
}

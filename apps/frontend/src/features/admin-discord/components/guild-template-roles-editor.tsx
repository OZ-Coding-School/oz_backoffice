import { GripVertical, Trash2 } from "lucide-react";
import { useId, useState, type DragEvent, type KeyboardEvent } from "react";

import { PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { move } from "@/features/admin-positions/order";
import { cn } from "@/lib/utils";

import { PERMISSION_GROUPS, type DiscordPermission } from "../api";
import {
  MAX_ROLES,
  NEW_ROLE_PERMISSIONS,
  newKey,
  removeRole,
  roleUsage,
  type GuildTemplateDraft,
} from "../guild-template-draft";
import type { GuildTemplateContent, TemplateRole } from "../guild-templates";
import { AddCard, NameField, RepeatField } from "./guild-template-fields";
import { RoleDot, TemplateText } from "./guild-template-parts";
import { PermissionGroup } from "./roles-tab";

const DEFAULT_COLOR = "#99aab5";

/**
 * 역할 탭 수정 칸 (F132): 왼쪽 맨 위 점선 [역할 추가] + 끌기·↑↓로 순서(위가 높은 역할),
 * 오른쪽은 고른 역할을 바로 고친다. 쓰는 곳이 있는 역할을 지우면 권한 줄도 함께 지운다는 확인(F133).
 */
export function RolesEditor({
  draft,
  onChange,
  superAdmin,
}: {
  draft: GuildTemplateDraft;
  onChange: (next: GuildTemplateDraft) => void;
  superAdmin: boolean;
}) {
  const content = draft.content;
  const roles = content.roles ?? [];
  const [selected, setSelected] = useState<string | undefined>(roles[0]?.key);
  const [dragging, setDragging] = useState<number | null>(null);
  const [removing, setRemoving] = useState<TemplateRole | null>(null);
  const role = roles.find((r) => r.key === selected) ?? roles[0];
  const setContent = (next: GuildTemplateContent) => onChange({ ...draft, content: next });
  const setRoles = (next: TemplateRole[]) => setContent({ ...content, roles: next });
  const update = (key: string, patch: Partial<TemplateRole>) =>
    setRoles(roles.map((r) => (r.key === key ? { ...r, ...patch } : r)));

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
        repeat: null,
      },
    ]);
    setSelected(key);
  };
  const remove = (r: TemplateRole) => {
    const next = removeRole(content, r.key);
    const index = roles.findIndex((x) => x.key === r.key);
    setSelected((next.roles ?? [])[Math.min(index, (next.roles ?? []).length - 1)]?.key);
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

  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex w-72 shrink-0 flex-col gap-3 overflow-y-auto border-r border-border p-4">
        {roles.length < MAX_ROLES ? <AddCard label="역할 추가" onClick={add} /> : null}
        <p className="px-2 text-caption text-muted-foreground">
          위에 있을수록 높은 역할이에요 · {roles.length}/{MAX_ROLES}
        </p>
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
                aria-current={r.key === role?.key ? "true" : undefined}
                onClick={() => setSelected(r.key)}
                className={cn(
                  "flex h-8 min-w-0 flex-1 items-center gap-2 rounded-md px-2 text-left text-body text-foreground outline-none transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring",
                  r.key === role?.key && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
                )}
              >
                <RoleDot color={r.color ?? null} />
                {r.name.trim() ? (
                  <TemplateText text={r.name} className="min-w-0 flex-1 truncate" />
                ) : (
                  <span className="min-w-0 flex-1 truncate text-muted-foreground">이름 없음</span>
                )}
                {r.repeat ? <Badge variant="info">반복</Badge> : null}
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="min-w-0 flex-1 overflow-y-auto p-6">
        {role ? (
          <RoleFields
            key={role.key}
            content={content}
            role={role}
            superAdmin={superAdmin}
            onUpdate={(patch) => update(role.key, patch)}
            onCreateRepeatSet={(set) =>
              setContent({
                ...content,
                repeat_sets: [...(content.repeat_sets ?? []), set],
                roles: roles.map((r) => (r.key === role.key ? { ...r, repeat: set.key } : r)),
              })
            }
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
              {`${removing.name.trim() || "이름 없는 역할"}을 쓰는 카테고리·채널 권한 ${roleUsage(content, removing.key)}곳도 함께 빠져요. [저장]하기 전에는 서버에 반영되지 않아요.`}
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
  content,
  role: r,
  superAdmin,
  onUpdate,
  onCreateRepeatSet,
  onRemove,
}: {
  content: GuildTemplateContent;
  role: TemplateRole;
  superAdmin: boolean;
  onUpdate: (patch: Partial<TemplateRole>) => void;
  onCreateRepeatSet: (set: NonNullable<GuildTemplateContent["repeat_sets"]>[number]) => void;
  onRemove: () => void;
}) {
  const id = useId();
  const perms = new Set(r.permissions ?? []);
  const toggle = (p: DiscordPermission, on: boolean) => {
    const next = new Set(perms);
    if (on) next.add(p);
    else next.delete(p);
    // 권한 목록 순서를 지켜 둔다
    onUpdate({ permissions: PERMISSION_GROUPS.flatMap((g) => g.items).filter((x) => next.has(x)) });
  };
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
            content={content}
            repeatKey={r.repeat}
            placeholder="예: {과정 코드} {기수}"
          />
        </PanelRow>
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
        <PanelRow label="반복" top="text">
          <RepeatField
            content={content}
            value={r.repeat}
            onChange={(repeat) => onUpdate({ repeat })}
            onCreate={onCreateRepeatSet}
            hint="같은 반복 기준의 카테고리·채널 권한에서 이 역할을 고르면 같은 번호의 역할이 연결돼요."
          />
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
    </section>
  );
}

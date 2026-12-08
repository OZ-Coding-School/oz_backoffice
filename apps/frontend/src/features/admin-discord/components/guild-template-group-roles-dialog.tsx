import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

import { groupOverrideStyle, withGroupOverride } from "../guild-template-draft";
import {
  fillGroupValue,
  groupRoleEntries,
  groupVariable,
  type GroupOverride,
  type GuildTemplateContent,
} from "../guild-templates";
import { RoleDot, TemplateText } from "./guild-template-parts";
import { RoleOverrideFields } from "./guild-template-roles-editor";

/**
 * 적용 위저드 [역할 설정] 창 (F152): 템플릿에 없는 그룹 하나의 역할(그룹 역할 · 역할 구분)마다
 * 색·따로 표시·멘션·권한. 처음엔 새 그룹 기본값을 따르고, 고치면 따로 설정. [저장]해야 입력에 넣는다.
 */
export function GroupRolesDialog({
  content,
  value,
  override,
  superAdmin,
  onSave,
  onCancel,
}: {
  content: GuildTemplateContent;
  value: string;
  override: GroupOverride | null;
  superAdmin: boolean;
  /** 바꾼 것이 없으면 null */
  onSave: (next: GroupOverride | null) => void;
  onCancel: () => void;
}) {
  const group = content.group;
  // 이 그룹의 설정만 둔 임시 구성 — 역할 단계와 같은 도우미로 고친다
  const [draft, setDraft] = useState<GuildTemplateContent>(() => ({
    ...content,
    group: group ? { ...group, overrides: override ? [override] : [] } : group,
  }));
  const entries = groupRoleEntries(content);
  const variable = groupVariable(content);
  const [selected, setSelected] = useState(entries[0]?.ref);
  const entry = entries.find((e) => e.ref === selected) ?? entries[0];
  const nameOf = (name: string) => (variable ? fillGroupValue(name, variable, value) : name);
  const save = () => onSave(draft.group?.overrides?.find((o) => o.value.trim() === value.trim()) ?? null);
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent className="flex max-h-[85vh] max-w-240 flex-col gap-0 p-0">
        <div className="flex flex-col gap-1 border-b border-border px-6 py-4">
          <DialogTitle className="text-h2 text-foreground">{`'${value}' 역할 설정`}</DialogTitle>
          <DialogDescription className="text-body text-muted-foreground">
            템플릿에 없는 {variable ?? "그룹"}이라 처음엔 새 그룹 기본값을 따라요. 고친 역할만 따로 설정돼요.
          </DialogDescription>
        </div>
        <div className="flex min-h-0 flex-1">
          <ul
            aria-label={`${value} 역할 목록`}
            className="flex w-60 shrink-0 flex-col gap-0.5 border-r border-border p-4"
          >
            {entries.map((e) => {
              const own = groupOverrideStyle(draft, value, e.roleKind);
              const active = e.ref === entry?.ref;
              return (
                <li key={e.ref}>
                  <button
                    type="button"
                    aria-current={active ? "true" : undefined}
                    onClick={() => setSelected(e.ref)}
                    className={cn(
                      "flex h-8 w-full min-w-0 items-center gap-2 rounded-md px-2 text-left text-body text-foreground outline-none transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring",
                      active && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
                    )}
                  >
                    <RoleDot color={(own ?? e.style).color ?? null} />
                    <TemplateText text={nameOf(e.name)} className="min-w-0 flex-1 truncate" />
                    {own ? <span className="shrink-0 text-caption text-primary">따로</span> : null}
                  </button>
                </li>
              );
            })}
          </ul>
          <div className="min-w-0 flex-1 overflow-y-auto p-6">
            {entry ? (
              <RoleOverrideFields
                key={entry.ref}
                label="새 그룹 역할 편집"
                name={nameOf(entry.name)}
                caption={`'${value}' ${variable ?? "그룹"}의 ${entry.roleKind ? `${entry.roleKind} 역할` : "그룹 역할"}이에요. 이름은 템플릿의 규칙을 따라요.`}
                fallback={entry.style}
                own={groupOverrideStyle(draft, value, entry.roleKind)}
                superAdmin={superAdmin}
                onChange={(next) => setDraft(withGroupOverride(draft, value, entry.roleKind, next))}
              />
            ) : null}
          </div>
        </div>
        <div className="flex justify-end gap-2 border-t border-border px-6 py-4">
          <Button type="button" variant="outline" onClick={onCancel}>
            취소
          </Button>
          <Button type="button" onClick={save}>
            저장
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

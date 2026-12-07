import { Trash2 } from "lucide-react";
import { useId, type ReactNode } from "react";

import { PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";

import { PERMISSION_GROUPS, type DiscordPermission } from "../api";
import {
  DESCRIPTION_LIMIT,
  MAX_VARIABLES,
  NAME_LIMIT,
  VALUE_LIMIT,
  VARIABLE_NAME_LIMIT,
  type GuildTemplateDraft,
} from "../guild-template-draft";
import { repeatUsage, repeatVariable, type GuildTemplateContent } from "../guild-templates";
import { AddCard } from "./guild-template-fields";
import { GuildTemplateScopeBadge } from "./guild-template-parts";
import { PermissionGroup } from "./roles-tab";

const COMMON = "common";
const EVERYONE_OPTIONS = [
  { value: "keep", label: "그대로 두기" },
  { value: "set", label: "정해서 적용" },
] as const;

/**
 * 정보 탭 수정 칸 (F132): 기본 정보(범위는 추가 때만) · 사용자 변수 · 반복 기준 · @everyone 권한.
 * 카드 목록 추가는 맨 위 점선 카드(F86).
 */
export function InfoEditor({
  draft,
  onChange,
  creating,
  bootcampName,
  scopes,
  superAdmin,
}: {
  draft: GuildTemplateDraft;
  onChange: (next: GuildTemplateDraft) => void;
  creating: boolean;
  bootcampName: string | null;
  /** 추가 때 고를 수 있는 범위 */
  scopes: { common: boolean; bootcamps: [string, string][] };
  superAdmin: boolean;
}) {
  const id = useId();
  const c = draft.content;
  const setContent = (next: Partial<GuildTemplateContent>) => onChange({ ...draft, content: { ...c, ...next } });
  const scopeValue = draft.bootcampId === undefined ? "" : (draft.bootcampId ?? COMMON);

  return (
    <div className="flex flex-col gap-4">
      <PanelSection title="기본 정보">
        <PanelRow label="이름" htmlFor={`${id}-name`}>
          <Input
            id={`${id}-name`}
            value={draft.name}
            maxLength={NAME_LIMIT}
            placeholder="예: 기본 기수 서버"
            onChange={(e) => onChange({ ...draft, name: e.target.value })}
          />
        </PanelRow>
        <PanelRow label="설명" htmlFor={`${id}-desc`} top="text">
          <Textarea
            id={`${id}-desc`}
            value={draft.description}
            maxLength={DESCRIPTION_LIMIT}
            rows={2}
            placeholder="어떤 서버에 쓰는 구성인지 적어 두면 고를 때 편해요."
            onChange={(e) => onChange({ ...draft, description: e.target.value })}
            className="font-normal"
          />
        </PanelRow>
        <PanelRow
          label="범위"
          help="과정 템플릿은 그 과정의 기수에만, 공통 템플릿은 모든 과정의 기수에 쓸 수 있어요. 만든 뒤에는 바꿀 수 없어요."
          {...(creating ? { htmlFor: `${id}-scope` } : {})}
        >
          {creating ? (
            <Select
              value={scopeValue}
              onValueChange={(v) => onChange({ ...draft, bootcampId: v === COMMON ? null : v })}
            >
              <SelectTrigger id={`${id}-scope`} className="w-72">
                <SelectValue placeholder="과정을 고르세요" />
              </SelectTrigger>
              <SelectContent>
                {scopes.common ? <SelectItem value={COMMON}>공통 (모든 과정)</SelectItem> : null}
                {scopes.bootcamps.map(([bid, name]) => (
                  <SelectItem key={bid} value={bid}>
                    {name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : (
            <span className="flex items-center gap-2">
              <GuildTemplateScopeBadge bootcampId={draft.bootcampId ?? null} />
              {bootcampName ?? "모든 과정"}
            </span>
          )}
        </PanelRow>
      </PanelSection>

      <VariablesEditor draft={draft} setContent={setContent} />
      <RepeatSetsEditor content={c} />

      <PanelSection title="@everyone 권한">
        <Segmented
          label="@everyone 권한"
          value={c.everyone_permissions ? "set" : "keep"}
          onChange={(v) => setContent({ everyone_permissions: v === "set" ? [] : null })}
          options={EVERYONE_OPTIONS}
          className="w-64"
        />
        {c.everyone_permissions ? (
          <EveryonePermissions
            permissions={c.everyone_permissions}
            superAdmin={superAdmin}
            onChange={(everyone_permissions) => setContent({ everyone_permissions })}
          />
        ) : (
          <p className="text-body text-muted-foreground">서버의 @everyone 권한을 건드리지 않아요.</p>
        )}
      </PanelSection>
    </div>
  );
}

function ItemCard({ label, children }: { label: string; children: ReactNode }) {
  return (
    <li role="group" aria-label={label} className="flex flex-col gap-3 rounded-lg border border-border bg-muted/40 p-3">
      {children}
    </li>
  );
}

function VariablesEditor({
  draft,
  setContent,
}: {
  draft: GuildTemplateDraft;
  setContent: (next: Partial<GuildTemplateContent>) => void;
}) {
  const variables = draft.content.variables ?? [];
  return (
    <PanelSection title={`사용자 변수 ${variables.length}/${MAX_VARIABLES}`}>
      <p className="text-caption text-muted-foreground">
        이름·주제에 {"{변수 이름}"}으로 쓰고 적용할 때 값을 넣어요. 기본값이 없으면 적용할 때 꼭 입력해요.
      </p>
      <ul aria-label="사용자 변수" className="flex flex-col gap-2">
        {variables.length < MAX_VARIABLES ? (
          <li>
            <AddCard
              label="변수 추가"
              onClick={() => setContent({ variables: [{ name: "", default: null }, ...variables] })}
            />
          </li>
        ) : null}
        {variables.map((v, i) => (
          <ItemCard key={i} label={`사용자 변수 ${i + 1}`}>
            <div className="flex items-center gap-2">
              <span aria-hidden className="text-body text-muted-foreground">
                {"{"}
              </span>
              <Input
                aria-label="변수 이름"
                value={v.name}
                maxLength={VARIABLE_NAME_LIMIT}
                placeholder="예: 트랙"
                onChange={(e) =>
                  setContent({ variables: variables.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)) })
                }
                className="w-44"
              />
              <span aria-hidden className="text-body text-muted-foreground">
                {"}"}
              </span>
              <Input
                aria-label="기본값"
                value={v.default ?? ""}
                maxLength={VALUE_LIMIT}
                placeholder="기본값 (없으면 적용할 때 꼭 입력)"
                onChange={(e) =>
                  setContent({
                    variables: variables.map((x, j) => (j === i ? { ...x, default: e.target.value || null } : x)),
                  })
                }
                className="flex-1"
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="px-2"
                aria-label={`${v.name || "새"} 변수 빼기`}
                onClick={() => setContent({ variables: variables.filter((_, j) => j !== i) })}
              >
                <Trash2 />
              </Button>
            </div>
          </ItemCard>
        ))}
      </ul>
    </PanelSection>
  );
}

/** 여러 개 만들기 (G31): 지금은 보기만 — 만들고 고치는 것은 등록·수정 위저드(FD-6d)에서 */
function RepeatSetsEditor({ content }: { content: GuildTemplateContent }) {
  const sets = content.repeat_sets ?? [];
  return (
    <PanelSection title={`여러 개 만들기 ${sets.length}개`}>
      <p className="text-caption text-muted-foreground">
        숫자 범위는 {"{이름 번호}"}, 값 목록은 {"{이름}"}으로 이름을 바꿔요. 여러 개 만들기는 새 등록·수정 화면에서 고칠
        수 있어요.
      </p>
      {sets.length ? (
        <ul aria-label="여러 개 만들기" className="flex flex-col gap-2">
          {sets.map((s) => {
            const used = repeatUsage(content, s.key);
            return (
              <ItemCard key={s.key} label={`여러 개 만들기 ${s.label}`}>
                <div className="flex items-center gap-2">
                  <span className="text-body-strong text-foreground">{s.label}</span>
                  <Badge variant={s.kind === "LIST" ? "info" : "secondary"}>
                    {s.kind === "LIST" ? "값 목록" : "숫자 범위"}
                  </Badge>
                  <span className="ml-auto text-caption text-muted-foreground">
                    {used ? `${used}곳에서 씀` : "쓰는 곳 없음"}
                  </span>
                </div>
                <span className="text-caption text-muted-foreground">
                  {s.kind === "LIST"
                    ? `{${repeatVariable(s)}} · 기본 값 ${(s.default_values ?? []).join(", ") || "없음"}`
                    : `{${repeatVariable(s)}} · 기본 ${s.default_start} ~ ${s.default_end}`}
                </span>
              </ItemCard>
            );
          })}
        </ul>
      ) : (
        <p className="text-body text-muted-foreground">여러 개 만들기가 없어요.</p>
      )}
    </PanelSection>
  );
}

function EveryonePermissions({
  permissions,
  superAdmin,
  onChange,
}: {
  permissions: DiscordPermission[];
  superAdmin: boolean;
  onChange: (next: DiscordPermission[]) => void;
}) {
  const perms = new Set(permissions);
  const toggle = (p: DiscordPermission, on: boolean) => {
    const next = new Set(perms);
    if (on) next.add(p);
    else next.delete(p);
    onChange([...next]);
  };
  return (
    <div className="flex flex-col gap-2">
      <p className="text-caption text-muted-foreground">
        {`켠 권한 ${perms.size}개만 남기고 나머지는 꺼요.`}
        {superAdmin ? "" : " '위험' 표시가 붙은 권한은 최고 관리자만 바꿀 수 있어요."}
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
    </div>
  );
}

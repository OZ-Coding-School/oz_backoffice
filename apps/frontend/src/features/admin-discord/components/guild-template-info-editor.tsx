import { Plus, Trash2, X } from "lucide-react";
import { useId, useState, type ReactNode } from "react";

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
  MAX_REPEAT,
  MAX_REPEAT_SETS,
  MAX_REPEAT_VARIABLES,
  MAX_VARIABLES,
  NAME_LIMIT,
  newKey,
  REPEAT_LABEL_LIMIT,
  VALUE_LIMIT,
  VARIABLE_NAME_LIMIT,
  type GuildTemplateDraft,
} from "../guild-template-draft";
import { repeatUsage, type GuildTemplateContent, type TemplateRepeatSet } from "../guild-templates";
import { GuildTemplateScopeBadge } from "./guild-template-parts";
import { PermissionGroup } from "./roles-tab";

const COMMON = "common";
const ADD_CLASS =
  "flex h-11 items-center justify-center gap-1.5 rounded-xl border border-dashed border-primary/40 bg-sidebar-accent/40 text-body text-primary-text outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring";
const INPUT_OPTIONS = [
  { value: "COUNT", label: "개수 반복" },
  { value: "NAMES", label: "목록 적용" },
] as const;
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
      <RepeatSetsEditor content={c} setContent={setContent} />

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

function AddCard({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className={ADD_CLASS}>
      <Plus aria-hidden className="size-4" />
      {label}
    </button>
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

function RepeatSetsEditor({
  content,
  setContent,
}: {
  content: GuildTemplateContent;
  setContent: (next: Partial<GuildTemplateContent>) => void;
}) {
  const sets = content.repeat_sets ?? [];
  const update = (i: number, next: Partial<TemplateRepeatSet>) =>
    setContent({ repeat_sets: sets.map((s, j) => (j === i ? { ...s, ...next } : s)) });
  const add = () =>
    setContent({
      repeat_sets: [
        {
          key: newKey(
            "repeat",
            sets.map((s) => s.key),
          ),
          label: "",
          input: "COUNT",
          default_count: 1,
          variables: [],
        },
        ...sets,
      ],
    });
  return (
    <PanelSection title={`반복 기준 ${sets.length}/${MAX_REPEAT_SETS}`}>
      <p className="text-caption text-muted-foreground">
        역할·카테고리·채널을 여러 벌 만들 때 써요. 개수 반복은 {"{번호}"}로, 목록 적용은 줄마다 넣은 기준 변수 값으로
        이름을 바꿔요. 어디서 반복할지는 역할·채널 탭에서 정해요.
      </p>
      <ul aria-label="반복 기준" className="flex flex-col gap-2">
        {sets.length < MAX_REPEAT_SETS ? (
          <li>
            <AddCard label="반복 기준 추가" onClick={add} />
          </li>
        ) : null}
        {sets.map((s, i) => {
          const used = repeatUsage(content, s.key);
          return (
            <ItemCard key={s.key} label={`반복 기준 ${s.label || i + 1}`}>
              <div className="flex items-center gap-2">
                <Input
                  aria-label="반복 기준 이름"
                  value={s.label}
                  maxLength={REPEAT_LABEL_LIMIT}
                  placeholder="예: 팀"
                  onChange={(e) => update(i, { label: e.target.value })}
                  className="w-44"
                />
                <Segmented
                  label="반복 방식"
                  value={s.input}
                  onChange={(input) =>
                    update(i, input === "COUNT" ? { input, variables: [] } : { input, default_count: 1 })
                  }
                  options={INPUT_OPTIONS}
                  className="w-56"
                />
                <span className="ml-auto text-caption text-muted-foreground">
                  {used ? `${used}곳에서 씀` : "쓰는 곳 없음"}
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="px-2"
                  aria-label={`${s.label || "새"} 반복 기준 빼기`}
                  title={used ? "쓰는 곳이 있어 뺄 수 없어요" : undefined}
                  disabled={used > 0}
                  onClick={() => setContent({ repeat_sets: sets.filter((_, j) => j !== i) })}
                >
                  <Trash2 />
                </Button>
              </div>
              {s.input === "COUNT" ? (
                <label className="flex items-center gap-2 text-body text-muted-foreground">
                  기본 개수
                  <Input
                    type="number"
                    aria-label="기본 개수"
                    min={0}
                    max={MAX_REPEAT}
                    value={s.default_count}
                    onChange={(e) =>
                      update(i, {
                        default_count: Math.min(MAX_REPEAT, Math.max(0, Math.trunc(Number(e.target.value)))),
                      })
                    }
                    className="w-20"
                  />
                  <span className="text-caption">개 · {"{번호}"}는 1부터 매겨요 · 적용할 때 바꿀 수 있어요</span>
                </label>
              ) : (
                <RepeatVariables
                  label={s.label}
                  variables={s.variables ?? []}
                  onChange={(variables) => update(i, { variables })}
                />
              )}
            </ItemCard>
          );
        })}
      </ul>
    </PanelSection>
  );
}

/** 목록 적용의 기준 변수: 칩 + 입력 (Enter로 추가) */
function RepeatVariables({
  label,
  variables,
  onChange,
}: {
  label: string;
  variables: string[];
  onChange: (variables: string[]) => void;
}) {
  const [text, setText] = useState("");
  const name = text.trim();
  const canAdd = !!name && !variables.includes(name) && variables.length < MAX_REPEAT_VARIABLES;
  const add = () => {
    if (!canAdd) return;
    onChange([...variables, name]);
    setText("");
  };
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-body text-muted-foreground">기준 변수</span>
        {variables.map((v) => (
          <Badge key={v} variant="info" className="gap-1 pr-1">
            {`{${v}}`}
            <button
              type="button"
              aria-label={`${v} 기준 변수 빼기`}
              onClick={() => onChange(variables.filter((x) => x !== v))}
              className="rounded-sm outline-none hover:bg-info/20 focus-visible:ring-2 focus-visible:ring-ring"
            >
              <X aria-hidden className="size-3" />
            </button>
          </Badge>
        ))}
        {variables.length < MAX_REPEAT_VARIABLES ? (
          <span className="flex items-center gap-1.5">
            <Input
              aria-label={`${label || "반복 기준"} 기준 변수 이름`}
              value={text}
              maxLength={VARIABLE_NAME_LIMIT}
              placeholder="예: 스터디명"
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  add();
                }
              }}
              className="h-8 w-36"
            />
            <Button type="button" variant="outline" size="sm" disabled={!canAdd} onClick={add}>
              추가
            </Button>
          </span>
        ) : null}
      </div>
      <span className="text-caption text-muted-foreground">
        적용할 때 줄마다 기준 변수 값을 넣고, 줄 수만큼 만들어요. 최대 {MAX_REPEAT_VARIABLES}개.
      </span>
    </div>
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

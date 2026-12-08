import { useId, type ReactNode } from "react";

import { PanelRow, PanelSection } from "@/components/panel";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";

import { cn } from "@/lib/utils";

import { DESCRIPTION_LIMIT, NAME_LIMIT, withKind, type GuildTemplateDraft } from "../guild-template-draft";
import {
  BASIC_KIND_HELP,
  DEFAULT_PREFIX,
  GROUP_KINDS,
  GROUP_VARIABLE,
  groupRoleName,
  TEMPLATE_KIND_LABELS,
  type TemplateKind,
} from "../guild-templates";
import { GuildTemplateScopeBadge } from "./guild-template-parts";

const COMMON = "common";

/**
 * 위저드 기본 정보 단계 (F137·F144): 이름·설명·과정 + 템플릿 유형(범위·유형은 추가·복제 때만 고른다).
 * 사용자 변수는 쓰는 자리(이름 칸의 [+ 값 넣기])에서 만든다.
 */
export function InfoStep({
  draft,
  onChange,
  creating,
  bootcampName,
  scopes,
}: {
  draft: GuildTemplateDraft;
  onChange: (next: GuildTemplateDraft) => void;
  creating: boolean;
  bootcampName: string | null;
  /** 추가 때 고를 수 있는 범위 */
  scopes: { common: boolean; bootcamps: [string, string][] };
}) {
  const id = useId();
  const scopeValue = draft.bootcampId === undefined ? "" : (draft.bootcampId ?? COMMON);
  const kind = draft.content.kind ?? "BASIC";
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
          label="과정"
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
        {creating ? null : <PanelRow label="유형">{TEMPLATE_KIND_LABELS[kind]}</PanelRow>}
      </PanelSection>
      {creating ? (
        <KindPicker value={kind} onChange={(k) => onChange({ ...draft, content: withKind(draft.content, k) })} />
      ) : null}
    </div>
  );
}

/** 그룹형 카드의 한 줄 예시: 그룹 변수 · 만들어지는 역할 이름 */
const KIND_EXAMPLE: Record<Exclude<TemplateKind, "BASIC">, string> = {
  LEVEL: "A반",
  PROJECT: "1팀",
  STUDY: "1팀",
  GROUP: "1그룹",
};

/** 템플릿 유형 (F144): 설명이 있는 라디오 카드 — 과정별 기본 템플릿(넓게) + 그룹마다 만들기 4개 */
function KindPicker({ value, onChange }: { value: TemplateKind; onChange: (kind: TemplateKind) => void }) {
  return (
    <PanelSection title="템플릿 유형">
      <p className="text-caption text-muted-foreground">만든 뒤에는 유형을 바꿀 수 없어요.</p>
      <div role="radiogroup" aria-label="템플릿 유형" className="flex flex-col gap-3">
        <KindCard kind="BASIC" checked={value === "BASIC"} onSelect={onChange}>
          {BASIC_KIND_HELP}
        </KindCard>
        <p className="pt-1 text-caption font-medium text-muted-foreground">그룹마다 만들기</p>
        <div className="grid grid-cols-2 gap-3">
          {GROUP_KINDS.map((k) => (
            <KindCard key={k} kind={k} checked={value === k} onSelect={onChange}>
              <span className="flex flex-col gap-0.5">
                <span>{`그룹 변수 {${GROUP_VARIABLE[k]}}`}</span>
                <span>{`예: ${groupRoleName(DEFAULT_PREFIX[k], KIND_EXAMPLE[k])}, ${groupRoleName(DEFAULT_PREFIX[k], KIND_EXAMPLE[k], "리더")}`}</span>
              </span>
            </KindCard>
          ))}
        </div>
      </div>
    </PanelSection>
  );
}

function KindCard({
  kind,
  checked,
  onSelect,
  children,
}: {
  kind: TemplateKind;
  checked: boolean;
  onSelect: (kind: TemplateKind) => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={checked}
      onClick={() => onSelect(kind)}
      className={cn(
        "flex flex-col gap-1.5 rounded-xl border bg-card px-4 py-3 text-left outline-none transition-colors hover:border-primary/60 focus-visible:ring-2 focus-visible:ring-ring",
        checked ? "border-primary ring-1 ring-primary" : "border-border",
      )}
    >
      <span className="flex items-center gap-2">
        <span
          aria-hidden
          className={cn(
            "flex size-4 shrink-0 items-center justify-center rounded-full border-2",
            checked ? "border-primary" : "border-muted-foreground/50",
          )}
        >
          {checked ? <span className="size-2 rounded-full bg-primary" /> : null}
        </span>
        <span className="text-body-strong text-foreground">{TEMPLATE_KIND_LABELS[kind]}</span>
      </span>
      <span className="pl-6 text-caption text-muted-foreground">{children}</span>
    </button>
  );
}

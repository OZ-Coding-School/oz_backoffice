import { useQuery } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import { Plus, X } from "lucide-react";
import { useId, useMemo, useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { DiscardDialog } from "@/features/admin-org/components/shared";
import { errorText } from "@/features/admin-org/text";
import { hasPermissionIn, staffAccessQuery, type StaffAccess } from "@/features/staff/api";
import { pickableCohorts } from "@/features/staff/current-cohort";
import { cn } from "@/lib/utils";

import {
  canManageTemplate,
  CATEGORY_LABELS,
  CATEGORY_ORDER,
  messageVariablesQuery,
  SCOPE_LABELS,
  SCOPE_ORDER,
  scopeTarget,
  useCreateTemplate,
  useUpdateTemplate,
  VARIABLE_INPUT_LABELS,
  VARIABLE_KIND_LABELS,
  VARIABLE_TYPE_LABELS,
  VARIABLE_TYPE_ORDER,
  type MessageTemplate,
  type TemplateCategory,
  type TemplateScope,
  type UserVariable,
  type VariableInput,
  type VariableKind,
  type VariableType,
} from "../message-templates";
import type { TemplatesSearch } from "./message-templates-page";
import { ScopeBadge } from "./template-parts";
import { TemplatePreview } from "./template-preview";
import { DateVariableChip, MentionChip } from "./body-helpers";

const BODY_MODES = [
  { value: "edit", label: "편집" },
  { value: "preview", label: "미리보기" },
] as const;

const MANAGE = "discord.message_template.manage";
const BODY_LIMIT = 2000;
const MAX_VARIABLES = 20;
const NONE = "__none__";
const KIND_ORDER: VariableKind[] = ["COHORT", "SEND_TIME", "STAFF"];

interface VariableDraft {
  key: number;
  name: string;
  type: VariableType;
  input: VariableInput;
  default: string;
  options: string[];
  description: string;
}

let nextKey = 1;
function draftOf(v?: UserVariable): VariableDraft {
  return {
    key: nextKey++,
    name: v?.name ?? "",
    type: v?.type ?? "TEXT",
    input: v?.input ?? "TASK",
    default: v?.default ?? "",
    options: v?.options ?? [],
    description: v?.description ?? "",
  };
}

function toVariable(d: VariableDraft): UserVariable {
  return {
    name: d.name.trim(),
    type: d.type,
    input: d.input,
    default: d.default.trim() || null,
    options: d.type === "SELECT" ? d.options : [],
    description: d.description.trim() || null,
  };
}

/** 추가할 수 있는 범위: 공통은 데이터 범위 전체, 과정은 그 과정 범위, 기수는 그 기수 범위 (서버 규칙과 같게) */
function writable(access: StaffAccess) {
  const cohorts = pickableCohorts(access.cohorts).filter((c) => hasPermissionIn(access, MANAGE, c));
  const bootcamps = new Map<string, string>();
  for (const c of pickableCohorts(access.cohorts))
    if (canManageTemplate(access, { bootcampId: c.bootcamp_id, cohortId: null }))
      bootcamps.set(c.bootcamp_id, c.bootcamp_name);
  return {
    all: canManageTemplate(access, { bootcampId: null, cohortId: null }),
    bootcamps: [...bootcamps].sort((a, b) => a[1].localeCompare(b[1], "ko")),
    cohorts,
  };
}

/**
 * 템플릿 추가·수정 폼 (F122): 기본 정보(범위는 추가 때만) · 본문(큰 입력칸 + 변수 칩) · 사용자 변수(점선 카드로 추가).
 * 수정은 통째로 저장한다(PUT). `onDone(만든 템플릿)`은 추가면 만든 템플릿, 취소·수정이면 없음.
 */
export function TemplateForm({
  template,
  search,
  onDone,
}: {
  template?: MessageTemplate;
  search?: TemplatesSearch;
  onDone: (created?: MessageTemplate) => void;
}) {
  const id = useId();
  const access = useQuery(staffAccessQuery);
  const variablesInfo = useQuery(messageVariablesQuery);
  const create = useCreateTemplate();
  const update = useUpdateTemplate(template?.id ?? "");
  const pending = create.isPending || update.isPending;
  const bodyRef = useRef<HTMLTextAreaElement>(null);

  const allowed = useMemo(() => (access.data ? writable(access.data) : null), [access.data]);
  const scopes = allowed
    ? SCOPE_ORDER.filter((s) =>
        s === "ALL" ? allowed.all : s === "BOOTCAMP" ? allowed.bootcamps.length > 0 : allowed.cohorts.length > 0,
      )
    : [];
  const initialScope: TemplateScope = search?.cohort ? "COHORT" : search?.bootcamp ? "BOOTCAMP" : "ALL";
  const initialBootcamp = search?.bootcamp ?? allowed?.cohorts.find((c) => c.id === search?.cohort)?.bootcamp_id ?? "";

  const [scope, setScope] = useState<TemplateScope | null>(null);
  const [bootcampId, setBootcampId] = useState<string | null>(null);
  const [cohortId, setCohortId] = useState<string | null>(null);
  const [name, setName] = useState(template?.name ?? "");
  const [category, setCategory] = useState<TemplateCategory>(template?.category ?? "ETC");
  const [description, setDescription] = useState(template?.description ?? "");
  const [body, setBody] = useState(template?.body ?? "");
  const [variables, setVariables] = useState<VariableDraft[]>(() => (template?.variables ?? []).map(draftOf));
  const [error, setError] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  // 본문 섹션 안에서 편집 ↔ 디스코드 메시지 미리보기 (F122)
  const [bodyMode, setBodyMode] = useState<"edit" | "preview">("edit");

  // 범위·과정·기수는 처음엔 주소의 필터를 따르고(쓸 수 없으면 쓸 수 있는 첫 범위), 고르면 그 값
  const pickedScope = scope ?? (scopes.includes(initialScope) ? initialScope : (scopes[0] ?? "ALL"));
  const pickedBootcamp = bootcampId ?? (allowed?.bootcamps.some(([b]) => b === initialBootcamp) ? initialBootcamp : "");
  const pickedCohort =
    cohortId ?? (allowed?.cohorts.some((c) => c.id === search?.cohort) ? (search?.cohort ?? "") : "");
  const cohortBootcamp = bootcampId ?? allowed?.cohorts.find((c) => c.id === pickedCohort)?.bootcamp_id ?? "";

  const initial = useMemo(
    () =>
      JSON.stringify({
        name: template?.name ?? "",
        category: template?.category ?? "ETC",
        description: template?.description ?? "",
        body: template?.body ?? "",
        variables: (template?.variables ?? []).map((v) => toVariable(draftOf(v))),
      }),
    [template],
  );
  const current = JSON.stringify({ name, category, description, body, variables: variables.map(toVariable) });
  const dirty = current !== initial || scope !== null || bootcampId !== null || cohortId !== null;
  const blocker = useBlocker({
    shouldBlockFn: () => dirty && !pending,
    enableBeforeUnload: () => dirty,
    withResolver: true,
  });

  // 입력 확인 (나머지 검사는 서버, 422 문구를 그대로 보여 준다)
  const names = variables.map((v) => v.name.trim());
  const problems = {
    name: !name.trim() ? "이름을 입력하세요." : null,
    body: !body.trim() ? "본문을 입력하세요." : body.length > BODY_LIMIT ? "본문은 2,000자까지예요." : null,
    target:
      !template && pickedScope === "BOOTCAMP" && !pickedBootcamp
        ? "과정을 고르세요."
        : !template && pickedScope === "COHORT" && !pickedCohort
          ? "기수를 고르세요."
          : null,
    variables: variables.some((v) => !v.name.trim())
      ? "변수 이름을 입력하세요."
      : new Set(names).size !== names.length
        ? "같은 이름의 변수가 있어요."
        : variables.some((v) => v.type === "SELECT" && v.options.length === 0)
          ? "선택지 변수에는 선택지를 하나 이상 넣어요."
          : null,
  };
  const invalid = Object.values(problems).some(Boolean);

  /** 커서 자리에 글자를 넣는다 (변수 칩·날짜 창·멘션 창) */
  const insert = (text: string) => {
    const el = bodyRef.current;
    const start = el?.selectionStart ?? body.length;
    const end = el?.selectionEnd ?? body.length;
    setBody(body.slice(0, start) + text + body.slice(end));
    requestAnimationFrame(() => {
      if (!el) return;
      el.focus();
      el.setSelectionRange(start + text.length, start + text.length);
    });
  };

  const onSubmit = async () => {
    setTouched(true);
    if (invalid) {
      setBodyMode("edit");
      return;
    }
    setError(null);
    const content = {
      name: name.trim(),
      category,
      description: description.trim() || null,
      body,
      variables: variables.map(toVariable),
    };
    try {
      if (template) {
        await update.mutateAsync(content);
        toast.success(`${content.name} 템플릿을 저장했어요`);
        onDone();
      } else {
        const created = await create.mutateAsync({
          ...content,
          bootcamp_id: pickedScope === "BOOTCAMP" ? pickedBootcamp : null,
          cohort_id: pickedScope === "COHORT" ? pickedCohort : null,
        });
        toast.success(`${created.name} 템플릿을 만들었어요`);
        onDone(created);
      }
    } catch (e) {
      setError(errorText(e));
    }
  };

  const systemVariables = variablesInfo.data?.variables ?? [];
  const bootcampCohorts = (allowed?.cohorts ?? [])
    .filter((c) => c.bootcamp_id === cohortBootcamp)
    .sort((a, b) => b.cohort_number - a.cohort_number);
  const cohortBootcamps = [...new Map((allowed?.cohorts ?? []).map((c) => [c.bootcamp_id, c.bootcamp_name]))].sort(
    (a, b) => a[1].localeCompare(b[1], "ko"),
  );

  return (
    <form
      aria-label={template ? `${template.name} 수정` : "템플릿 추가"}
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit();
      }}
      className="flex min-h-0 flex-1 flex-col"
    >
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
        <PanelSection title="기본 정보">
          {template ? (
            <PanelRow label="범위" help="범위는 만든 뒤 바꿀 수 없어요.">
              <span className="flex items-center gap-2">
                <ScopeBadge scope={template.scope} />
                {scopeTarget(template)}
              </span>
            </PanelRow>
          ) : (
            <>
              <PanelRow
                label="범위"
                help="공통은 모든 과정, 과정은 그 과정의 모든 기수, 기수는 그 기수의 작업에서만 골라 써요. 만든 뒤에는 바꿀 수 없어요."
              >
                <Segmented<TemplateScope>
                  label="범위"
                  value={pickedScope}
                  onChange={setScope}
                  options={scopes.map((s) => ({ value: s, label: SCOPE_LABELS[s] }))}
                />
              </PanelRow>
              {pickedScope === "BOOTCAMP" ? (
                <PanelRow label="과정" htmlFor={`${id}-bootcamp`}>
                  <Select value={pickedBootcamp} onValueChange={setBootcampId}>
                    <SelectTrigger
                      id={`${id}-bootcamp`}
                      className="font-normal"
                      aria-invalid={touched && !pickedBootcamp}
                    >
                      <SelectValue placeholder="과정을 선택하세요" />
                    </SelectTrigger>
                    <SelectContent>
                      {allowed?.bootcamps.map(([bid, bname]) => (
                        <SelectItem key={bid} value={bid}>
                          {bname}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </PanelRow>
              ) : null}
              {pickedScope === "COHORT" ? (
                <>
                  <PanelRow label="과정" htmlFor={`${id}-cohort-bootcamp`}>
                    <Select
                      value={cohortBootcamp}
                      onValueChange={(v) => {
                        setBootcampId(v);
                        setCohortId("");
                      }}
                    >
                      <SelectTrigger id={`${id}-cohort-bootcamp`} className="font-normal">
                        <SelectValue placeholder="과정을 선택하세요" />
                      </SelectTrigger>
                      <SelectContent>
                        {cohortBootcamps.map(([bid, bname]) => (
                          <SelectItem key={bid} value={bid}>
                            {bname}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </PanelRow>
                  <PanelRow label="기수" htmlFor={`${id}-cohort`}>
                    <Select value={pickedCohort} onValueChange={setCohortId} disabled={!cohortBootcamp}>
                      <SelectTrigger
                        id={`${id}-cohort`}
                        className="font-normal"
                        aria-invalid={touched && !pickedCohort}
                      >
                        <SelectValue placeholder={cohortBootcamp ? "기수를 선택하세요" : "과정을 먼저 고르세요"} />
                      </SelectTrigger>
                      <SelectContent>
                        {bootcampCohorts.map((c) => (
                          <SelectItem key={c.id} value={c.id}>
                            {c.cohort_number}기
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </PanelRow>
                </>
              ) : null}
              {touched && problems.target ? <FieldError>{problems.target}</FieldError> : null}
            </>
          )}
          <PanelRow label="이름" htmlFor={`${id}-name`}>
            <Input
              id={`${id}-name`}
              value={name}
              maxLength={50}
              placeholder="예: 주간 만족도 설문 안내"
              aria-invalid={touched && !!problems.name}
              onChange={(e) => setName(e.target.value)}
              className="font-normal"
            />
          </PanelRow>
          {touched && problems.name ? <FieldError>{problems.name}</FieldError> : null}
          <PanelRow label="분류" htmlFor={`${id}-category`}>
            <Select value={category} onValueChange={(v) => setCategory(v as TemplateCategory)}>
              <SelectTrigger id={`${id}-category`} className="font-normal">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {CATEGORY_ORDER.map((c) => (
                  <SelectItem key={c} value={c}>
                    {CATEGORY_LABELS[c]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </PanelRow>
          <PanelRow label="설명" htmlFor={`${id}-description`} top>
            <Textarea
              id={`${id}-description`}
              value={description}
              maxLength={300}
              rows={2}
              placeholder="언제 쓰는 템플릿인지 적어 두면 작업을 만들 때 고르기 쉬워요"
              onChange={(e) => setDescription(e.target.value)}
              className="font-normal"
            />
          </PanelRow>
        </PanelSection>

        <PanelSection
          title="본문"
          actions={
            <Segmented
              label="본문 보기"
              value={bodyMode}
              onChange={setBodyMode}
              options={BODY_MODES}
              className="w-44"
            />
          }
        >
          {bodyMode === "preview" ? (
            <TemplatePreview
              scope={template?.scope ?? pickedScope}
              bootcampId={template ? template.bootcamp_id : pickedBootcamp || null}
              cohortId={template ? template.cohort_id : pickedCohort || null}
              body={body}
              variables={variables.filter((v) => v.name.trim()).map(toVariable)}
            />
          ) : (
            <>
              <div className="flex flex-col gap-2" aria-label="변수 넣기" role="group">
                {KIND_ORDER.map((kind) => {
                  const items = systemVariables.filter((v) => v.kind === kind);
                  return items.length ? (
                    <ChipRow key={kind} label={VARIABLE_KIND_LABELS[kind]}>
                      {items.map((v) =>
                        v.value_kind === "DATE" ? (
                          <DateVariableChip key={v.name} name={v.name} title={v.description} onInsert={insert} />
                        ) : (
                          <VariableChip
                            key={v.name}
                            name={v.name}
                            title={v.description}
                            onClick={() => insert(`{${v.name}}`)}
                          />
                        ),
                      )}
                    </ChipRow>
                  ) : null;
                })}
                {variables.some((v) => v.name.trim()) ? (
                  <ChipRow label="사용자 변수">
                    {[...new Map(variables.filter((v) => v.name.trim()).map((v) => [v.name.trim(), v.type]))].map(
                      ([n, type]) =>
                        type === "DATE" ? (
                          <DateVariableChip key={n} name={n} user onInsert={insert} />
                        ) : (
                          <VariableChip key={n} name={n} user onClick={() => insert(`{${n}}`)} />
                        ),
                    )}
                  </ChipRow>
                ) : null}
                <ChipRow label="멘션">
                  {(["role", "channel"] as const).map((kind) => (
                    <MentionChip
                      key={kind}
                      kind={kind}
                      cohortId={template ? template.cohort_id : pickedCohort || null}
                      bootcampId={
                        template
                          ? (template.bootcamp_id ?? null)
                          : pickedScope === "COHORT"
                            ? cohortBootcamp || null
                            : pickedBootcamp || null
                      }
                      onInsert={insert}
                    />
                  ))}
                </ChipRow>
              </div>
              <Textarea
                ref={bodyRef}
                aria-label="본문"
                value={body}
                rows={12}
                placeholder={"예: {기수 역할} {기수} 여러분, {발송일:M/D(요일)} 주간 설문을 열었어요."}
                aria-invalid={touched && !!problems.body}
                onChange={(e) => setBody(e.target.value)}
                className="font-normal"
              />
              <div className="flex items-start justify-between gap-3">
                <p className="text-caption text-muted-foreground">
                  칩을 누르면 커서 자리에 변수가 들어가요. 날짜 칩은 형식·계산·D-day를, 멘션 칩은 서버의 역할·채널을
                  골라 넣어요. 중괄호 글자는 {"{{"}·{"}}"}로 써요.
                </p>
                <span
                  className={cn(
                    "shrink-0 text-caption tabular-nums",
                    body.length > BODY_LIMIT ? "text-destructive-text" : "text-muted-foreground",
                  )}
                >
                  {body.length.toLocaleString()} / 2,000자
                </span>
              </div>
            </>
          )}
          {touched && problems.body ? <FieldError>{problems.body}</FieldError> : null}
        </PanelSection>

        <PanelSection title={`사용자 변수 ${variables.length} / ${MAX_VARIABLES}`}>
          <p className="text-caption text-muted-foreground">
            설문 링크·과제 마감일처럼 작업마다 넣을 값이에요. 작업 공통은 작업에 한 번, 대상 기수별은 기수마다 입력해요.
          </p>
          {variables.length < MAX_VARIABLES ? (
            <button
              type="button"
              onClick={() => setVariables([draftOf(), ...variables])}
              className="flex h-11 items-center justify-center gap-1.5 rounded-xl border border-dashed border-primary/40 bg-sidebar-accent/40 text-body text-primary-text outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring"
            >
              <Plus aria-hidden className="size-4" />
              변수 추가
            </button>
          ) : null}
          {variables.map((v, i) => (
            <VariableCard
              key={v.key}
              draft={v}
              index={i}
              touched={touched}
              onChange={(next) => setVariables(variables.map((x) => (x.key === v.key ? next : x)))}
              onRemove={() => setVariables(variables.filter((x) => x.key !== v.key))}
            />
          ))}
          {touched && problems.variables ? <FieldError>{problems.variables}</FieldError> : null}
        </PanelSection>
        {error ? <Alert variant="error" title={error} /> : null}
      </div>
      <div className="flex justify-end gap-2 border-t border-border px-6 py-3">
        <Button type="button" variant="outline" onClick={() => onDone()}>
          취소
        </Button>
        <Button type="submit" disabled={pending || (template ? !dirty : false)}>
          {template ? "저장" : "만들기"}
        </Button>
      </div>
      <DiscardDialog blocker={blocker} />
    </form>
  );
}

function FieldError({ children }: { children: string }) {
  return <p className="text-caption text-destructive-text">{children}</p>;
}

function ChipRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-start gap-3">
      <span className="w-20 shrink-0 pt-1 text-caption text-muted-foreground">{label}</span>
      <div className="flex flex-wrap gap-1.5">{children}</div>
    </div>
  );
}

function VariableChip({
  name,
  title,
  user = false,
  onClick,
}: {
  name: string;
  title?: string;
  user?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      title={title}
      aria-label={`${name} 넣기`}
      onClick={onClick}
      className={cn(
        "rounded-md px-2 py-1 text-caption ring-1 outline-none ring-inset focus-visible:ring-2 focus-visible:ring-ring",
        user
          ? "bg-info/12 text-info-text ring-info/30 hover:bg-info/20"
          : "bg-primary/10 text-primary-text ring-primary/25 hover:bg-primary/18",
      )}
    >
      {`{${name}}`}
    </button>
  );
}

/** 사용자 변수 카드: 이름 · 유형 · 입력 방식 · (선택지) · 기본값 · 설명 */
function VariableCard({
  draft: v,
  index,
  touched,
  onChange,
  onRemove,
}: {
  draft: VariableDraft;
  index: number;
  touched: boolean;
  onChange: (next: VariableDraft) => void;
  onRemove: () => void;
}) {
  const id = useId();
  const label = v.name.trim() || `새 변수 ${index + 1}`;
  const [option, setOption] = useState("");
  const set = (patch: Partial<VariableDraft>) => onChange({ ...v, ...patch });
  const addOption = () => {
    const value = option.trim();
    if (!value || v.options.includes(value) || v.options.length >= 20) return;
    set({ options: [...v.options, value] });
    setOption("");
  };
  return (
    <div
      role="group"
      aria-label={label}
      className="flex flex-col gap-3 rounded-lg border border-border bg-muted/40 p-3"
    >
      <div className="flex items-center gap-2">
        <span className="min-w-0 flex-1 truncate text-body-strong text-foreground">
          {v.name.trim() ? `{${v.name.trim()}}` : label}
        </span>
        <Badge variant={v.input === "COHORT" ? "info" : "secondary"}>{VARIABLE_INPUT_LABELS[v.input]}</Badge>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-label={`${label} 빼기`}
          className="px-2"
          onClick={onRemove}
        >
          <X />
        </Button>
      </div>
      <div className="grid grid-cols-2 gap-x-4 gap-y-3">
        <PanelRow label="이름" htmlFor={`${id}-name`}>
          <Input
            id={`${id}-name`}
            value={v.name}
            maxLength={20}
            placeholder="예: 설문 링크"
            aria-invalid={touched && !v.name.trim()}
            onChange={(e) => set({ name: e.target.value.replace(/[{}:+\-@#]/g, "") })}
            className="font-normal"
          />
        </PanelRow>
        <PanelRow label="유형" htmlFor={`${id}-type`}>
          <Select
            value={v.type}
            onValueChange={(t) =>
              set({ type: t as VariableType, default: "", options: t === "SELECT" ? v.options : [] })
            }
          >
            <SelectTrigger id={`${id}-type`} className="font-normal">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {VARIABLE_TYPE_ORDER.map((t) => (
                <SelectItem key={t} value={t}>
                  {VARIABLE_TYPE_LABELS[t]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </PanelRow>
        <PanelRow label="입력" help="작업 공통은 작업에 한 번, 대상 기수별은 작업의 기수마다 값을 넣어요.">
          <Segmented<VariableInput>
            label={`${label} 입력 방식`}
            value={v.input}
            onChange={(input) => set({ input })}
            options={(["TASK", "COHORT"] as const).map((x) => ({ value: x, label: VARIABLE_INPUT_LABELS[x] }))}
          />
        </PanelRow>
        <PanelRow label="기본값" htmlFor={`${id}-default`} help="비워 두면 작업을 만들 때 꼭 입력해요.">
          <DefaultInput id={`${id}-default`} draft={v} onChange={(value) => set({ default: value })} />
        </PanelRow>
      </div>
      {v.type === "SELECT" ? (
        <PanelRow label="선택지" htmlFor={`${id}-option`} top>
          <div className="flex flex-col gap-2">
            {v.options.length ? (
              <ul aria-label={`${label} 선택지`} className="flex flex-wrap gap-1.5">
                {v.options.map((o) => (
                  <li
                    key={o}
                    className="flex items-center gap-1 rounded-md bg-card py-0.5 pr-1 pl-2 text-caption text-foreground ring-1 ring-border ring-inset"
                  >
                    {o}
                    <button
                      type="button"
                      aria-label={`${o} 빼기`}
                      onClick={() =>
                        set({ options: v.options.filter((x) => x !== o), default: v.default === o ? "" : v.default })
                      }
                      className="rounded p-0.5 text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      <X aria-hidden className="size-3" />
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
            <div className="flex gap-2">
              <Input
                id={`${id}-option`}
                value={option}
                maxLength={50}
                placeholder="선택지를 입력하고 Enter"
                onChange={(e) => setOption(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    addOption();
                  }
                }}
                className="font-normal"
              />
              <Button type="button" variant="outline" onClick={addOption} disabled={!option.trim()}>
                추가
              </Button>
            </div>
          </div>
        </PanelRow>
      ) : null}
      <PanelRow label="설명" htmlFor={`${id}-description`}>
        <Input
          id={`${id}-description`}
          value={v.description}
          maxLength={100}
          placeholder="작업을 만들 때 입력란 아래에 보여요"
          onChange={(e) => set({ description: e.target.value })}
          className="font-normal"
        />
      </PanelRow>
    </div>
  );
}

function DefaultInput({
  id,
  draft: v,
  onChange,
}: {
  id: string;
  draft: VariableDraft;
  onChange: (value: string) => void;
}) {
  if (v.type === "SELECT") {
    return (
      <Select value={v.default || NONE} onValueChange={(x) => onChange(x === NONE ? "" : x)}>
        <SelectTrigger id={id} className="font-normal">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={NONE}>없음</SelectItem>
          {v.options.map((o) => (
            <SelectItem key={o} value={o}>
              {o}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    );
  }
  return (
    <Input
      id={id}
      type={v.type === "DATE" ? "date" : v.type === "URL" ? "url" : "text"}
      inputMode={v.type === "NUMBER" ? "numeric" : undefined}
      value={v.default}
      maxLength={500}
      placeholder={v.type === "URL" ? "https://" : v.type === "NUMBER" ? "숫자" : "없음"}
      onChange={(e) => onChange(e.target.value)}
      className="font-normal"
    />
  );
}

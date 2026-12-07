import { Pencil, Plus, Trash2 } from "lucide-react";
import { useId, useRef, useState, type ReactNode } from "react";

import { PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { HelpTip } from "@/components/ui/help-tip";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";

import {
  ITEM_NAME_LIMIT,
  MAX_REPEAT,
  MAX_VARIABLES,
  REPEAT_LABEL_LIMIT,
  SYSTEM_VARIABLES,
  VALUE_LIMIT,
  VARIABLE_NAME_LIMIT,
} from "../guild-template-draft";
import {
  exampleNames,
  renameVariable,
  repeatSummary,
  repeatSetProblems,
  setItemRepeat,
  updateRepeatSet,
  variableNameProblem,
  useTemplateEditing,
  type ExampleSystem,
} from "../guild-template-wizard";
import {
  repeatSetsOf,
  repeatVariable,
  type GuildTemplateContent,
  type ItemRepeats,
  type TemplateRepeatSet,
} from "../guild-templates";

/**
 * 서버 템플릿 편집의 공용 칸 (F132·F137·F138): 위저드 단계들이 함께 쓴다.
 * 구성·예시 값은 위저드가 컨텍스트로 내려 주고, 이름 칸은 [+ 값 넣기] 창에서 사용자 변수를 만들거나 고친다.
 */
/** 카드 목록 맨 위 점선 추가 카드 (F86) */
export function AddCard({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex h-11 w-full items-center justify-center gap-1.5 rounded-xl border border-dashed border-primary/40 bg-sidebar-accent/40 text-body text-primary-text outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring"
    >
      <Plus aria-hidden className="size-4" />
      {label}
    </button>
  );
}

const SYSTEM_HELP = "적용하는 기수의 값으로 바뀌어요 (시스템 변수).";
const VARIABLE_HELP = "템플릿을 적용할 때 운영진이 값을 입력해요 (사용자 변수). 기본값이 있으면 그대로 써도 돼요.";
const REPEAT_HELP = "역할·카테고리·채널을 반복해서 만들 때 하나씩 바뀌는 값이에요 (반복 생성 변수).";

/**
 * 이름 칸 (F137·F138): 글자 칸 + [+ 값 넣기] + 칸 바로 아래 예시 결과 줄.
 * 값은 커서 자리에 `{이름}`으로 넣는다.
 */
export function NameField({
  id,
  label,
  value,
  onChange,
  repeats,
  placeholder,
  multiline = false,
  limit = ITEM_NAME_LIMIT,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (next: string) => void;
  /** 이 항목(또는 상위 카테고리)에 건 여러 개 만들기 */
  repeats: ItemRepeats | null | undefined;
  placeholder?: string;
  /** 여러 줄 칸 (채널 주제) */
  multiline?: boolean;
  limit?: number;
}) {
  const { content, system } = useTemplateEditing();
  const inputRef = useRef<HTMLInputElement>(null);
  const areaRef = useRef<HTMLTextAreaElement>(null);
  // 창을 열면 칸의 커서가 사라지므로 마지막 자리를 기억해 둔다
  const cursor = useRef<[number, number] | null>(null);
  const [picking, setPicking] = useState(false);
  const remember = (el: HTMLInputElement | HTMLTextAreaElement) => {
    cursor.current = [el.selectionStart ?? el.value.length, el.selectionEnd ?? el.value.length];
  };
  const insert = (text: string) => {
    const [start, end] = cursor.current ?? [value.length, value.length];
    const next = (value.slice(0, start) + text + value.slice(end)).slice(0, limit);
    const at = Math.min(start + text.length, next.length);
    cursor.current = [at, at];
    onChange(next);
    setPicking(false);
    requestAnimationFrame(() => {
      const el = multiline ? areaRef.current : inputRef.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(at, at);
    });
  };
  const example = value.trim() ? exampleNames(value, content, repeats, system) : null;
  const common = {
    id,
    value,
    maxLength: limit,
    placeholder,
    onSelect: (e: { currentTarget: HTMLInputElement | HTMLTextAreaElement }) => remember(e.currentTarget),
  };
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-start gap-2">
        {multiline ? (
          <Textarea
            ref={areaRef}
            {...common}
            rows={2}
            onChange={(e) => {
              remember(e.currentTarget);
              onChange(e.target.value);
            }}
            className="font-normal"
          />
        ) : (
          <Input
            ref={inputRef}
            {...common}
            onChange={(e) => {
              remember(e.currentTarget);
              onChange(e.target.value);
            }}
          />
        )}
        <Button
          type="button"
          variant="outline"
          className="shrink-0"
          aria-label={`${label}에 값 넣기`}
          onClick={() => setPicking(true)}
        >
          <Plus />값 넣기
        </Button>
      </div>
      {example ? (
        <p aria-label={`${label} 예시`} className="text-caption text-muted-foreground">
          {`예: ${example.names.join(", ")}${example.total > example.names.length ? ` … 총 ${example.total}개` : ""}`}
        </p>
      ) : null}
      {picking ? <ValuePicker repeats={repeats} onInsert={insert} onClose={() => setPicking(false)} /> : null}
    </div>
  );
}

type PickerMode =
  | { kind: "list" }
  | { kind: "new-variable" }
  | { kind: "edit-variable"; name: string }
  | { kind: "edit-set"; key: string };

/**
 * [+ 값 넣기] 창 (F137·F138): 기수 정보(시스템 변수) · 적용할 때 물어볼 값(사용자 변수) ·
 * 여러 개 만들기 값을 설명과 함께 고른다. 사용자 변수는 여기서 새로 만들거나 고친다.
 */
function ValuePicker({
  repeats,
  onInsert,
  onClose,
}: {
  repeats: ItemRepeats | null | undefined;
  onInsert: (text: string) => void;
  onClose: () => void;
}) {
  const { content, setContent, system } = useTemplateEditing();
  const [mode, setMode] = useState<PickerMode>({ kind: "list" });
  const variables = content.variables ?? [];
  const sets = repeatSetsOf(content, repeats);
  const back = () => setMode({ kind: "list" });

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="flex max-h-[85vh] max-w-130 flex-col gap-4 overflow-y-auto p-6">
        <DialogTitle className="text-h2 text-foreground">값 넣기</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          고른 값은 적용할 때 실제 값으로 바뀌어요.
        </DialogDescription>
        {mode.kind === "new-variable" ? (
          <VariableForm
            submitLabel="만들고 넣기"
            onCancel={back}
            onSubmit={(name, value) => {
              // 이름 칸을 먼저 고치고(그 항목의 구성 변경), 그 위에 물어볼 값을 더한다
              onInsert(`{${name}}`);
              setContent((c) => ({ ...c, variables: [...(c.variables ?? []), { name, default: value }] }));
            }}
          />
        ) : mode.kind === "edit-variable" ? (
          <VariableForm
            submitLabel="저장"
            initial={variables.find((v) => v.name === mode.name)}
            onCancel={back}
            onSubmit={(name, value) => {
              const renamed = renameVariable(content, mode.name, name);
              setContent({
                ...renamed,
                variables: (renamed.variables ?? []).map((v) => (v.name === name ? { name, default: value } : v)),
              });
              back();
            }}
          />
        ) : mode.kind === "edit-set" ? (
          <RepeatSetForm
            initial={(content.repeat_sets ?? []).find((s) => s.key === mode.key)!}
            submitLabel="저장"
            onCancel={back}
            onSubmit={(set) => {
              setContent(updateRepeatSet(content, set));
              back();
            }}
          />
        ) : (
          <>
            <PickerGroup title="시스템 변수" help={SYSTEM_HELP}>
              {SYSTEM_VARIABLES.map((name) => (
                <PickerRow
                  key={name}
                  name={name}
                  detail={`예: ${system[name as keyof ExampleSystem]}`}
                  onInsert={() => onInsert(`{${name}}`)}
                />
              ))}
            </PickerGroup>
            <PickerGroup title="적용할 때 물어볼 값" help={VARIABLE_HELP}>
              {variables.map((v) => (
                <PickerRow
                  key={v.name}
                  name={v.name}
                  detail={v.default ? `기본값 ${v.default}` : "기본값 없음 · 적용할 때 꼭 입력"}
                  onInsert={() => onInsert(`{${v.name}}`)}
                  onEdit={() => setMode({ kind: "edit-variable", name: v.name })}
                />
              ))}
              {variables.length < MAX_VARIABLES ? (
                <li>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="text-primary-text"
                    onClick={() => setMode({ kind: "new-variable" })}
                  >
                    <Plus />
                    새로 만들기
                  </Button>
                </li>
              ) : null}
            </PickerGroup>
            {sets.length ? (
              <PickerGroup title="반복 생성 변수" help={REPEAT_HELP}>
                {sets.map((s) => (
                  <PickerRow
                    key={s.key}
                    name={repeatVariable(s)}
                    detail={repeatSummary(s)}
                    onInsert={() => onInsert(`{${repeatVariable(s)}}`)}
                    onEdit={() => setMode({ kind: "edit-set", key: s.key })}
                  />
                ))}
              </PickerGroup>
            ) : null}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function PickerGroup({ title, help, children }: { title: string; help: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-1.5">
      <h3 className="flex items-center gap-1 text-body-strong text-foreground">
        {title}
        <HelpTip label={title}>{help}</HelpTip>
      </h3>
      <ul className="flex flex-col gap-1">{children}</ul>
    </section>
  );
}

function PickerRow({
  name,
  detail,
  onInsert,
  onEdit,
}: {
  name: string;
  detail: string;
  onInsert: () => void;
  onEdit?: () => void;
}) {
  return (
    <li className="flex items-center gap-1">
      <button
        type="button"
        aria-label={`{${name}} 넣기`}
        onClick={onInsert}
        className="flex min-w-0 flex-1 items-center gap-3 rounded-lg border border-border bg-card px-3 py-2 text-left outline-none transition-colors hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring"
      >
        <span className="shrink-0 rounded-full bg-sidebar-accent px-2 py-0.5 text-caption text-sidebar-accent-foreground">
          {name}
        </span>
        <span className="min-w-0 truncate text-caption text-muted-foreground">{detail}</span>
      </button>
      {onEdit ? (
        <Button type="button" variant="ghost" size="sm" className="px-2" aria-label={`${name} 고치기`} onClick={onEdit}>
          <Pencil />
        </Button>
      ) : null}
    </li>
  );
}

function FormProblems({ problems }: { problems: string[] }) {
  return problems.length ? (
    <Alert
      variant="error"
      title={problems[0] ?? ""}
      {...(problems.length > 1 ? { description: problems.slice(1).join(" ") } : {})}
    />
  ) : null;
}

/** 사용자 변수 새로 만들기·고치기 (이름 · 기본값) */
function VariableForm({
  initial,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  initial?: { name: string; default?: string | null } | undefined;
  submitLabel: string;
  onSubmit: (name: string, value: string | null) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const { content } = useTemplateEditing();
  const [name, setName] = useState(initial?.name ?? "");
  const [value, setValue] = useState(initial?.default ?? "");
  const [problem, setProblem] = useState<string | null>(null);
  const submit = () => {
    const found = variableNameProblem(content, name, initial?.name);
    if (found) {
      setProblem(found);
      return;
    }
    onSubmit(name.trim(), value.trim() || null);
  };
  return (
    <section aria-label={initial ? "물어볼 값 고치기" : "물어볼 값 새로 만들기"} className="flex flex-col gap-3">
      <p className="text-caption text-muted-foreground">{VARIABLE_HELP}</p>
      <label htmlFor={`${id}-name`} className="text-body text-muted-foreground">
        이름
      </label>
      <Input
        id={`${id}-name`}
        value={name}
        maxLength={VARIABLE_NAME_LIMIT}
        placeholder="예: 트랙"
        onChange={(e) => setName(e.target.value)}
      />
      <label htmlFor={`${id}-value`} className="text-body text-muted-foreground">
        기본값
      </label>
      <Input
        id={`${id}-value`}
        value={value}
        maxLength={VALUE_LIMIT}
        placeholder="없으면 적용할 때 꼭 입력해요"
        onChange={(e) => setValue(e.target.value)}
      />
      <FormProblems problems={problem ? [problem] : []} />
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onCancel}>
          취소
        </Button>
        <Button type="button" onClick={submit}>
          {submitLabel}
        </Button>
      </div>
    </section>
  );
}

/** 반복 생성 변수 새로 만들기·고치기 (G31·F142): 이름 + 숫자 범위 기본 시작 ~ 끝 또는 값 줄 목록 */
export function RepeatSetForm({
  initial,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  initial: TemplateRepeatSet;
  submitLabel: string;
  onSubmit: (set: TemplateRepeatSet) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const { content } = useTemplateEditing();
  const [set, setSet] = useState<TemplateRepeatSet>({
    ...initial,
    default_values: initial.kind === "LIST" ? [...(initial.default_values ?? [""])] : [],
  });
  const [problems, setProblems] = useState<string[]>([]);
  const values = set.default_values ?? [];
  const setValues = (next: string[]) => setSet({ ...set, default_values: next });
  const range = set.kind === "RANGE";
  const submit = () => {
    const next = { ...set, label: set.label.trim(), default_values: values.map((v) => v.trim()) };
    const found = repeatSetProblems(content, next);
    if (found.length) {
      setProblems(found);
      return;
    }
    onSubmit(next);
  };
  const number = (v: string) => (v === "" ? Number.NaN : Number(v));
  return (
    <section aria-label={`${range ? "숫자 범위" : "값 목록"} 반복 생성 변수`} className="flex flex-col gap-3">
      <p className="text-caption text-muted-foreground">
        {range
          ? "번호마다 하나씩 만들어요. 이름에는 {이름 번호}로 넣어요. 적용할 때 범위를 바꿀 수 있어요."
          : "값마다 하나씩 만들어요. 이름에는 {이름}으로 넣어요. 적용할 때 값을 바꿀 수 있어요."}
      </p>
      <label htmlFor={`${id}-label`} className="text-body text-muted-foreground">
        이름
      </label>
      <Input
        id={`${id}-label`}
        value={set.label}
        maxLength={REPEAT_LABEL_LIMIT}
        placeholder={range ? "예: 팀" : "예: 트랙"}
        onChange={(e) => setSet({ ...set, label: e.target.value })}
      />
      {set.label.trim() ? (
        <p className="text-caption text-muted-foreground">{`이름에 넣는 값: {${repeatVariable(set)}}`}</p>
      ) : null}
      {range ? (
        <div className="flex items-center gap-2">
          <Input
            type="number"
            aria-label="기본 시작 번호"
            min={1}
            max={999}
            value={Number.isNaN(set.default_start) ? "" : set.default_start}
            onChange={(e) => setSet({ ...set, default_start: number(e.target.value) })}
            className="w-24"
          />
          <span className="text-body text-muted-foreground">~</span>
          <Input
            type="number"
            aria-label="기본 끝 번호"
            min={1}
            max={999}
            value={Number.isNaN(set.default_end) ? "" : set.default_end}
            onChange={(e) => setSet({ ...set, default_end: number(e.target.value) })}
            className="w-24"
          />
          <span className="text-caption text-muted-foreground">{`최대 ${MAX_REPEAT}개`}</span>
        </div>
      ) : (
        <ul aria-label="기본 값" className="flex flex-col gap-1.5">
          {values.map((v, i) => (
            <li key={i} className="flex items-center gap-1.5">
              <Input
                aria-label={`${i + 1}번째 값`}
                value={v}
                maxLength={VALUE_LIMIT}
                onChange={(e) => setValues(values.map((x, j) => (j === i ? e.target.value : x)))}
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="px-2"
                aria-label={`${i + 1}번째 값 빼기`}
                disabled={values.length <= 1}
                onClick={() => setValues(values.filter((_, j) => j !== i))}
              >
                <Trash2 />
              </Button>
            </li>
          ))}
          {values.length < MAX_REPEAT ? (
            <li>
              <Button type="button" variant="ghost" size="sm" onClick={() => setValues([...values, ""])}>
                <Plus />값 추가
              </Button>
            </li>
          ) : null}
        </ul>
      )}
      <FormProblems problems={problems} />
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onCancel}>
          취소
        </Button>
        <Button type="button" onClick={submit}>
          {submitLabel}
        </Button>
      </div>
    </section>
  );
}

const NONE = "none";
const NEW = "new";
const KIND_LABELS = { RANGE: "숫자 범위", LIST: "값 목록" } as const;

function newRepeatSet(content: GuildTemplateContent, kind: "RANGE" | "LIST"): TemplateRepeatSet {
  const used = new Set((content.repeat_sets ?? []).map((s) => s.key));
  let n = 1;
  while (used.has(`repeat_${n}`)) n++;
  return {
    key: `repeat_${n}`,
    label: "",
    kind,
    default_start: 1,
    default_end: kind === "RANGE" ? 3 : 1,
    default_values: kind === "LIST" ? [""] : [],
  };
}

type CountMode = "one" | "many";
const COUNT_OPTIONS: { value: CountMode; label: string }[] = [
  { value: "one", label: "하나만" },
  { value: "many", label: "여러 개" },
];

/**
 * 항목의 '만드는 개수' (F142 ①, F138): 맨 위에서 [하나만 | 여러 개]를 먼저 고른다.
 * 여러 개면 반복 기준(숫자 범위 · 값 목록, 줄마다 없음 · 만든 것 · [+ 새로 만들기])이 먼저 나오고,
 * 기준을 하나 이상 고르면 `children`(이름·나머지 칸)이 나타난다. 하나만이면 바로 `children`.
 * 이름이 비어 있고 여러 개로 만들지 않은 항목(새 항목)은 아직 고르지 않은 상태로 시작한다.
 */
export function ItemRepeatField<T extends ItemRepeats & { name: string }>({
  label,
  item,
  onChange,
  clearWarning,
  hint,
  children,
}: {
  /** 접근성 이름 앞부분 (예: '역할') */
  label: string;
  item: T;
  /** 바뀐 항목과 그 항목을 넣을 구성 (새 반복 생성 변수를 만들었으면 그것이 들어 있다) */
  onChange: (next: T, base: GuildTemplateContent) => void;
  /** 여러 개를 하나만으로 바꿀 때 먼저 물어볼 말 (전용 역할이 있을 때, F139) */
  clearWarning?: string | undefined;
  /** 고르기 아래 안내 */
  hint?: ReactNode;
  /** 개수를 정한 뒤 나오는 칸들 */
  children: ReactNode;
}) {
  const { content } = useTemplateEditing();
  const repeated = !!(item.range_repeat || item.list_repeat);
  const [mode, setMode] = useState<CountMode | null>(repeated ? "many" : item.name.trim() ? "one" : null);
  const [creating, setCreating] = useState<TemplateRepeatSet | null>(null);
  const [clearing, setClearing] = useState<T | null>(null);
  const change = (next: T, base: GuildTemplateContent) => {
    const cleared = repeated && !next.range_repeat && !next.list_repeat;
    if (cleared && clearWarning) setClearing(next);
    else onChange(next, base);
  };
  const pick = (kind: "RANGE" | "LIST", key: string | null, base = content) =>
    change(setItemRepeat(base, item, kind, key), base);
  const choose = (next: CountMode) => {
    if (next === "one" && repeated) {
      const cleared = setItemRepeat(content, setItemRepeat(content, item, "RANGE", null), "LIST", null);
      if (clearWarning) {
        setClearing(cleared);
        return;
      }
      onChange(cleared, content);
    }
    setMode(next);
  };
  const ready = mode === "one" || (mode === "many" && repeated);
  return (
    <>
      <PanelSection
        title="만드는 개수"
        actions={
          <HelpTip label="만드는 개수">
            {
              "하나만 만들지, 반복 생성 변수로 여러 개 만들지 골라요. 숫자 범위(1~5팀)는 번호마다, 값 목록(웹·AI)은 값마다 하나씩 만들고 둘 다 고르면 조합만큼 만들어요."
            }
          </HelpTip>
        }
      >
        {hint ? <p className="text-caption text-muted-foreground">{hint}</p> : null}
        <Segmented<CountMode | "">
          label={`${label} 만드는 개수`}
          value={mode ?? ""}
          onChange={(v) => (v ? choose(v) : undefined)}
          options={COUNT_OPTIONS}
          className="w-64"
        />
        {mode === null ? (
          <p className="text-body text-muted-foreground">먼저 하나만 만들지, 여러 개 만들지 골라요.</p>
        ) : null}
        {mode === "many" ? (
          <div className="flex flex-col gap-2 rounded-lg border border-border bg-muted/40 p-3">
            <p className="text-caption text-muted-foreground">
              {repeated
                ? "반복 기준이 되는 반복 생성 변수예요."
                : "반복 기준이 될 반복 생성 변수를 골라요. 고르면 이름과 나머지 칸이 나와요."}
            </p>
            {(["RANGE", "LIST"] as const).map((kind) => {
              const field = kind === "RANGE" ? "range_repeat" : "list_repeat";
              const options = (content.repeat_sets ?? []).filter((s) => s.kind === kind);
              return (
                <div key={kind} className="grid grid-cols-[72px_minmax(0,1fr)] items-center gap-3">
                  <span className="text-body text-muted-foreground">{KIND_LABELS[kind]}</span>
                  <Select
                    value={item[field] ?? NONE}
                    onValueChange={(v) => {
                      // 폼 안의 Select는 값이 바뀔 때 숨은 select가 빈 값을 다시 알릴 수 있어 아는 값만 받는다
                      if (v === (item[field] ?? NONE)) return;
                      if (v === NEW) setCreating(newRepeatSet(content, kind));
                      else if (v === NONE) pick(kind, null);
                      else if (options.some((s) => s.key === v)) pick(kind, v);
                    }}
                  >
                    <SelectTrigger aria-label={KIND_LABELS[kind]} className="w-72">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value={NONE}>없음</SelectItem>
                      {options.map((s) => (
                        <SelectItem key={s.key} value={s.key}>
                          {`${s.label} · ${repeatSummary(s)}`}
                        </SelectItem>
                      ))}
                      <SelectItem value={NEW}>+ 새로 만들기</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
              );
            })}
            {item.range_repeat && item.list_repeat ? (
              <p className="text-caption text-muted-foreground">값 목록 × 숫자 범위 조합만큼 만들어요.</p>
            ) : null}
          </div>
        ) : null}
      </PanelSection>
      {ready ? children : null}
      {creating ? (
        <Dialog open onOpenChange={(o) => (o ? undefined : setCreating(null))}>
          <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
            <DialogTitle className="text-h2 text-foreground">{`반복 생성 변수 만들기 · ${KIND_LABELS[creating.kind]}`}</DialogTitle>
            <DialogDescription className="sr-only">새 반복 생성 변수</DialogDescription>
            <RepeatSetForm
              initial={creating}
              submitLabel="만들기"
              onCancel={() => setCreating(null)}
              onSubmit={(set) => {
                const base = updateRepeatSet(content, set);
                pick(set.kind, set.key, base);
                setCreating(null);
              }}
            />
          </DialogContent>
        </Dialog>
      ) : null}
      {clearing ? (
        <Dialog open onOpenChange={(o) => (o ? undefined : setClearing(null))}>
          <DialogContent className="flex max-w-110 flex-col gap-4 p-6">
            <DialogTitle className="text-h2 text-foreground">하나만 만들까요?</DialogTitle>
            <DialogDescription className="text-body text-muted-foreground">{clearWarning}</DialogDescription>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setClearing(null)}>
                취소
              </Button>
              <Button
                type="button"
                variant="destructive"
                onClick={() => {
                  setMode("one");
                  onChange(clearing, content);
                  setClearing(null);
                }}
              >
                하나만으로 바꾸기
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </>
  );
}

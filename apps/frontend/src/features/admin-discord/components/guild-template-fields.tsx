import { Pencil, Plus } from "lucide-react";
import { useId, useRef, useState, type ComponentProps, type ReactNode } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { HelpTip } from "@/components/ui/help-tip";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

import {
  ITEM_NAME_LIMIT,
  MAX_VARIABLES,
  SYSTEM_VARIABLES,
  VALUE_LIMIT,
  VARIABLE_NAME_LIMIT,
} from "../guild-template-draft";
import {
  exampleNames,
  renameVariable,
  variableNameProblem,
  useTemplateEditing,
  type ExampleSystem,
} from "../guild-template-wizard";
import { groupVariable } from "../guild-templates";

/**
 * 서버 템플릿 편집의 공용 칸 (F132·F137·F138): 위저드 단계들이 함께 쓴다.
 * 구성·예시 값은 위저드가 컨텍스트로 내려 주고, 이름 칸은 [+ 값 넣기] 창에서 사용자 변수를 만들거나 고친다.
 */
/** 카드 목록 맨 위 점선 추가 카드 (F86) */
export function AddCard({ label, ...props }: { label: string } & Omit<ComponentProps<"button">, "children">) {
  return (
    <button
      type="button"
      {...props}
      className="flex h-11 w-full items-center justify-center gap-1.5 rounded-xl border border-dashed border-primary/40 bg-sidebar-accent/40 text-body text-primary-text outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring"
    >
      <Plus aria-hidden className="size-4" />
      {label}
    </button>
  );
}

const SYSTEM_HELP = "적용하는 기수의 값으로 바뀌어요 (시스템 변수).";
const VARIABLE_HELP = "템플릿을 적용할 때 운영진이 값을 입력해요 (사용자 변수). 기본값이 있으면 그대로 써도 돼요.";
const GROUP_HELP = "그룹마다 만드는 항목에서 그 그룹의 이름으로 바뀌어요 (그룹 변수).";

/**
 * 이름 칸 (F137·F138): 글자 칸 + [+ 값 넣기] + 칸 바로 아래 예시 결과 줄.
 * 값은 커서 자리에 `{이름}`으로 넣는다.
 */
export function NameField({
  id,
  label,
  value,
  onChange,
  perGroup = false,
  placeholder,
  multiline = false,
  limit = ITEM_NAME_LIMIT,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (next: string) => void;
  /** 그룹마다 만드는 항목(또는 그 카테고리 안 채널)이면 그룹 변수를 쓸 수 있다 (G36) */
  perGroup?: boolean;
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
  const example = value.trim() ? exampleNames(value, content, perGroup, system) : null;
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
      {picking ? <ValuePicker perGroup={perGroup} onInsert={insert} onClose={() => setPicking(false)} /> : null}
    </div>
  );
}

type PickerMode = { kind: "list" } | { kind: "new-variable" } | { kind: "edit-variable"; name: string };

/**
 * [+ 값 넣기] 창 (F137·F138): 기수 정보(시스템 변수) · 적용할 때 물어볼 값(사용자 변수) ·
 * 그룹 변수를 설명과 함께 고른다. 사용자 변수는 여기서 새로 만들거나 고친다.
 */
function ValuePicker({
  perGroup,
  onInsert,
  onClose,
}: {
  perGroup: boolean;
  onInsert: (text: string) => void;
  onClose: () => void;
}) {
  const { content, setContent, system } = useTemplateEditing();
  const [mode, setMode] = useState<PickerMode>({ kind: "list" });
  const variables = content.variables ?? [];
  const group = perGroup ? groupVariable(content) : null;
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
            {group ? (
              <PickerGroup title="그룹 변수" help={GROUP_HELP}>
                <PickerRow
                  name={group}
                  detail={`예: ${(content.group?.example_values ?? []).slice(0, 3).join(", ") || "적용할 때 입력"}`}
                  onInsert={() => onInsert(`{${group}}`)}
                />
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

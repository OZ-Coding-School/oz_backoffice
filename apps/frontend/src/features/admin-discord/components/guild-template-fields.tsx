import { Plus, X } from "lucide-react";
import { useId, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";

import {
  INPUT_OPTIONS,
  ITEM_NAME_LIMIT,
  MAX_REPEAT,
  MAX_REPEAT_SETS,
  MAX_REPEAT_VARIABLES,
  newKey,
  REPEAT_LABEL_LIMIT,
  RESERVED_NAMES,
  VARIABLE_NAME_LIMIT,
  variableNames,
} from "../guild-template-draft";
import type { GuildTemplateContent, TemplateRepeatSet } from "../guild-templates";

/** 서버 템플릿 편집기의 공용 칸 (F132): 정보·역할·채널 탭이 함께 쓴다 */

const NEW_SET = "__new";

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

/**
 * 이름 칸 + 아래 변수 넣기 칩. 칩을 누르면 커서 자리에 `{변수}`를 넣는다.
 * 쓸 수 있는 변수는 시스템·사용자 변수, 반복 항목이면 {번호}와 그 기준 변수.
 */
export function NameField({
  id,
  label,
  value,
  onChange,
  content,
  repeatKey,
  placeholder,
  multiline = false,
  limit = ITEM_NAME_LIMIT,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (next: string) => void;
  content: GuildTemplateContent;
  repeatKey: string | null | undefined;
  placeholder?: string;
  /** 여러 줄 칸 (채널 주제) */
  multiline?: boolean;
  limit?: number;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const areaRef = useRef<HTMLTextAreaElement>(null);
  /** 커서 자리에 `{변수}`를 넣는다 (본문 편집기와 같은 방식) */
  const insert = (text: string) => {
    const el = multiline ? areaRef.current : inputRef.current;
    const start = el?.selectionStart ?? value.length;
    const end = el?.selectionEnd ?? value.length;
    const next = (value.slice(0, start) + text + value.slice(end)).slice(0, limit);
    const at = Math.min(start + text.length, next.length);
    onChange(next);
    requestAnimationFrame(() => {
      if (!el) return;
      el.focus();
      el.setSelectionRange(at, at);
    });
  };
  return (
    <div className="flex flex-col gap-2">
      {multiline ? (
        <Textarea
          ref={areaRef}
          id={id}
          value={value}
          maxLength={limit}
          rows={2}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          className="font-normal"
        />
      ) : (
        <Input
          ref={inputRef}
          id={id}
          value={value}
          maxLength={limit}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      <div role="group" aria-label={`${label}에 변수 넣기`} className="flex flex-wrap items-center gap-1.5">
        <span className="text-caption text-muted-foreground">변수 넣기</span>
        {variableNames(content, repeatKey).map((v) => (
          <button
            key={v}
            type="button"
            onClick={() => insert(`{${v}}`)}
            className="rounded-full bg-sidebar-accent px-2 py-0.5 text-caption text-sidebar-accent-foreground outline-none hover:bg-sidebar-accent/70 focus-visible:ring-2 focus-visible:ring-ring"
          >
            {`+ {${v}}`}
          </button>
        ))}
      </div>
    </div>
  );
}

/**
 * '반복으로 만들기' 스위치 + 반복 기준 고르기. 목록 끝의 '새 반복 기준 만들기'는 그 자리에서 만들어 바로 고른다(F132).
 * 새 반복 기준은 구성에 함께 들어가야 하므로 `onCreate`로 구성 전체를 바꾼다.
 */
export function RepeatField({
  content,
  value,
  onChange,
  onCreate,
  hint,
}: {
  content: GuildTemplateContent;
  value: string | null | undefined;
  onChange: (key: string | null) => void;
  /** 새 반복 기준을 구성에 넣고 이 항목이 고르게 한다 */
  onCreate: (set: TemplateRepeatSet) => void;
  hint: string;
}) {
  const id = useId();
  const sets = content.repeat_sets ?? [];
  // 스위치만 켜고 기준을 아직 고르지 않은 상태도 보여 준다
  const [pending, setPending] = useState(false);
  const [creating, setCreating] = useState(false);
  const on = !!value || pending;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-2.5">
        <Switch
          id={`${id}-on`}
          checked={on}
          onCheckedChange={(v) => {
            setPending(v);
            if (!v) onChange(null);
            else if (sets.length === 1 && sets[0]) onChange(sets[0].key);
          }}
        />
        <label htmlFor={`${id}-on`} className="text-body text-foreground">
          반복으로 만들기
        </label>
      </div>
      {on ? (
        <div className="flex flex-col gap-1.5">
          <Select value={value ?? ""} onValueChange={(v) => (v === NEW_SET ? setCreating(true) : onChange(v))}>
            <SelectTrigger aria-label="반복 기준" className="w-72">
              <SelectValue placeholder="반복 기준을 고르세요" />
            </SelectTrigger>
            <SelectContent>
              {sets.map((s) => (
                <SelectItem key={s.key} value={s.key}>
                  {`${s.label || "이름 없음"} · ${s.input === "COUNT" ? "개수 반복" : "목록 적용"}`}
                </SelectItem>
              ))}
              {sets.length < MAX_REPEAT_SETS ? <SelectItem value={NEW_SET}>+ 새 반복 기준 만들기</SelectItem> : null}
            </SelectContent>
          </Select>
          <span className="text-caption text-muted-foreground">{hint}</span>
        </div>
      ) : null}
      {creating ? (
        <NewRepeatSetDialog
          content={content}
          onClose={() => setCreating(false)}
          onCreate={(set) => {
            setCreating(false);
            onCreate(set);
          }}
        />
      ) : null}
    </div>
  );
}

/** 그 자리에서 새 반복 기준 만들기 (폼 안 창이라 제출 대신 버튼으로 만든다) */
function NewRepeatSetDialog({
  content,
  onClose,
  onCreate,
}: {
  content: GuildTemplateContent;
  onClose: () => void;
  onCreate: (set: TemplateRepeatSet) => void;
}) {
  const id = useId();
  const [label, setLabel] = useState("");
  const [input, setInput] = useState<"COUNT" | "NAMES">("COUNT");
  const [count, setCount] = useState(1);
  const [variables, setVariables] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const create = () => {
    if (!label.trim()) return setError("반복 기준 이름을 입력하세요.");
    if (input === "NAMES" && variables.length === 0) return setError("목록 적용에는 기준 변수가 하나 이상 필요해요.");
    onCreate({
      key: newKey(
        "repeat",
        (content.repeat_sets ?? []).map((s) => s.key),
      ),
      label: label.trim(),
      input,
      default_count: input === "COUNT" ? count : 1,
      variables: input === "NAMES" ? variables : [],
    });
  };
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">새 반복 기준</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          만들면 이 항목이 바로 이 기준으로 반복해요. 정보 탭의 반복 기준에도 함께 보여요.
        </DialogDescription>
        <label htmlFor={`${id}-label`} className="flex flex-col gap-1.5 text-body text-foreground">
          이름
          <Input
            id={`${id}-label`}
            value={label}
            maxLength={REPEAT_LABEL_LIMIT}
            placeholder="예: 팀"
            onChange={(e) => setLabel(e.target.value)}
          />
        </label>
        <Segmented label="반복 방식" value={input} onChange={setInput} options={INPUT_OPTIONS} className="w-56" />
        {input === "COUNT" ? (
          <label className="flex items-center gap-2 text-body text-muted-foreground">
            기본 개수
            <Input
              type="number"
              min={0}
              max={MAX_REPEAT}
              value={count}
              onChange={(e) => setCount(Math.min(MAX_REPEAT, Math.max(0, Math.trunc(Number(e.target.value)))))}
              className="w-20"
            />
            <span className="text-caption">개 · 적용할 때 바꿀 수 있어요</span>
          </label>
        ) : (
          <RepeatVariables label={label} variables={variables} onChange={setVariables} />
        )}
        {error ? <p className="text-body text-destructive-text">{error}</p> : null}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button type="button" onClick={create}>
            만들기
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** 목록 적용의 기준 변수: 칩 + 입력 (Enter로 추가) */
export function RepeatVariables({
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
  const canAdd =
    !!name && !variables.includes(name) && !RESERVED_NAMES.includes(name) && variables.length < MAX_REPEAT_VARIABLES;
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

import { Plus } from "lucide-react";
import { useRef } from "react";

import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

import { ITEM_NAME_LIMIT, variableNames } from "../guild-template-draft";
import type { GuildTemplateContent, ItemRepeats } from "../guild-templates";

/**
 * 서버 템플릿 편집기의 공용 칸 (F132): 정보·역할·채널 탭이 함께 쓴다.
 * 여러 개 만들기(G31) 편집은 등록·수정 위저드(FD-6d)에서 다시 만든다 — 지금은 이미 건 것만 따른다.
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

/**
 * 이름 칸 + 아래 변수 넣기 칩. 칩을 누르면 커서 자리에 `{변수}`를 넣는다.
 * 쓸 수 있는 변수는 시스템·사용자 변수, 여러 개 만드는 항목이면 그 반복 값.
 */
export function NameField({
  id,
  label,
  value,
  onChange,
  content,
  repeats,
  placeholder,
  multiline = false,
  limit = ITEM_NAME_LIMIT,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (next: string) => void;
  content: GuildTemplateContent;
  /** 이 항목(또는 상위 카테고리)에 건 여러 개 만들기 */
  repeats: ItemRepeats | null | undefined;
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
        {variableNames(content, repeats).map((v) => (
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

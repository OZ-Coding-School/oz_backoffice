import { useQuery } from "@tanstack/react-query";
import { useRef, type ReactNode } from "react";

import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

import {
  messageVariablesQuery,
  VARIABLE_KIND_LABELS,
  type VariableKind,
  type VariableType,
} from "../message-templates";
import { DateVariableChip, MentionChip } from "./body-helpers";

export const BODY_LIMIT = 2000;
const KIND_ORDER: VariableKind[] = ["COHORT", "SEND_TIME", "STAFF"];

/**
 * 메시지 본문 편집기 (FD-3·F124, 템플릿 폼과 봇 작업 위저드 공용):
 * 변수 칩(시스템·사용자) · 날짜 칩 창 · 멘션 칩 창 + 큰 입력칸 + 글자 수.
 * 멘션 칩은 `cohortId`(없으면 `bootcampId`)의 기수 서버에서 역할·채널을 고른다.
 */
export function BodyEditor({
  body,
  onChange,
  userVariables,
  cohortId,
  bootcampId,
  invalid = false,
  rows = 12,
}: {
  body: string;
  onChange: (body: string) => void;
  /** 사용자 변수 (이름 · 유형) */
  userVariables: { name: string; type: VariableType }[];
  cohortId: string | null;
  bootcampId: string | null;
  invalid?: boolean;
  rows?: number;
}) {
  const variablesInfo = useQuery(messageVariablesQuery);
  const ref = useRef<HTMLTextAreaElement>(null);
  const systemVariables = variablesInfo.data?.variables ?? [];
  const users = [...new Map(userVariables.filter((v) => v.name.trim()).map((v) => [v.name.trim(), v.type]))];

  /** 커서 자리에 글자를 넣는다 (변수 칩·날짜 창·멘션 창) */
  const insert = (text: string) => {
    const el = ref.current;
    const start = el?.selectionStart ?? body.length;
    const end = el?.selectionEnd ?? body.length;
    onChange(body.slice(0, start) + text + body.slice(end));
    requestAnimationFrame(() => {
      if (!el) return;
      el.focus();
      el.setSelectionRange(start + text.length, start + text.length);
    });
  };

  return (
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
        {users.length ? (
          <ChipRow label="사용자 변수">
            {users.map(([n, type]) =>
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
            <MentionChip key={kind} kind={kind} cohortId={cohortId} bootcampId={bootcampId} onInsert={insert} />
          ))}
        </ChipRow>
      </div>
      <Textarea
        ref={ref}
        aria-label="본문"
        value={body}
        rows={rows}
        placeholder={"예: {기수 역할} {기수} 여러분, {발송일:M/D(요일)} 주간 설문을 열었어요."}
        aria-invalid={invalid}
        onChange={(e) => onChange(e.target.value)}
        className="font-normal"
      />
      <div className="flex items-start justify-between gap-3">
        <p className="text-caption text-muted-foreground">
          칩을 누르면 커서 자리에 변수가 들어가요. 날짜 칩은 형식·계산·D-day를, 멘션 칩은 서버의 역할·채널을 골라
          넣어요. 중괄호 글자는 {"{{"}·{"}}"}로 써요.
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
  );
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

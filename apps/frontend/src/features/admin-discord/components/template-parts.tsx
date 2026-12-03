import { Badge } from "@/components/ui/badge";

import {
  SCOPE_LABELS,
  SCOPE_VARIANT,
  splitBody,
  VARIABLE_INPUT_LABELS,
  VARIABLE_TYPE_LABELS,
  type TemplateScope,
  type UserVariable,
} from "../message-templates";

/** 범위 배지: 공통 회색 · 과정 보라 · 기수 파랑 */
export function ScopeBadge({ scope }: { scope: TemplateScope }) {
  return <Badge variant={SCOPE_VARIANT[scope]}>{SCOPE_LABELS[scope]}</Badge>;
}

/** 본문 보기: 줄바꿈 그대로, 변수는 보라 칩 */
export function BodyView({ body }: { body: string }) {
  return (
    <div className="rounded-lg border border-border bg-muted/40 px-4 py-3 font-normal break-words whitespace-pre-wrap text-body text-foreground">
      {splitBody(body).map((p, i) =>
        p.variable ? (
          <span
            key={i}
            className="mx-0.5 rounded-md bg-primary/12 px-1.5 py-0.5 text-caption text-primary-text ring-1 ring-primary/25 ring-inset"
          >
            {p.text}
          </span>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </div>
  );
}

/** 사용자 변수 한 줄 (조회) */
export function VariableSummary({ variable: v }: { variable: UserVariable }) {
  const input = v.input ?? "TASK";
  const type = v.type ?? "TEXT";
  return (
    <li aria-label={v.name} className="flex flex-col gap-1.5 rounded-lg border border-border bg-muted/40 p-3">
      <div className="flex items-center gap-2">
        <span className="text-body-strong text-foreground">{`{${v.name}}`}</span>
        <Badge variant="outline">{VARIABLE_TYPE_LABELS[type]}</Badge>
        <Badge variant={input === "COHORT" ? "info" : "secondary"}>{VARIABLE_INPUT_LABELS[input]}</Badge>
      </div>
      {v.description ? <p className="text-caption text-muted-foreground">{v.description}</p> : null}
      <dl className="grid grid-cols-[72px_minmax(0,1fr)] gap-x-3 gap-y-1 text-caption">
        {type === "SELECT" ? (
          <>
            <dt className="text-muted-foreground">선택지</dt>
            <dd className="text-foreground">{(v.options ?? []).join(" · ") || "—"}</dd>
          </>
        ) : null}
        <dt className="text-muted-foreground">기본값</dt>
        <dd className="text-foreground">{v.default ? v.default : "없음 (작업에서 꼭 입력)"}</dd>
      </dl>
    </li>
  );
}

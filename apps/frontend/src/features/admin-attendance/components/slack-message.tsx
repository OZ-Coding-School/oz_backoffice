import type { ReactNode } from "react";

import botAvatar from "@/assets/brand/oz-mark.svg";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import type { SlackNoticePreview } from "../api";

/** 서버가 준 Slack 블록 중 화면에 그리는 것만 (section·actions·context) */
type MrkdwnText = { type?: string; text?: string };
type ButtonElement = { type?: string; text?: MrkdwnText; style?: string; url?: string };
type SlackBlock = {
  type?: string;
  text?: MrkdwnText;
  elements?: (ButtonElement & MrkdwnText)[];
};

/**
 * Slack 메시지 모양 미리보기 (T91 ①): 봇 프로필·이름·[앱] 배지 + 첨부 색 띠 안 블록(T74).
 * 버튼은 모양만 보여 주고 누를 수 없다. 히스토리 패널은 실제로 보낸 메시지를 같은 모양으로 보여 준다(F172).
 */
export function SlackMessage({
  preview,
  mentionNames,
  botName = "OZ 출결봇",
  at,
}: {
  preview: Pick<SlackNoticePreview, "blocks" | "color">;
  mentionNames: Record<string, string>;
  botName?: string;
  /** 보낸 시각 (이름 옆 "오후 4:42") */
  at?: string | null | undefined;
}) {
  const blocks = preview.blocks as SlackBlock[];
  return (
    <article
      aria-label="Slack 메시지 미리보기"
      className="flex gap-3 rounded-xl border border-border bg-card px-4 py-3.5"
    >
      <img src={botAvatar} alt="" className="size-9 shrink-0 rounded-lg" />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex items-center gap-1.5">
          <span className="text-body-strong text-foreground">{botName}</span>
          <span className="rounded-sm bg-muted px-1 text-caption text-muted-foreground">앱</span>
          {at ? <time className="text-caption text-muted-foreground">{formatKst(at, "a h:mm")}</time> : null}
        </div>
        <div className="flex gap-3">
          <span
            aria-hidden
            className="w-1 shrink-0 rounded-full bg-warning"
            // 띠 색은 서버가 정한 Slack 첨부 색 (확인 대기 주황·처리 완료 초록)
            style={preview.color ? { backgroundColor: preview.color } : undefined}
          />
          <div className="flex min-w-0 flex-1 flex-col gap-2 py-0.5">
            {blocks.map((b, i) => (
              <BlockView key={i} block={b} names={mentionNames} />
            ))}
          </div>
        </div>
      </div>
    </article>
  );
}

function BlockView({ block, names }: { block: SlackBlock; names: Record<string, string> }) {
  if (block.type === "section" && block.text?.text)
    return <Mrkdwn text={block.text.text} names={names} className="text-body-sm text-foreground" />;
  if (block.type === "context")
    return (
      <div className="flex flex-col gap-0.5">
        {(block.elements ?? []).map((e, i) =>
          e.text && typeof e.text === "string" ? (
            <Mrkdwn key={i} text={e.text} names={names} className="text-caption text-muted-foreground" />
          ) : null,
        )}
      </div>
    );
  if (block.type === "actions")
    return (
      <div className="flex flex-wrap gap-2 pt-0.5">
        {(block.elements ?? []).map((e, i) => (
          <span
            key={i}
            className={cn(
              "inline-flex h-8 items-center rounded-md border px-3 text-body-sm font-semibold select-none",
              e.style === "primary"
                ? "border-success bg-success text-white"
                : e.style === "danger"
                  ? "border-border bg-card text-destructive-text"
                  : "border-border bg-card text-foreground",
            )}
          >
            {e.text?.text}
          </span>
        ))}
      </div>
    );
  return null;
}

/** Slack mrkdwn 일부: 줄마다 들여쓰기·`•` 글머리, `*굵게*`, `<@멤버>`, `<주소|글자>` */
function Mrkdwn({ text, names, className }: { text: string; names: Record<string, string>; className?: string }) {
  return (
    <div className={cn("flex flex-col break-words", className)}>
      {text.split("\n").map((line, i) => {
        const m = /^( *)(• )?(.*)$/.exec(line);
        const depth = Math.floor((m?.[1]?.length ?? 0) / 2);
        const bullet = !!m?.[2];
        const body = m?.[3] ?? line;
        return (
          <div key={i} className="flex gap-1.5" style={depth ? { paddingLeft: `${depth}rem` } : undefined}>
            {bullet ? <span aria-hidden>•</span> : null}
            <span className="min-w-0 flex-1 whitespace-pre-wrap">{body ? inline(body, names) : <br />}</span>
          </div>
        );
      })}
    </div>
  );
}

const TOKEN = /(\*[^*\n]+\*)|<@([A-Z0-9]+)>|<([^>|]+)\|([^>]+)>/g;

function inline(text: string, names: Record<string, string>): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(TOKEN)) {
    const at = m.index;
    if (at > last) out.push(text.slice(last, at));
    if (m[1]) out.push(<strong key={at}>{m[1].slice(1, -1)}</strong>);
    else if (m[2])
      out.push(
        <span key={at} className="rounded-sm bg-info-subtle px-0.5 text-info-text">
          @{names[m[2]] ?? m[2]}
        </span>,
      );
    else
      out.push(
        <span key={at} className="text-info-text underline-offset-2 hover:underline">
          {m[4]}
        </span>,
      );
    last = at + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

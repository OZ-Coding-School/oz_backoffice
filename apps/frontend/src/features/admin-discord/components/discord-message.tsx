import { Hash } from "lucide-react";
import { useState, type ReactNode } from "react";

import botAvatar from "@/assets/brand/oz-mark.svg";
import { cn } from "@/lib/utils";

import { discordTimestamp } from "../message-templates";
import { parseDiscordMessage, type Block, type Inline } from "../discord-markdown";

/**
 * 디스코드 메시지 모양 미리보기 (FD-3a, G27): 봇 프로필·이름·[앱] 배지·보낸 시각 + 디스코드 마크다운 본문.
 * 색은 디스코드 라이트·다크 그대로(앱 테마를 따른다), 멘션은 디스코드처럼 알약 모양.
 */
export function DiscordMessage({
  body,
  at,
  userNames = {},
  botName = "OZ 봇",
  now,
}: {
  body: string;
  at: Date | string;
  userNames?: Record<string, string>;
  botName?: string;
  now?: Date;
}) {
  const blocks = parseDiscordMessage(body);
  return (
    <article
      aria-label="디스코드 메시지 미리보기"
      className="overflow-hidden rounded-lg border border-discord-divider bg-discord-bg py-4"
    >
      <div className="flex gap-4 px-4 py-0.5 hover:bg-discord-hover">
        <img src={botAvatar} alt="" className="mt-0.5 size-10 shrink-0 rounded-full" />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1">
            <span className="text-discord font-medium text-discord-header">{botName}</span>
            <span className="rounded-sm bg-discord-blurple px-1 text-discord-badge text-white">앱</span>
            <time className="ml-1 text-discord-meta text-discord-muted">{discordTimestamp(at, now)}</time>
          </div>
          <div className="text-discord break-words text-discord-text">
            <Blocks blocks={blocks} userNames={userNames} />
          </div>
        </div>
      </div>
    </article>
  );
}

function Blocks({ blocks, userNames }: { blocks: Block[]; userNames: Record<string, string> }) {
  return (
    <>
      {blocks.map((b, i) => (
        <BlockView key={i} block={b} userNames={userNames} />
      ))}
    </>
  );
}

function BlockView({ block: b, userNames }: { block: Block; userNames: Record<string, string> }) {
  const inl = (c: Inline[]) => <Inlines nodes={c} userNames={userNames} />;
  switch (b.t) {
    case "p":
      // 빈 줄도 디스코드처럼 한 줄 높이를 차지한다
      return <p className="whitespace-pre-wrap">{b.c.length ? inl(b.c) : <br />}</p>;
    case "h": {
      const cls = { 1: "text-discord-h1", 2: "text-discord-h2", 3: "text-discord-h3" }[b.level];
      const Tag = (["h1", "h2", "h3"] as const)[b.level - 1] ?? "h3";
      return <Tag className={cn(cls, "mt-2 mb-1 text-discord-header first:mt-0")}>{inl(b.c)}</Tag>;
    }
    case "sub":
      return <p className="text-discord-sub text-discord-muted">{inl(b.c)}</p>;
    case "quote":
      return (
        <blockquote className="flex">
          <span aria-hidden className="w-1 shrink-0 rounded-sm bg-discord-quote" />
          <div className="min-w-0 flex-1 pl-3">
            <Blocks blocks={b.c} userNames={userNames} />
          </div>
        </blockquote>
      );
    case "codeblock":
      return (
        <pre className="mt-1 max-w-full overflow-x-auto rounded-sm border border-discord-code-border bg-discord-code-bg p-2 font-mono text-discord-code whitespace-pre-wrap text-discord-text">
          <code>{b.v}</code>
        </pre>
      );
    case "list": {
      const items = b.items.map((item, i) => (
        <li key={i} className="mb-1 last:mb-0">
          <Blocks blocks={item} userNames={userNames} />
        </li>
      ));
      return b.ordered ? (
        <ol start={b.start} className="mt-1 ml-4 list-outside list-decimal pl-2">
          {items}
        </ol>
      ) : (
        <ul className="mt-1 ml-4 list-outside list-disc pl-2 [&_ul]:list-[circle]">{items}</ul>
      );
    }
  }
}

function Inlines({ nodes, userNames }: { nodes: Inline[]; userNames: Record<string, string> }) {
  return (
    <>
      {nodes.map((n, i) => (
        <InlineView key={i} node={n} userNames={userNames} />
      ))}
    </>
  );
}

function InlineView({ node: n, userNames }: { node: Inline; userNames: Record<string, string> }) {
  const kids = (c: Inline[]) => <Inlines nodes={c} userNames={userNames} />;
  switch (n.t) {
    case "text":
      return <>{n.v}</>;
    case "br":
      return <br />;
    case "strong":
      return <strong className="font-bold">{kids(n.c)}</strong>;
    case "em":
      return <em className="italic">{kids(n.c)}</em>;
    case "u":
      return <u className="underline">{kids(n.c)}</u>;
    case "s":
      return <s className="line-through">{kids(n.c)}</s>;
    case "spoiler":
      return <Spoiler>{kids(n.c)}</Spoiler>;
    case "code":
      return (
        <code className="rounded-sm border border-discord-code-border bg-discord-code-bg px-1 font-mono text-discord-code">
          {n.v}
        </code>
      );
    case "link":
      return (
        <a href={n.href} target="_blank" rel="noopener noreferrer" className="text-discord-link hover:underline">
          {kids(n.c)}
        </a>
      );
    case "role":
      return <Mention>@{n.name}</Mention>;
    case "channel":
      return (
        <Mention>
          <Hash aria-hidden className="mr-0.5 inline size-4 align-text-bottom" />
          {n.name}
        </Mention>
      );
    case "user":
      return <Mention>@{userNames[n.id] ?? n.id}</Mention>;
    case "everyone":
      return <Mention>{n.v}</Mention>;
  }
}

function Mention({ children }: { children: ReactNode }) {
  return (
    <span className="rounded-sm bg-discord-mention px-0.5 font-medium text-discord-mention-text hover:bg-discord-mention-hover hover:text-white">
      {children}
    </span>
  );
}

/** 스포일러: 처음엔 가려 두고 누르면 보인다 (디스코드와 같다) */
function Spoiler({ children }: { children: ReactNode }) {
  const [shown, setShown] = useState(false);
  if (shown) return <span className="rounded-sm bg-discord-spoiler">{children}</span>;
  return (
    <button
      type="button"
      aria-label="스포일러 보기"
      onClick={() => setShown(true)}
      className="cursor-pointer rounded-sm bg-discord-spoiler-hidden text-transparent [&_*]:text-transparent"
    >
      {children}
    </button>
  );
}

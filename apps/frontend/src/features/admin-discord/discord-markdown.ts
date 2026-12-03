/**
 * 디스코드 메시지 마크다운 해석 (FD-3a 미리보기, decisions G27·F122).
 * 디스코드가 메시지에서 보여 주는 문법만 다룬다: 굵게·기울임·밑줄·취소선·스포일러·인라인 코드·코드 블록,
 * 인용(`>`·`>>>`), 제목(`#`~`###`)·작은 글씨(`-#`), 목록, 링크(`[글자](주소)`·주소), 멘션(역할·채널·사용자·@everyone).
 * 멘션은 백엔드 미리보기 본문의 토큰 그대로 받는다: `<@&role:이름>`·`<#channel:이름>`·`<@디스코드 ID>`.
 */

export type Inline =
  | { t: "text"; v: string }
  | { t: "br" }
  | { t: "strong" | "em" | "u" | "s" | "spoiler"; c: Inline[] }
  | { t: "code"; v: string }
  | { t: "link"; href: string; c: Inline[] }
  | { t: "role" | "channel"; name: string }
  | { t: "user"; id: string }
  | { t: "everyone"; v: string };

export type Block =
  | { t: "p"; c: Inline[] }
  | { t: "h"; level: 1 | 2 | 3; c: Inline[] }
  | { t: "sub"; c: Inline[] }
  | { t: "quote"; c: Block[] }
  | { t: "codeblock"; lang: string; v: string }
  | { t: "list"; ordered: boolean; start: number; items: Block[][] };

type Rule = [RegExp, (m: RegExpExecArray) => Inline];

const wrap =
  (t: "strong" | "em" | "u" | "s" | "spoiler") =>
  (m: RegExpExecArray): Inline => ({ t, c: parseInline(m[1] ?? "") });

// 위치마다 앞에서부터 처음 맞는 규칙을 쓴다 (순서가 우선순위)
const RULES: Rule[] = [
  [/^\\([^\w\s])/, (m) => ({ t: "text", v: m[1] ?? "" })],
  [/^(`+)([\s\S]*?[^`])\1(?!`)/, (m) => ({ t: "code", v: (m[2] ?? "").trim() || (m[2] ?? "") })],
  [/^<@&role:([^>]+)>/, (m) => ({ t: "role", name: m[1] ?? "" })],
  [/^<#channel:([^>]+)>/, (m) => ({ t: "channel", name: m[1] ?? "" })],
  [/^<@!?(\d+)>/, (m) => ({ t: "user", id: m[1] ?? "" })],
  [/^@(everyone|here)(?![\w])/, (m) => ({ t: "everyone", v: m[0] })],
  [
    /^\[([^\]\n]+)\]\(<?(https?:\/\/[^\s)>]+)>?\)/,
    (m) => ({ t: "link", href: m[2] ?? "", c: parseInline(m[1] ?? "") }),
  ],
  [/^<(https?:\/\/[^\s>]+)>/, (m) => ({ t: "link", href: m[1] ?? "", c: [{ t: "text", v: m[1] ?? "" }] })],
  [/^https?:\/\/[^\s<]*[^\s<.,:;"')\]!?]/, (m) => ({ t: "link", href: m[0], c: [{ t: "text", v: m[0] }] })],
  [/^\*\*\*(?=\S)([\s\S]*?\S)\*\*\*(?!\*)/, (m) => ({ t: "strong", c: [{ t: "em", c: parseInline(m[1] ?? "") }] })],
  [/^\*\*(?=\S)([\s\S]*?\S)\*\*(?!\*)/, wrap("strong")],
  [/^__([\s\S]+?)__(?!_)/, wrap("u")],
  [/^\*(?=\S)([\s\S]*?[^\s*])\*(?!\*)/, wrap("em")],
  [/^_([\s\S]+?)_(?![\w])/, wrap("em")],
  [/^~~([\s\S]+?)~~/, wrap("s")],
  [/^\|\|([\s\S]+?)\|\|/, wrap("spoiler")],
];

export function parseInline(src: string): Inline[] {
  const out: Inline[] = [];
  let text = "";
  const flush = () => {
    if (text) out.push({ t: "text", v: text });
    text = "";
  };
  let i = 0;
  while (i < src.length) {
    const ch = src[i] ?? "";
    if (ch === "\n") {
      flush();
      out.push({ t: "br" });
      i++;
      continue;
    }
    const rest = src.slice(i);
    let matched = false;
    for (const [re, make] of RULES) {
      // `_기울임_`은 단어 중간(snake_case)에서 시작하지 않는다
      if (re.source.startsWith("^_(") && /\w/.test(src[i - 1] ?? "")) continue;
      const m = re.exec(rest);
      if (!m) continue;
      const node = make(m);
      if (node.t === "text") text += node.v;
      else {
        flush();
        out.push(node);
      }
      i += m[0].length;
      matched = true;
      break;
    }
    if (!matched) {
      text += ch;
      i++;
    }
  }
  flush();
  return out;
}

const FENCE = /^```/;
const HEADER = /^(#{1,3}) +(\S.*)$/;
const SUB = /^-# +(\S.*)$/;
const QUOTE = /^> /;
const LIST = /^( *)([-*]|\d{1,9}\.) +(\S.*)$/;

const CODE_BLOCK = /^```(?:([\w+#.-]*)\n)?([\s\S]*?)\n?```/;

/** 닫는 ``` 까지 있는 코드 블록 (없으면 일반 글자) */
function codeBlockAt(lines: string[], i: number): RegExpExecArray | null {
  if (!FENCE.test(lines[i] ?? "")) return null;
  const m = CODE_BLOCK.exec(lines.slice(i).join("\n"));
  return m && m[0].length > 6 ? m : null;
}

function startsBlock(lines: string[], i: number): boolean {
  const line = lines[i] ?? "";
  return (
    !!codeBlockAt(lines, i) ||
    line.startsWith(">>> ") ||
    HEADER.test(line) ||
    SUB.test(line) ||
    QUOTE.test(line) ||
    LIST.test(line)
  );
}

export function parseBlocks(src: string): Block[] {
  const lines = src.split("\n");
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";

    const code = codeBlockAt(lines, i);
    if (code) {
      blocks.push({ t: "codeblock", lang: code[1] ?? "", v: code[2] ?? "" });
      const matched = code[0].split("\n");
      const tail = (lines[i + matched.length - 1] ?? "").slice(matched.at(-1)?.length ?? 0);
      i += matched.length;
      if (tail.trim()) blocks.push({ t: "p", c: parseInline(tail) });
      continue;
    }

    if (line.startsWith(">>> ")) {
      blocks.push({ t: "quote", c: parseBlocks([line.slice(4), ...lines.slice(i + 1)].join("\n")) });
      break;
    }

    if (QUOTE.test(line)) {
      const quoted: string[] = [];
      while (i < lines.length && QUOTE.test(lines[i] ?? "")) {
        quoted.push((lines[i] ?? "").slice(2));
        i++;
      }
      blocks.push({ t: "quote", c: parseBlocks(quoted.join("\n")) });
      continue;
    }

    const header = HEADER.exec(line);
    if (header) {
      blocks.push({ t: "h", level: (header[1] ?? "#").length as 1 | 2 | 3, c: parseInline(header[2] ?? "") });
      i++;
      continue;
    }

    const sub = SUB.exec(line);
    if (sub) {
      blocks.push({ t: "sub", c: parseInline(sub[1] ?? "") });
      i++;
      continue;
    }

    const first = LIST.exec(line);
    if (first) {
      const base = (first[1] ?? "").length;
      const marker = first[2] ?? "-";
      const ordered = /\d/.test(marker);
      const items: Block[][] = [];
      let nested: string[] = [];
      const closeNested = () => {
        if (nested.length && items.length) items[items.length - 1]!.push(...parseBlocks(nested.join("\n")));
        nested = [];
      };
      while (i < lines.length) {
        const m = LIST.exec(lines[i] ?? "");
        if (!m) break;
        const indent = (m[1] ?? "").length;
        if (indent < base) break;
        if (indent >= base + 2 && items.length) {
          nested.push((lines[i] ?? "").slice(base + 2));
        } else {
          if (/\d/.test(m[2] ?? "") !== ordered) break;
          closeNested();
          items.push([{ t: "p", c: parseInline(m[3] ?? "") }]);
        }
        i++;
      }
      closeNested();
      blocks.push({ t: "list", ordered, start: ordered ? Number.parseInt(marker, 10) : 1, items });
      continue;
    }

    // 일반 줄: 특별한 줄이 나올 때까지 줄바꿈을 그대로 두고 한 문단으로
    const para: string[] = [line];
    i++;
    while (i < lines.length && !startsBlock(lines, i)) {
      para.push(lines[i] ?? "");
      i++;
    }
    blocks.push({ t: "p", c: parseInline(para.join("\n")) });
  }
  return blocks;
}

/** 디스코드처럼 앞뒤 빈 줄·공백은 지우고 해석한다 */
export function parseDiscordMessage(body: string): Block[] {
  const trimmed = body.replace(/^\s*\n/, "").trimEnd();
  return trimmed ? parseBlocks(trimmed) : [];
}

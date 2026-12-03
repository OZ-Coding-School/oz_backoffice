/**
 * 메시지 템플릿 본문 도우미 (FD-3b, decisions F124·G12): 날짜 변수 토큰과 멘션 토큰을 만든다.
 * 문법은 백엔드 `domain/message_variables.py`와 같다.
 * - 날짜: `{이름}` · `{이름:형식}` · `{이름+2주:형식}` · `{D-day:이름}`
 * - 멘션: `{@역할:이름}` · `{#채널:이름}`
 */

import type { DiscordGuild } from "./api";

export const DEFAULT_DATE_FORMAT = "M월 D일";
/** 작은 창에서 고르는 형식 (그 밖은 직접 입력) */
export const DATE_FORMAT_PRESETS = [DEFAULT_DATE_FORMAT, "M/D(요일)", "M월 D일(요일)", "YYYY.MM.DD", "MM/DD"] as const;
/** 백엔드 DATE_FORMAT_TOKENS와 같은 순서 (긴 것 먼저) */
const TOKENS = ["YYYY", "YY", "MM", "M", "DD", "D", "요일요일", "요일"] as const;
const WEEKDAYS = ["일요일", "월요일", "화요일", "수요일", "목요일", "금요일", "토요일"];
export const MAX_OFFSET = 999;

export type DateCalc =
  { mode: "none" } | { mode: "offset"; sign: "+" | "-"; n: number; unit: "일" | "주" } | { mode: "dday" };

/** 중괄호 안에 쓸 수 없는 글자 (본문 해석이 깨진다) */
const BRACES = /[{}]/;

export function dateFormatError(fmt: string): string | null {
  if (!fmt.trim()) return "형식을 입력하세요.";
  if (BRACES.test(fmt)) return "형식에는 중괄호를 쓸 수 없어요.";
  return null;
}

export function offsetError(calc: DateCalc): string | null {
  if (calc.mode !== "offset") return null;
  if (!Number.isInteger(calc.n) || calc.n < 1 || calc.n > MAX_OFFSET) return `1~${MAX_OFFSET} 사이로 입력하세요.`;
  return null;
}

/** 날짜 변수 토큰. 기본 형식이면 형식을 붙이지 않는다. D-day는 형식을 쓰지 않는다 */
export function dateToken(name: string, fmt: string, calc: DateCalc): string {
  if (calc.mode === "dday") return `{D-day:${name}}`;
  const head = calc.mode === "offset" ? `${name}${calc.sign}${calc.n}${calc.unit}` : name;
  return fmt && fmt !== DEFAULT_DATE_FORMAT ? `{${head}:${fmt}}` : `{${head}}`;
}

export type MentionKind = "role" | "channel";

export function mentionError(name: string): string | null {
  if (!name.trim()) return "이름을 입력하세요.";
  if (BRACES.test(name)) return "이름에는 중괄호를 쓸 수 없어요.";
  return null;
}

/** 역할·채널 멘션 토큰: 보낼 때 그 서버에서 이름으로 찾는다 */
export function mentionToken(kind: MentionKind, name: string): string {
  return `{${kind === "role" ? "@역할" : "#채널"}:${name.trim()}}`;
}

/** 'YYYY-MM-DD' → 계산한 날짜 'YYYY-MM-DD' (시간대 영향 없이 날짜만) */
export function addDays(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const t = new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, d ?? 1) + days * 86_400_000);
  return t.toISOString().slice(0, 10);
}

/** 백엔드 format_date와 같은 결과 ('YYYY-MM-DD' 기준) */
export function formatDate(iso: string, fmt: string = DEFAULT_DATE_FORMAT): string {
  const [y = 1970, m = 1, d = 1] = iso.split("-").map(Number);
  const weekday = WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()] ?? "";
  const values: Record<(typeof TOKENS)[number], string> = {
    YYYY: String(y).padStart(4, "0"),
    YY: String(y % 100).padStart(2, "0"),
    MM: String(m).padStart(2, "0"),
    M: String(m),
    DD: String(d).padStart(2, "0"),
    D: String(d),
    요일요일: weekday,
    요일: weekday.slice(0, 1),
  };
  let out = "";
  let i = 0;
  while (i < fmt.length) {
    const token = TOKENS.find((t) => fmt.startsWith(t, i));
    if (token) {
      out += values[token];
      i += token.length;
    } else {
      out += fmt[i];
      i++;
    }
  }
  return out;
}

/** 작은 창의 예시: 기준 날짜(오늘)로 계산한 결과 */
export function dateExample(baseIso: string, fmt: string, calc: DateCalc): string {
  if (calc.mode === "dday") return "D-30 (그날은 D-DAY, 지나면 빈 값)";
  const days = calc.mode === "offset" ? (calc.sign === "-" ? -calc.n : calc.n) * (calc.unit === "주" ? 7 : 1) : 0;
  return formatDate(addDays(baseIso, days), fmt || DEFAULT_DATE_FORMAT);
}

/** 처음 고를 서버: 템플릿 기수의 서버 → 같은 과정의 최근 기수 서버 → 첫 기수 서버 */
export function defaultGuild(
  guilds: DiscordGuild[],
  cohortId: string | null,
  bootcampId: string | null,
): DiscordGuild | undefined {
  const cohortGuilds = guilds.filter((g) => g.cohort);
  return (
    cohortGuilds.find((g) => g.cohort?.id === cohortId) ??
    cohortGuilds
      .filter((g) => g.cohort?.bootcamp_id === bootcampId)
      .sort((a, b) => (b.cohort?.cohort_number ?? 0) - (a.cohort?.cohort_number ?? 0))[0] ??
    cohortGuilds[0] ??
    guilds[0]
  );
}

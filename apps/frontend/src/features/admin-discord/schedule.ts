/**
 * 봇 작업 일정 고르기 (F127): 고른 반복 일정 ↔ cron 식 (한국 시간).
 * 고를 수 있는 일정: 매일 · 평일 · 주말 · 요일 여러 개 · 매월 N일, 시각 하나.
 */

export type RepeatKind = "daily" | "weekdays" | "weekend" | "days" | "monthly";

export interface RepeatPick {
  kind: RepeatKind;
  /** 요일 여러 개 (0 일 ~ 6 토). kind=days에서만 */
  days: number[];
  /** 매월 며칠 (1~31). kind=monthly에서만 */
  date: number;
  /** 24시간제 "HH:mm" */
  time: string;
}

export const REPEAT_LABELS: Record<RepeatKind, string> = {
  daily: "매일",
  weekdays: "평일",
  weekend: "주말",
  days: "요일 고르기",
  monthly: "매월",
};
export const REPEAT_ORDER: RepeatKind[] = ["daily", "weekdays", "weekend", "days", "monthly"];
/** 월요일부터 */
export const WEEKDAY_ORDER = [1, 2, 3, 4, 5, 6, 0];
export const WEEKDAY_LABELS = ["일", "월", "화", "수", "목", "금", "토"];

export const DEFAULT_PICK: RepeatPick = { kind: "daily", days: [], date: 1, time: "10:00" };

const TIME = /^([01]\d|2[0-3]):([0-5]\d)$/;

/** 고른 값이 cron으로 바꿀 수 있는지: 시각 형식, 요일 하나 이상 */
export function pickError(p: RepeatPick): string | null {
  if (!TIME.test(p.time)) return "시각을 고르세요.";
  if (p.kind === "days" && p.days.length === 0) return "요일을 하나 이상 고르세요.";
  if (p.kind === "monthly" && !(p.date >= 1 && p.date <= 31)) return "날짜를 고르세요.";
  return null;
}

/** 고른 값 → cron 식 (`분 시 일 월 요일`) */
export function toCron(p: RepeatPick): string {
  const [hour = "0", minute = "0"] = p.time.split(":");
  const time = `${Number(minute)} ${Number(hour)}`;
  switch (p.kind) {
    case "daily":
      return `${time} * * *`;
    case "weekdays":
      return `${time} * * 1-5`;
    case "weekend":
      return `${time} * * 0,6`;
    case "days":
      return `${time} * * ${[...new Set(p.days)].sort((a, b) => a - b).join(",")}`;
    case "monthly":
      return `${time} ${p.date} * *`;
  }
}

/** 요일 칸 → 요일 집합 (0~6). `1-5`·`0,6`·`7`(일)·`MON` 꼴. 모르는 형식이면 null */
function parseDays(field: string): number[] | null {
  const names = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];
  const one = (v: string) => (/^[0-7]$/.test(v) ? Number(v) % 7 : names.indexOf(v));
  const days = new Set<number>();
  for (const part of field.toUpperCase().split(",")) {
    const [from, to, extra] = part.split("-");
    if (extra !== undefined || from === undefined) return null;
    const a = one(from);
    const b = to === undefined ? a : /^[0-7]$/.test(to) ? Number(to) : names.indexOf(to);
    if (a < 0 || b < 0 || (to !== undefined && b < a)) return null;
    for (let d = a; d <= b; d++) days.add(d % 7);
  }
  return [...days].sort((x, y) => x - y);
}

/** cron 식 → 고른 값. 고를 수 있는 꼴이 아니면 null (수정할 때 그대로 둔다) */
export function fromCron(expr: string | null | undefined): RepeatPick | null {
  const parts = (expr ?? "").trim().split(/\s+/);
  if (parts.length !== 5) return null;
  const [min = "", hour = "", dom = "", month = "", dow = ""] = parts;
  if (!/^\d{1,2}$/.test(min) || !/^\d{1,2}$/.test(hour) || month !== "*") return null;
  const m = Number(min);
  const h = Number(hour);
  if (m > 59 || h > 23) return null;
  const time = `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
  if (dom === "*" && dow === "*") return { ...DEFAULT_PICK, kind: "daily", time };
  if (dom === "*") {
    const days = parseDays(dow);
    if (!days) return null;
    const key = days.join(",");
    if (key === "0,1,2,3,4,5,6") return { ...DEFAULT_PICK, kind: "daily", time };
    if (key === "1,2,3,4,5") return { ...DEFAULT_PICK, kind: "weekdays", time };
    if (key === "0,6") return { ...DEFAULT_PICK, kind: "weekend", time };
    return { ...DEFAULT_PICK, kind: "days", days, time };
  }
  if (dow === "*" && /^\d{1,2}$/.test(dom)) {
    const date = Number(dom);
    if (date < 1 || date > 31) return null;
    return { ...DEFAULT_PICK, kind: "monthly", date, time };
  }
  return null;
}

const KST_MS = 9 * 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

/**
 * 고른 일정의 다음 실행 `count`개 (ISO, +09:00). 한국은 서머타임이 없어 +9시간으로 계산한다.
 * `from`보다 뒤(같은 분은 제외)만.
 */
export function nextRuns(p: RepeatPick, from: number, count = 3): string[] {
  if (pickError(p)) return [];
  const [hour = 0, minute = 0] = p.time.split(":").map(Number);
  const out: string[] = [];
  const startDay = Math.floor((from + KST_MS) / DAY_MS);
  for (let day = startDay; out.length < count && day < startDay + 800; day++) {
    const d = new Date(day * DAY_MS); // UTC 읽기 = 한국 날짜
    const weekday = d.getUTCDay();
    const match =
      p.kind === "daily" ||
      (p.kind === "weekdays" && weekday >= 1 && weekday <= 5) ||
      (p.kind === "weekend" && (weekday === 0 || weekday === 6)) ||
      (p.kind === "days" && p.days.includes(weekday)) ||
      (p.kind === "monthly" && d.getUTCDate() === p.date);
    if (!match) continue;
    const at = day * DAY_MS + (hour * 60 + minute) * 60 * 1000 - KST_MS;
    if (at <= from) continue;
    const ymd = d.toISOString().slice(0, 10);
    out.push(`${ymd}T${p.time}:00+09:00`);
  }
  return out;
}

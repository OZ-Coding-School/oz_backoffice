import type { BadgeProps } from "@/components/ui/badge";
import { formatKst } from "@/lib/datetime";

import { toMinute } from "./live";
import type {
  BreakEndReason,
  DayBreak,
  DaySegment,
  History,
  HistoryType,
  MonthDay,
  StudentDay,
  WarningDecision,
} from "./student-api";

type Variant = NonNullable<BadgeProps["variant"]>;

/** 히스토리 유형 10가지 (T94) */
export const HISTORY_TYPE: Record<HistoryType, string> = {
  HRD_ENTERED: "HRD 입실 완료",
  HRD_EXITED: "HRD 퇴실 완료",
  ZEP_ENTERED: "ZEP 입실 완료",
  READY: "수강 준비 완료",
  BREAK_START: "휴식 시작",
  BREAK_END: "휴식 종료",
  BREAK_OVER_LIMIT: "1회 휴식 제한 초과",
  DAILY_BREAK_OVER: "1일 휴식 제한 초과",
  ABSENCE_TARGET: "훈련 불참 시간 결석 기준 초과",
  NO_CHECKOUT: "미퇴실",
};

/** 히스토리 유형 배지 색 (묶음 없이 유형별, T94 ⑥ — 화면은 FR-3에서 다듬는다) */
const HISTORY_VARIANT: Record<HistoryType, Variant> = {
  HRD_ENTERED: "info",
  HRD_EXITED: "info",
  ZEP_ENTERED: "secondary",
  READY: "secondary",
  BREAK_START: "secondary",
  BREAK_END: "secondary",
  BREAK_OVER_LIMIT: "warning",
  DAILY_BREAK_OVER: "warning",
  ABSENCE_TARGET: "violet",
  NO_CHECKOUT: "violet",
};

/** 1회 휴식 제한 초과 경고 결정 (T82, 결정은 R-3) */
export const WARNING_DECISION: Record<WarningDecision, string> = {
  PENDING: "경고 결정 대기",
  NO_SANCTION: "제재 없음",
  WARNED: "경고",
};

/** 휴식이 끝난 이유 (T84 ④) */
export const BREAK_END_REASON: Record<BreakEndReason, string> = {
  RETURNED: "복귀",
  CLASS_END: "수업 종료",
  EXCLUDED: "감시 제외",
};

/** HRD 출결 이름 배지 색 */
export function hrdVariant(name: string | null | undefined): Variant {
  switch (name) {
    case "출석":
      return "success";
    case "지각":
    case "조퇴":
    case "외출":
      return "warning";
    case "결석":
      return "destructive";
    default:
      return "secondary";
  }
}

function hm(at: string): string {
  return formatKst(at, "HH:mm");
}

/** 히스토리 내용 두 줄: 무슨 일 · 휴식 덧붙임 */
export function historyLines(h: History): { main: string; sub: string | null } {
  const i = h.interval;
  const range = i ? `${hm(i.started_at)}~${i.ended_at ? hm(i.ended_at) : "진행 중"} · ${i.minutes}분` : null;
  let main: string;
  switch (h.type) {
    case "READY":
      main = "ZEP 입장 + 카메라 ON 처음";
      break;
    case "BREAK_START":
      main = i?.kind === "ZEP_EXIT" ? "ZEP 퇴장으로 휴식 시작" : "카메라 OFF로 휴식 시작";
      break;
    case "BREAK_END":
    case "BREAK_OVER_LIMIT":
      main = range ? `휴식 ${range}` : HISTORY_TYPE[h.type];
      break;
    default:
      main = h.message_text?.split("\n")[0] ?? HISTORY_TYPE[h.type];
  }
  const notes: string[] = [];
  if (i && h.type === "BREAK_END" && i.end_reason) notes.push(`끝난 이유: ${BREAK_END_REASON[i.end_reason]}`);
  if (i && i.overflow_minutes > 0 && h.type === "BREAK_END") notes.push(`훈련 불참 ${i.overflow_minutes}분`);
  if (i?.warning_decision && h.type === "BREAK_OVER_LIMIT") notes.push(WARNING_DECISION[i.warning_decision]);
  return { main, sub: notes.length ? notes.join(" · ") : null };
}

/** 히스토리 구분 배지 */
export function historyBadge(h: History): { label: string; variant: Variant } {
  return { label: HISTORY_TYPE[h.type], variant: HISTORY_VARIANT[h.type] };
}

// ------------------------------------------------------------ 달력

/** 일요일 시작 달력 칸 (앞뒤 빈칸은 null) */
export function calendarWeeks(days: MonthDay[]): (MonthDay | null)[][] {
  const first = days[0];
  if (!first) return [];
  const lead = new Date(`${first.date}T00:00:00Z`).getUTCDay();
  const cells: (MonthDay | null)[] = [...Array<null>(lead).fill(null), ...days];
  while (cells.length % 7) cells.push(null);
  const weeks: (MonthDay | null)[][] = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}

export function weekday(date: string): number {
  return new Date(`${date}T00:00:00Z`).getUTCDay();
}

/** "YYYY-MM" ± n달 */
export function shiftMonth(month: string, n: number): string {
  const [y = 0, m = 1] = month.split("-").map(Number);
  const total = y * 12 + (m - 1) + n;
  return `${Math.floor(total / 12)}-${String((total % 12) + 1).padStart(2, "0")}`;
}

/** "YYYY-MM-DD" ± n일 */
export function shiftDay(date: string, n: number): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

// ------------------------------------------------------------ 하루 흐름

/** 그날 한국 시각 자정부터 분 (다음 날이면 1440) */
export function dayMinute(at: string, day: string): number {
  if (formatKst(at, "yyyy-MM-dd") > day) return 1440;
  if (formatKst(at, "yyyy-MM-dd") < day) return 0;
  return toMinute(formatKst(at, "HH:mm"));
}

export interface Bar {
  from: number;
  to: number;
  label?: string;
}

/** 하루 흐름 막대 범위: 시작 1시간 전 시(時) ~ 종료 다음 시(時) + 1시간, 눈금은 1시간·30분 */
export function timelineRange(day: StudentDay): { from: number; to: number; hours: number[]; halves: number[] } {
  const from = Math.max(0, Math.floor(toMinute(day.schedule.start) / 60) * 60 - 60);
  const to = Math.min(1440, Math.ceil(toMinute(day.schedule.end) / 60) * 60 + 60);
  const hours: number[] = [];
  const halves: number[] = [];
  for (let m = from; m <= to; m += 60) {
    hours.push(m);
    if (m + 30 < to) halves.push(m + 30);
  }
  return { from, to, hours, halves };
}

/** 일정 줄: 수업 전 · 수업 · 점심 · 수업 · 수업 종료 (T93) */
export function scheduleBars(day: StudentDay): (Bar & { kind: "before" | "class" | "lunch" | "after" })[] {
  const s = day.schedule;
  const m = (t: string) => toMinute(t);
  return [
    { kind: "before" as const, from: Math.max(0, m(s.start) - 60), to: m(s.start), label: "수업 전" },
    { kind: "class" as const, from: m(s.start), to: m(s.lunch_start), label: "수업" },
    { kind: "lunch" as const, from: m(s.lunch_start), to: m(s.lunch_end), label: "점심" },
    { kind: "class" as const, from: m(s.lunch_end), to: m(s.end), label: "수업" },
    { kind: "after" as const, from: m(s.end), to: Math.min(1440, m(s.end) + 60), label: "수업 종료" },
  ].filter((b) => b.to > b.from);
}

/** 구간 → 막대 (끝을 모르면 오늘은 지금까지, 지난 날은 그날 끝까지) */
export function segmentBars(
  segments: DaySegment[],
  kinds: DaySegment["kind"][],
  day: StudentDay,
  now: string,
): (Bar & { kind: DaySegment["kind"] })[] {
  const open = formatKst(now, "yyyy-MM-dd") === day.date ? dayMinute(now, day.date) : 1440;
  return segments
    .filter((s) => kinds.includes(s.kind))
    .map((s) => ({
      kind: s.kind,
      from: dayMinute(s.start, day.date),
      to: s.end ? dayMinute(s.end, day.date) : Math.max(open, dayMinute(s.start, day.date)),
    }))
    .filter((b) => b.to > b.from);
}

/** 휴식 막대: 휴식 전체 + 1일 제한을 넘은 뒤(훈련 불참) 꼬리 (T93) */
export function breakBars(
  breaks: DayBreak[],
  day: StudentDay,
  now: string,
): { id: string; kind: DayBreak["kind"]; from: number; to: number; overflowFrom: number | null }[] {
  const open = formatKst(now, "yyyy-MM-dd") === day.date ? dayMinute(now, day.date) : 1440;
  return breaks
    .map((b) => {
      const from = dayMinute(b.started_at, day.date);
      const to = b.ended_at ? dayMinute(b.ended_at, day.date) : Math.max(open, from);
      const overflowFrom = b.overflow_started_at ? dayMinute(b.overflow_started_at, day.date) : null;
      return { id: b.id, kind: b.kind, from, to, overflowFrom };
    })
    .filter((b) => b.to > b.from);
}

/** 휴식 기록 특이사항 (글만, T93) */
export function breakNote(b: DayBreak): string {
  const notes: string[] = [];
  if (b.warning_decision) {
    const decision =
      b.warning_decision === "PENDING"
        ? "경고 결정 대기"
        : b.warning_decision === "WARNED"
          ? `경고 1회 부여(월 누적 ${b.monthly_warning_count ?? 1}회)`
          : "별도 제재 없음으로 처리됨";
    notes.push(`1회 휴식 제한 초과 · ${decision}`);
  }
  if (b.overflow_minutes > 0) notes.push("1일 휴식 제한 초과");
  return notes.join(" / ") || "—";
}

/** 막대 위치 (범위 안 %) */
export function barStyle(bar: { from: number; to: number }, range: { from: number; to: number }) {
  const span = range.to - range.from;
  const from = Math.max(bar.from, range.from);
  const to = Math.min(bar.to, range.to);
  return { left: `${((from - range.from) / span) * 100}%`, width: `${(Math.max(0, to - from) / span) * 100}%` };
}

export function markStyle(minute: number, range: { from: number; to: number }) {
  return {
    left: `${((Math.min(Math.max(minute, range.from), range.to) - range.from) / (range.to - range.from)) * 100}%`,
  };
}

/** "HH:MM" 또는 없음 → 자정부터 분 */
export function toMinuteOrNull(time: string | null | undefined): number | null {
  return time ? toMinute(time) : null;
}

/** 주소의 월 (없으면 고른 날의 월, 둘 다 없으면 이번 달) */
export function monthOf(search: { month?: string; date?: string }): string | undefined {
  return search.month ?? search.date?.slice(0, 7);
}

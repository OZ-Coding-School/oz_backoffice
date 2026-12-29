import type { BadgeProps } from "@/components/ui/badge";
import { formatKst } from "@/lib/datetime";

import { DELIVERY_STATUS } from "./deliveries";
import { toMinute } from "./live";
import type {
  BreakEndReason,
  DayBreak,
  DaySegment,
  History,
  VacationPeriod,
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

/** 히스토리 유형 배지 색 (F172: 휴식 시작·종료 같은 주황, 1회·1일 초과 같은 빨강) */
const HISTORY_VARIANT: Record<HistoryType, Variant> = {
  HRD_ENTERED: "info",
  HRD_EXITED: "lime",
  ZEP_ENTERED: "teal",
  READY: "success",
  BREAK_START: "warning",
  BREAK_END: "warning",
  BREAK_OVER_LIMIT: "destructive",
  DAILY_BREAK_OVER: "destructive",
  ABSENCE_TARGET: "violet",
  NO_CHECKOUT: "secondary",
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

/** 히스토리 내용 한 줄 (F172): `main`(굵게) · `rest`(덧붙임) */
export interface HistoryContent {
  main: string;
  rest: string | null;
}

/** 휴식 종료 원인 ("…으로 인한 휴식 종료", F172 피드백) */
const RETURN_CAUSE: Record<NonNullable<NonNullable<History["interval"]>["returned_by"]>, string> = {
  CAMERA_ON: "ZEP 카메라 켜짐",
  ZEP_REENTRY: "ZEP 재입실",
};
/** 조사 '으로/로': 받침이 없거나 ㄹ 받침이면 '로' */
function ro(word: string): string {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  if (code < 0 || code > 11171) return "로";
  const jong = code % 28;
  return jong === 0 || jong === 8 ? "로" : "으로";
}

const END_CAUSE: Record<"CLASS_END" | "EXCLUDED", string> = { CLASS_END: "수업 종료", EXCLUDED: "감시 제외" };

/**
 * 히스토리 내용: 휴식 근거·1회 초과 조치(사유·결정한 사람·그달 2번째 경고부터 외출 처리 대상)·HRD 시각.
 * `brk`는 그날 휴식 기록의 같은 휴식(사유·결정한 사람), `monthWarnings`는 이번 달 경고 수.
 */
export function historyContent(
  h: History,
  ctx: { brk?: DayBreak | undefined; limit?: number | undefined; monthWarnings?: number | undefined } = {},
): HistoryContent {
  const i = h.interval;
  const join = (parts: (string | null | undefined | false)[]) => parts.filter(Boolean).join(" · ") || null;
  switch (h.type) {
    case "HRD_ENTERED":
      return { main: `HRD-Net 입실 ${hm(h.occurred_at)}`, rest: null };
    case "HRD_EXITED":
      return { main: `HRD-Net 퇴실 ${hm(h.occurred_at)}`, rest: null };
    case "ZEP_ENTERED":
      return { main: "오늘 ZEP 최초 입실", rest: null };
    case "READY":
      return { main: "오늘 ZEP 최초 입실 후 카메라 켜기 완료", rest: null };
    case "BREAK_START":
      return {
        main: i?.kind === "ZEP_EXIT" ? "ZEP 중도퇴실로 인한 휴식 시작" : "ZEP 카메라 꺼짐으로 인한 휴식 시작",
        rest: null,
      };
    case "BREAK_END": {
      const by = i?.returned_by
        ? RETURN_CAUSE[i.returned_by]
        : i?.end_reason && i.end_reason !== "RETURNED"
          ? END_CAUSE[i.end_reason]
          : null;
      return {
        main: by ? `${by}${ro(by)} 인한 휴식 종료` : HISTORY_TYPE[h.type],
        rest: i ? join([`${i.minutes}분`, i.overflow_minutes > 0 && `불참 ${i.overflow_minutes}분`]) : null,
      };
    }
    case "BREAK_OVER_LIMIT": {
      const d = i?.warning_decision;
      if (d === "NO_SANCTION")
        return {
          main: "제재 없음",
          rest: join([ctx.brk?.warning_reason && `"${ctx.brk.warning_reason}"`, ctx.brk?.decided_by_name]),
        };
      if (d === "WARNED")
        return {
          main: "경고 처리",
          rest: join([
            h.warning_order ? `그달 ${h.warning_order}번째 경고` : null,
            (h.warning_order ?? 0) >= 2 && "외출 처리 대상",
            ctx.brk?.decided_by_name,
          ]),
        };
      return {
        main: "결정 대기",
        rest: ctx.monthWarnings !== undefined ? `이번 달 경고 ${ctx.monthWarnings}회` : null,
      };
    }
    case "DAILY_BREAK_OVER":
      return {
        main: ctx.limit !== undefined ? `하루 휴식 ${ctx.limit}분 넘음` : "하루 휴식 제한 넘음",
        rest: "이때부터 훈련 불참",
      };
    case "ABSENCE_TARGET":
      return { main: "결석 처리 대상", rest: "훈련 불참이 소정 시간 절반 이상" };
    case "NO_CHECKOUT":
      return { main: "HRD-Net 퇴실 기록 없음", rest: null };
  }
}

/** 히스토리 확인 필요 칸 (F172): 경고 결정 대기 · 경고 결정 ✓ · HRD 확인. 할 일이 없으면 null */
export function historyCheck(h: History): { label: string; pending: boolean } | null {
  if (h.check === "WARNING_DECISION") {
    const pending = !h.interval?.warning_decision || h.interval.warning_decision === "PENDING";
    return { label: pending ? "경고 결정 대기" : "경고 결정 ✓", pending };
  }
  if (h.check === "HRD_CHECK") return { label: "HRD 확인", pending: false };
  return null;
}

export type HistoryDelivery = History["deliveries"][number];

/** 알림 칩 (F172·T97): Slack·DM + 발송 상태 이름 (전송 완료 · 전송 실패 · 확인 필요 · 취소됨 · 전송 대기 · 전송중) */
export function deliveryChip(d: HistoryDelivery): { label: string; tone: "ok" | "failed" | "warning" | "muted" } {
  const name = d.kind === "STUDENT_DM" ? "DM" : "Slack";
  const label = `${name} ${DELIVERY_STATUS[d.status].label}`;
  switch (d.status) {
    case "SENT":
      return { label, tone: "ok" };
    case "FAILED":
      return { label, tone: "failed" };
    case "UNCERTAIN":
      return { label, tone: "warning" };
    default:
      return { label, tone: "muted" };
  }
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

function kstDate(day: string, pattern: string): string {
  return formatKst(`${day}T12:00:00+09:00`, pattern);
}

/** 휴가 기간 짧게: "12/22~12/23", 하루면 "12/22" (V18) */
export function vacationShortRange(v: VacationPeriod): string {
  const start = kstDate(v.start_date, "M/d");
  return v.start_date === v.end_date ? start : `${start}~${kstDate(v.end_date, "M/d")}`;
}

/** 일자 요약 안내의 기간: "12/22(화) ~ 12/23(수) · 2일" (V18) */
export function vacationRange(v: VacationPeriod): string {
  const start = kstDate(v.start_date, "M/d(EEE)");
  const range = v.start_date === v.end_date ? start : `${start} ~ ${kstDate(v.end_date, "M/d(EEE)")}`;
  return `${range} · ${v.days}일`;
}

import type { BadgeProps } from "@/components/ui/badge";
import { formatKst } from "@/lib/datetime";

import { toMinute } from "./live";
import type {
  CheckAction,
  CheckResult,
  CorrectionCode,
  CorrectionStatus,
  DaySegment,
  History,
  HistoryType,
  MonthDay,
  StudentDay,
} from "./student-api";

type Variant = NonNullable<BadgeProps["variant"]>;

/** 히스토리 유형 (T54·T55·T61) */
export const HISTORY_TYPE: Record<HistoryType, string> = {
  FIRST_ENTRY: "최초 입실",
  READY: "수강 준비 완료",
  EXIT: "퇴실",
  MID_EXIT: "중도 퇴실",
  REENTRY: "재입실",
  EXIT_OVER_LIMIT: "ZEP 퇴실 제한 초과",
  ZEP_LATE_ENTRY: "ZEP 입실 지연",
  BREAK_OVER_LIMIT: "1회 휴식 초과",
  DAILY_BREAK_EXCEEDED: "하루 휴식 초과",
  LOW_PARTICIPATION: "참여 시간 절반 미만",
  EARLY_EXIT: "조기 퇴실",
  LATE_CHECKOUT: "늦은 퇴실",
  NO_CHECKOUT: "미퇴실",
  NO_PARTICIPATION: "종일 미참여",
};

/** 처리 결과 (T70) */
export const CHECK_RESULT: Record<CheckResult, string> = {
  NO_CORRECTION: "조치 없음",
  BREAK_TREATED: "휴식으로 처리",
  WARNING_CANCELED: "경고 취소",
  CORRECTION_REQUESTED: "출결 정정 완료",
  EARLY_EXIT_FOLLOWED: "조기 퇴실로 이어짐",
};

export const CORRECTION_STATUS: Record<CorrectionStatus, { label: string; variant: Variant }> = {
  PENDING: { label: "반영 대기", variant: "warning" },
  REFLECTED: { label: "반영됨", variant: "success" },
  NOT_REFLECTED: { label: "미반영", variant: "destructive" },
  CANCELED: { label: "취소", variant: "secondary" },
};

/** 요청 출결 (HRD 코드) */
/** HRD-Net 출결 코드 (백엔드 `CODE_NAMES`와 같다) */
export const CORRECTION_CODES: { value: CorrectionCode; label: string }[] = [
  { value: "01", label: "출석" },
  { value: "02", label: "결석" },
  { value: "03", label: "지각" },
  { value: "04", label: "외출" },
  { value: "05", label: "조퇴" },
];

/** 다른 출결과 함께 고를 수 없는 코드: 출석·결석 (T71) */
const SOLE_CODES: readonly string[] = ["01", "02"];

export function codeLabel(code: string): string {
  return CORRECTION_CODES.find((c) => c.value === code)?.label ?? code;
}

/** 요청 출결 이름: '지각·조퇴' */
export function codesLabel(codes: readonly string[]): string {
  return codes.map(codeLabel).join("·");
}

/** 요청 출결 배지 색: 하나면 그 출결 색, 여럿(지각·외출·조퇴)이면 경고 */
export function codesVariant(codes: readonly string[]): Variant {
  return codes.length === 1 ? hrdVariant(codeLabel(codes[0] ?? "")) : "warning";
}

/** 요청 출결 고르기: 출석·결석은 그것만, 지각·외출·조퇴는 켜고 끄며 함께 (코드 순) */
export function toggleCode(codes: readonly CorrectionCode[], code: CorrectionCode): CorrectionCode[] {
  if (SOLE_CODES.includes(code)) return [code];
  const rest = codes.filter((c) => !SOLE_CODES.includes(c));
  const next = rest.includes(code) ? rest.filter((c) => c !== code) : [...rest, code];
  return next.sort();
}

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

/** 히스토리 내용 두 줄: 무슨 일 · 처리 */
export function historyLines(h: History): { main: string; sub: string | null } {
  const i = h.interval;
  const range = i ? `${hm(i.started_at)}~${i.ended_at ? hm(i.ended_at) : "진행 중"} · ${i.minutes}분` : null;
  let main: string;
  switch (h.type) {
    case "FIRST_ENTRY":
      main = "ZEP 입실 (감시 구간 안)";
      break;
    case "READY":
      main = "ZEP 입실 + 카메라 ON 처음";
      break;
    case "EXIT":
      main = "ZEP 퇴장";
      break;
    case "MID_EXIT":
      main = "수업 중 ZEP 퇴장";
      break;
    case "REENTRY":
      main = range ? `ZEP 다시 입장 · 퇴실 구간 ${range}` : "ZEP 다시 입장";
      break;
    case "BREAK_OVER_LIMIT":
      main = range ? `카메라 OFF ${range}` : "카메라 OFF가 1회 제한을 넘음";
      break;
    case "EXIT_OVER_LIMIT":
      main = range ? `ZEP 퇴실 ${range}` : "ZEP 퇴실이 1회 제한을 넘음";
      break;
    default:
      main = h.message_text?.split("\n")[0] ?? HISTORY_TYPE[h.type];
  }
  const sub =
    h.check_status === "DONE" && h.checked_at
      ? [
          `처리: ${h.checked_by_name ?? "알 수 없음"}`,
          formatKst(h.checked_at, "M/d HH:mm"),
          h.memo ? `사유 '${h.memo}'` : null,
        ]
          .filter(Boolean)
          .join(" · ")
      : null;
  return { main, sub };
}

/** 확인 상태 배지 (확인 필요가 아니면 없음) */
export function checkBadge(h: History): { label: string; variant: Variant } | null {
  if (!h.needs_check) return null;
  if (h.check_status === "PENDING") return { label: "확인 필요", variant: "violet" };
  if (h.check_result) {
    const variant: Variant = h.check_result === "CORRECTION_REQUESTED" ? "info" : "secondary";
    return { label: CHECK_RESULT[h.check_result], variant };
  }
  return null;
}

/** 처리 가능한 선택지 (T70 ②). 출결 정정 완료는 따로 */
export function checkActions(h: History): CheckAction[] {
  const i = h.interval;
  if ((h.type === "EXIT_OVER_LIMIT" || h.type === "REENTRY") && i?.kind === "ZEP_EXIT") {
    return i.ended_at ? ["NO_ACTION", "BREAK"] : ["NO_ACTION"];
  }
  if (h.type === "BREAK_OVER_LIMIT" && i) return ["NO_ACTION", "CANCEL_WARNING"];
  return ["NO_ACTION"];
}

/** 처리할 수 있는 히스토리인지 (정정 기록·조기 퇴실로 이어진 것은 아님) */
export function checkable(h: History): boolean {
  return h.needs_check && h.check_result !== "CORRECTION_REQUESTED" && h.check_result !== "EARLY_EXIT_FOLLOWED";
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

/** 하루 흐름 막대 범위: 감시 시작 시(時) ~ 퇴실 마감 다음 시(時) */
export function timelineRange(day: StudentDay): { from: number; to: number; hours: number[] } {
  const from = Math.floor(toMinute(day.schedule.watch_start) / 60) * 60;
  const to = Math.min(1440, Math.ceil(toMinute(day.schedule.checkout_deadline) / 60) * 60 + 60);
  const hours: number[] = [];
  for (let m = from; m <= to; m += 60) hours.push(m);
  return { from, to, hours };
}

/** 일정 줄: 수업 전 · 수업 · 점심 · 수업 · 퇴실(정상 퇴실 시작부터) */
export function scheduleBars(day: StudentDay): (Bar & { kind: "before" | "class" | "lunch" | "checkout" })[] {
  const s = day.schedule;
  const m = (t: string) => toMinute(t);
  return [
    { kind: "before" as const, from: m(s.watch_start), to: m(s.start), label: "수업 전" },
    { kind: "class" as const, from: m(s.start), to: m(s.lunch_start), label: "수업" },
    { kind: "lunch" as const, from: m(s.lunch_start), to: m(s.lunch_end), label: "점심" },
    // 퇴실 QR은 종료 10분 전부터 정상이라 퇴실 구간은 그때부터
    { kind: "class" as const, from: m(s.lunch_end), to: m(s.normal_checkout_from), label: "수업" },
    { kind: "checkout" as const, from: m(s.normal_checkout_from), to: m(s.checkout_deadline), label: "퇴실" },
  ].filter((b) => b.to > b.from);
}

/** 구간 → 막대 (끝을 모르면 오늘은 지금까지, 지난 날은 퇴실 마감까지) */
export function segmentBars(
  segments: DaySegment[],
  kinds: DaySegment["kind"][],
  day: StudentDay,
  now: string,
): (Bar & { kind: DaySegment["kind"] })[] {
  const open =
    formatKst(now, "yyyy-MM-dd") === day.date ? dayMinute(now, day.date) : toMinute(day.schedule.checkout_deadline);
  return segments
    .filter((s) => kinds.includes(s.kind))
    .map((s) => ({
      kind: s.kind,
      from: dayMinute(s.start, day.date),
      to: s.end ? dayMinute(s.end, day.date) : Math.max(open, dayMinute(s.start, day.date)),
    }))
    .filter((b) => b.to > b.from);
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

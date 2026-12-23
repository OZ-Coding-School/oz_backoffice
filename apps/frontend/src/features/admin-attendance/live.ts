import type { BadgeProps } from "@/components/ui/badge";
import { formatKst } from "@/lib/datetime";

import type { AttendanceLive, LivePhase, LiveStatus, LiveStudent } from "./api";

type Variant = NonNullable<BadgeProps["variant"]>;

/** 지금 구간 배지 (F170 ①) */
export const PHASE: Record<LivePhase, { label: string; variant: Variant }> = {
  NO_CLASS: { label: "수업 없는 날", variant: "dashed" },
  BEFORE_CLASS: { label: "수업 전", variant: "info" },
  CLASS: { label: "지금 수업 중", variant: "violet" },
  LUNCH: { label: "점심", variant: "secondary" },
  AFTER: { label: "수업 종료", variant: "dashed" },
};

export const NO_CLASS_REASON: Record<string, string> = {
  not_class_day: "수업 요일이 아니에요",
  public_holiday: "공휴일이에요",
  closed_day: "휴강일이에요",
};

/** 현재 상태 배지 (T69 ⑤, F170 ③) */
export const STATUS: Record<LiveStatus, { label: string; variant: Variant }> = {
  NO_CLASS: { label: "수업 없음", variant: "dashed" },
  PAUSED: { label: "감시 제외", variant: "secondary" },
  NOT_ENTERED: { label: "미입실", variant: "destructive" },
  ENTERED: { label: "입실 완료", variant: "info" },
  READY: { label: "수강 준비 완료", variant: "success" },
  ATTENDING: { label: "수강중", variant: "success" },
  ON_BREAK: { label: "휴식중", variant: "warning" },
  LUNCH: { label: "점심", variant: "secondary" },
  ONLINE: { label: "접속중", variant: "info" },
  LEFT: { label: "퇴실", variant: "secondary" },
};

/** 자정부터 분 → "HH:MM" */
export function minuteLabel(minute: number): string {
  return `${String(Math.floor(minute / 60)).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;
}

/** ZEP 입실 마감 (이 시각까지 정시, 다음 분부터 지연) */
export function zepDeadline(zepCheck: string): string {
  return minuteLabel(toMinute(zepCheck) - 1);
}

/** "HH:MM" → 자정부터 분 */
export function toMinute(time: string): number {
  const [h = "0", m = "0"] = time.split(":");
  return Number(h) * 60 + Number(m);
}

export function hhmm(at: string): string {
  return formatKst(at, "HH:mm");
}

/** 두 시각 사이 분 (내림) */
export function minutesBetween(from: string, to: string): number {
  return Math.max(0, Math.floor((new Date(to).getTime() - new Date(from).getTime()) / 60_000));
}

/** 현재 상태 아래 한 줄 */
export function statusDetail(s: LiveStudent, now: string): string | null {
  const since = s.zep_status_since;
  switch (s.zep_status) {
    case "ON_BREAK":
      return since ? `${hhmm(since)}부터 · ${minutesBetween(since, now)}분째` : null;
    case "NOT_ENTERED":
      return null;
    case "PAUSED": {
      if (!s.paused_from) return null;
      const range = `${formatKst(s.paused_from, "M/d")}~${s.paused_until ? formatKst(s.paused_until, "M/d") : ""}`;
      return s.pause_reason ? `${range} · ${s.pause_reason}` : range;
    }
    default:
      return since ? `${hhmm(since)}부터` : null;
  }
}

/** 특이사항 칩 (F170 ③) */
export function noteChips(s: LiveStudent): { label: string; variant: Variant }[] {
  const n = s.notes;
  const chips: { label: string; variant: Variant }[] = [];
  if (n.month_break_warnings > 0)
    chips.push({
      label: `휴식 경고 ${n.month_break_warnings}회`,
      variant: n.month_break_warnings >= 2 ? "destructive" : "warning",
    });
  if (n.pending_checks > 0) chips.push({ label: `확인 필요 ${n.pending_checks}건`, variant: "violet" });
  if (n.nickname_missing || n.duplicate_name) chips.push({ label: "ZEP 닉네임 확인 필요", variant: "info" });
  if (n.discord_missing) chips.push({ label: "Discord ID 확인 필요", variant: "warning" });
  if (n.hrd_unlinked) chips.push({ label: "HRD 연결 확인 필요", variant: "warning" });
  return chips;
}

/** 이름·ZEP 닉네임 검색 (대소문자 무시) */
export function matches(s: LiveStudent, q: string): boolean {
  const key = q.trim().toLowerCase();
  if (!key) return true;
  return s.name.toLowerCase().includes(key) || (s.zep_nickname ?? "").toLowerCase().includes(key);
}

export type LiveFilter = "all" | "pending";

export function filterStudents(live: AttendanceLive, filter: LiveFilter, q: string): LiveStudent[] {
  return live.students.filter((s) => (filter === "pending" ? s.notes.pending_checks > 0 : true) && matches(s, q));
}

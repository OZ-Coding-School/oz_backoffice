import type { BadgeProps } from "@/components/ui/badge";
import { formatKst } from "@/lib/datetime";

import type { AttendanceLive, HrdStatus, LivePhase, LiveStatus, LiveStudent } from "./api";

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

/** ZEP 수강 상태 배지 (T92 ②) */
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

/** HRD-Net 출결 상태 배지 (T92 ①). UNKNOWN은 배지 없이 '—' */
export const HRD_STATUS: Record<Exclude<HrdStatus, "UNKNOWN">, { label: string; variant: Variant }> = {
  NO_CLASS: { label: "수업 없음", variant: "dashed" },
  PAUSED: { label: "감시 제외", variant: "secondary" },
  VACATION: { label: "휴가", variant: "info" },
  OUTING: { label: "외출", variant: "warning" },
  NOT_ENTERED: { label: "미입실", variant: "destructive" },
  ENTERED: { label: "정상 입실", variant: "success" },
  LATE: { label: "지각", variant: "warning" },
  EARLY_LEAVE: { label: "조퇴", variant: "warning" },
  ABSENT: { label: "결석", variant: "destructive" },
  NOT_CHECKED_OUT: { label: "미퇴실", variant: "destructive" },
  ATTENDED: { label: "정상 출석", variant: "success" },
};

/** 감시 제외 기간·사유 */
function pauseDetail(s: LiveStudent, withReason = true): string | null {
  if (s.vacation) return "휴가"; // 승인된 휴가 날 자동 감시 제외 (V18)
  if (!s.paused_from) return null;
  const range = `${formatKst(s.paused_from, "M/d")}~${s.paused_until ? formatKst(s.paused_until, "M/d") : ""}`;
  return withReason && s.pause_reason ? `${range} · ${s.pause_reason}` : range;
}

/** HRD-Net 출결 상태 아래 한 줄 */
export function hrdDetail(s: LiveStudent): string | null {
  switch (s.hrd_status) {
    case "UNKNOWN":
      return s.notes.hrd_unlinked ? "HRD 미연결" : "HRD 조회 전";
    case "PAUSED":
      return pauseDetail(s, false);
    case "NOT_ENTERED":
      return "입실 QR 없음";
    case "NOT_CHECKED_OUT":
      return "퇴실 QR 없음";
    case "EARLY_LEAVE":
    case "ATTENDED":
      return s.hrd_exit_time ? `${s.hrd_exit_time} 퇴실` : null;
    case "ABSENT":
      return s.hrd_entry_time ? `${s.hrd_entry_time} 입실` : "입실 없음";
    default:
      return s.hrd_entry_time ? `${s.hrd_entry_time} 입실` : null;
  }
}

/** 자정부터 분 → "HH:MM" */
export function minuteLabel(minute: number): string {
  return `${String(Math.floor(minute / 60)).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;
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

/** ZEP 수강 상태 아래 한 줄 */
export function statusDetail(s: LiveStudent, now: string): string | null {
  const since = s.zep_status_since;
  switch (s.zep_status) {
    case "ON_BREAK":
      return since ? `${hhmm(since)}부터 · ${minutesBetween(since, now)}분째` : null;
    case "NOT_ENTERED":
      return s.zep_entered_at ? null : "오늘 접속 없음";
    case "PAUSED":
      return pauseDetail(s);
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
  if (n.pending_checks > 0) chips.push({ label: "경고 결정 대기", variant: "violet" });
  if (n.no_checkout) chips.push({ label: "전날 미퇴실", variant: "destructive" });
  if (n.outing_target) chips.push({ label: "외출 처리 대상", variant: "destructive" });
  if (n.absence_target) chips.push({ label: "결석 처리 대상", variant: "destructive" });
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
  return live.students.filter((s) => (filter === "pending" ? s.needs_check : true) && matches(s, q));
}

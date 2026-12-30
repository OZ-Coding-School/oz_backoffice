import type { VacationSummary } from "./api";
import { formatKstDay } from "@/lib/datetime";

/** "2026-12-30" → 그날 한국 정오 (시간대가 달라도 날짜가 어긋나지 않게) */
export function dayDate(key: string): Date {
  return new Date(`${key}T12:00:00+09:00`);
}

/** "2026-12-30" → "12/30(수)" */
export function dayLabel(key: string): string {
  return formatKstDay(dayDate(key));
}

/** "12/30(수) ~ 12/31(목)" (하루면 한 번) */
export function rangeLabel(start: string, end: string): string {
  return start === end ? dayLabel(start) : `${dayLabel(start)} ~ ${dayLabel(end)}`;
}

/** 달력 날짜 수 (시작·종료 포함) */
export function calendarDays(start: string, end: string): number {
  return Math.round((dayDate(end).getTime() - dayDate(start).getTime()) / 86_400_000) + 1;
}

/** 고른 날을 시작·종료로 (V19 ④): 처음 누르면 시작, 다음에 누른 날이 시작보다 빠르면 새 시작 */
export function pickDay(
  current: { start: string | null; end: string | null },
  day: string,
): { start: string; end: string | null } {
  const { start, end } = current;
  if (!start || end) return { start: day, end: null };
  if (day < start) return { start: day, end: null };
  return { start, end: day };
}

/** 고른 기간의 훈련일 수 = 차감 예정 휴가 (V19 ④). 현황의 고를 수 있는 날은 훈련일만 담는다 */
export function chargedDays(summary: Pick<VacationSummary, "selectable_days">, start: string, end: string): number {
  return summary.selectable_days.filter((d) => d.date >= start && d.date <= end).length;
}

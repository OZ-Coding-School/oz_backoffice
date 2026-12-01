import { formatKst } from "@/lib/datetime";

/** "2026-11" + n달 → "2026-12" */
export function addMonths(month: string, delta: number): string {
  const [year, m] = month.split("-").map(Number) as [number, number];
  const index = year * 12 + (m - 1) + delta;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
}

/** 처음 보여 줄 달: 지난달 (KST, F104) */
export function defaultMonth(now: number): string {
  return addMonths(formatKst(now, "yyyy-MM"), -1);
}

/** 집계 때 건너뛴 세션의 사유 (A110) */
export const SKIP_REASONS: Record<string, string> = {
  assignment_not_found: "세션 날짜에 유효한 기수 배정이 없음",
  contract_terms_not_found: "근거 계약의 정산 조건이 없음",
};

/** "2026-11" 형식인지 */
export const MONTH_PATTERN = /^\d{4}-(0[1-9]|1[0-2])$/;

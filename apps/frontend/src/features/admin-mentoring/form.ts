import { z } from "zod";

import type { BlockTime, BlockTimeBody, MentoringSettings, SettingsBody } from "./api";

/** 30분 단위 시각. 금지 시간대 끝은 24:00까지 (A131) */
const slots = (from: number, to: number) =>
  Array.from({ length: to - from + 1 }, (_, i) => {
    const m = (from + i) * 30;
    return `${String(Math.floor(m / 60)).padStart(2, "0")}:${m % 60 ? "30" : "00"}`;
  });
export const START_TIMES = slots(0, 47); // 00:00 ~ 23:30
export const BLOCK_END_TIMES = slots(1, 48); // 00:30 ~ 24:00

/** 금지 시간대 적용 날 (A131) */
export const BLOCK_DAYS = [
  { value: "EVERYDAY", label: "매일" },
  { value: "WEEKDAY", label: "평일" },
  { value: "WEEKEND_HOLIDAY", label: "주말·공휴일" },
] as const;
export type BlockDays = (typeof BLOCK_DAYS)[number]["value"];
export function blockDaysLabel(days: BlockDays): string {
  return BLOCK_DAYS.find((d) => d.value === days)?.label ?? days;
}

export const REASON_MAX_LENGTH = 200;

/** 기수 멘토링 설정 입력 (A34). 기본 지급 시간(A130)·운영시간(A131)은 없앴다 */
export const settingsSchema = z
  .object({
    allow1on1: z.boolean(),
    allowTeam: z.boolean(),
    duration: z.enum(["30", "60"]),
    pending: z.enum(["1", "2", "3"]),
    lead: z.enum(["6", "12", "24"]),
  })
  .superRefine((v, ctx) => {
    if (!v.allow1on1 && !v.allowTeam)
      ctx.addIssue({ code: "custom", path: ["allow1on1"], message: "1:1과 팀 멘토링 중 하나 이상을 허용해 주세요." });
  });

export type SettingsForm = z.infer<typeof settingsSchema>;

/** 저장한 설정 → 입력값. 아직 없으면 백엔드 기본값(1:1만, A34) */
export function settingsForm(s: MentoringSettings | null): SettingsForm {
  return {
    allow1on1: s ? s.allow_1_on_1 : true,
    allowTeam: s?.allow_team_mentoring ?? false,
    duration: String(s?.allowed_duration ?? 30) as SettingsForm["duration"],
    pending: String(s?.max_pending_requests ?? 1) as SettingsForm["pending"],
    lead: String(s?.min_lead_hours ?? 24) as SettingsForm["lead"],
  };
}

export function settingsBody(v: SettingsForm): SettingsBody {
  return {
    allow_1_on_1: v.allow1on1,
    allow_team_mentoring: v.allowTeam,
    allowed_duration: Number(v.duration) as SettingsBody["allowed_duration"],
    max_pending_requests: Number(v.pending),
    min_lead_hours: Number(v.lead) as SettingsBody["min_lead_hours"],
  };
}

const DATE = /^\d{4}-\d{2}-\d{2}$/;

/** 금지 시간대 입력 (A131): 기간(시작~끝 날짜)·적용 날·시각(시작~끝, 24:00까지)·사유 */
export const blockSchema = z
  .object({
    periodStart: z.string().regex(DATE, "날짜를 골라 주세요."),
    periodEnd: z.string().regex(DATE, "날짜를 골라 주세요."),
    days: z.enum(["EVERYDAY", "WEEKDAY", "WEEKEND_HOLIDAY"]),
    startTime: z.string(),
    endTime: z.string(),
    reason: z.string().trim().max(REASON_MAX_LENGTH, `사유는 ${REASON_MAX_LENGTH}자까지 적을 수 있어요.`),
  })
  .superRefine((v, ctx) => {
    if (DATE.test(v.periodStart) && DATE.test(v.periodEnd) && v.periodEnd < v.periodStart)
      ctx.addIssue({ code: "custom", path: ["periodEnd"], message: "끝 날짜는 시작 날짜와 같거나 뒤여야 해요." });
    if (v.endTime <= v.startTime)
      ctx.addIssue({ code: "custom", path: ["endTime"], message: "끝 시각은 시작보다 뒤여야 해요." });
  });

export type BlockForm = z.infer<typeof blockSchema>;

/** 새 금지 시간대는 기간을 기수 기간으로 미리 채운다 (A131) */
export function blockForm(b: BlockTime | null, cohort?: { start_date: string; end_date: string }): BlockForm {
  return {
    periodStart: b?.period_start ?? cohort?.start_date ?? "",
    periodEnd: b?.period_end ?? cohort?.end_date ?? "",
    days: b?.days ?? "EVERYDAY",
    startTime: b?.start_time ?? "00:00",
    endTime: b?.end_time ?? "10:00",
    reason: b?.reason ?? "",
  };
}

export function blockBody(v: BlockForm): BlockTimeBody {
  return {
    period_start: v.periodStart,
    period_end: v.periodEnd,
    days: v.days,
    start_time: v.startTime,
    end_time: v.endTime,
    reason: v.reason.trim() || null,
  };
}

/** "11/01 ~ 12/20 · 평일 09:00 ~ 18:00" */
export function blockLabel(
  b: Pick<BlockTime, "period_start" | "period_end" | "start_time" | "end_time" | "days">,
): string {
  const md = (k: string) => `${k.slice(5, 7)}/${k.slice(8, 10)}`;
  return `${md(b.period_start)} ~ ${md(b.period_end)} · ${blockDaysLabel(b.days)} ${b.start_time} ~ ${b.end_time}`;
}

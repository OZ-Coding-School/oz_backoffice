import { z } from "zod";

import type { AttendanceSettings, AttendanceSettingsFields } from "./api";

const TIME = /^([01]\d|2[0-3]):[0-5]\d$|^24:00$/;
const time = z.string().regex(TIME, "00:00~24:00 형식으로 넣어 주세요.");

/** 출결 설정 폼 (T19·T45·T58). 시각 규칙의 최종 판정은 서버(저장·미리 계산 422) */
export const settingsSchema = z.object({
  slackAlerts: z.boolean(),
  studentDm: z.boolean(),
  zepChannel: z.string().nullable(),
  bootcampChannel: z.string().nullable(),
  classDays: z.array(z.number().int().min(1).max(7)).min(1, "수업 요일을 하나 이상 골라 주세요."),
  entry: time,
  exit: time,
  lunchStart: time,
  lunchEnd: time,
  checkoutDeadline: z.number().int().min(0),
  lateGrace: z.number({ error: "분을 넣어 주세요." }).int().min(0, "0분 이상이에요.").max(600, "600분까지예요."),
  breakLimit: z.enum(["10", "15", "20", "25", "30"]),
  closedDays: z.array(z.string()),
});
export type SettingsForm = z.infer<typeof settingsSchema>;

export function settingsForm(s: AttendanceSettings): SettingsForm {
  return {
    slackAlerts: s.slack_alerts_enabled,
    studentDm: s.student_dm_enabled,
    zepChannel: s.zep_log_channel_id ?? null,
    bootcampChannel: s.bootcamp_slack_channel_id ?? null,
    classDays: [...s.class_days].sort(),
    entry: s.entry_time,
    exit: s.exit_time,
    lunchStart: s.lunch_start_time,
    lunchEnd: s.lunch_end_time,
    checkoutDeadline: s.checkout_deadline_minutes,
    lateGrace: s.late_grace_minutes,
    breakLimit: breakLimitOf(s.break_limit_minutes),
    closedDays: [...s.closed_days].sort(),
  };
}

function breakLimitOf(minutes: number): SettingsForm["breakLimit"] {
  const v = String(minutes);
  return v === "10" || v === "15" || v === "25" || v === "30" ? v : "20";
}

/** 기수 설정 칸 (과정 알림 채널은 따로 저장한다) */
export function settingsFields(v: SettingsForm): AttendanceSettingsFields {
  return {
    slack_alerts_enabled: v.slackAlerts,
    student_dm_enabled: v.studentDm,
    zep_log_channel_id: v.zepChannel,
    class_days: [...v.classDays].sort(),
    entry_time: v.entry,
    exit_time: v.exit,
    late_grace_minutes: v.lateGrace,
    checkout_deadline_minutes: v.checkoutDeadline,
    lunch_start_time: v.lunchStart,
    lunch_end_time: v.lunchEnd,
    closed_days: [...v.closedDays].sort(),
    break_limit_minutes: Number(v.breakLimit),
  };
}

/** "HH:MM" + 분 → "HH:MM" (24:00까지) */
export function addMinutes(t: string, minutes: number): string {
  const total = Math.min(Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5)) + minutes, 24 * 60);
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

/** 퇴실 마감 선택지 (종료 후 분). 저장된 값이 목록에 없으면 함께 넣는다 */
export function checkoutOptions(current: number): number[] {
  const base = [0, 10, 20, 30, 40, 50, 60, 90, 120];
  return base.includes(current) ? base : [...base, current].sort((a, b) => a - b);
}

/** 시각 칸 형식이 모두 맞을 때만 미리 계산을 부른다 */
export function timesValid(v: SettingsForm): boolean {
  return [v.entry, v.exit, v.lunchStart, v.lunchEnd].every((t) => TIME.test(t)) && Number.isInteger(v.lateGrace);
}

/** "470분" → "7시간 50분" */
export function hoursLabel(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return [h ? `${h}시간` : "", m ? `${m}분` : ""].filter(Boolean).join(" ") || "0분";
}

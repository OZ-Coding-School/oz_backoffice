import { z } from "zod";

import type { AttendanceSettings, AttendanceSettingsFields, CopyValues, DmKind, SlackAlertKind } from "./api";

const TIME = /^([01]\d|2[0-3]):[0-5]\d$|^24:00$/;
const time = z.string().regex(TIME, "00:00~24:00 형식으로 넣어 주세요.");

/** 출결 설정 폼 (T19·T45·T58·T80). 시각 규칙의 최종 판정은 서버(저장·미리 계산 422) */
export const settingsSchema = z.object({
  slackAlerts: z.boolean(),
  studentDm: z.boolean(),
  /** 꺼 둔 알림 종류 (T91 ①). 전체 스위치와 따로 저장한다 */
  slackKindsOff: z.array(z.string()),
  dmKindsOff: z.array(z.string()),
  zepChannel: z.string().nullable(),
  bootcampChannel: z.string().nullable(),
  classDays: z.array(z.number().int().min(1).max(7)).min(1, "수업 요일을 하나 이상 골라 주세요."),
  entry: time,
  exit: time,
  lunchStart: time,
  lunchEnd: time,
  breakLimit: z.enum(["10", "15", "20", "25", "30"]),
  closedDays: z.array(z.string()),
});
export type SettingsForm = z.infer<typeof settingsSchema>;

export function settingsForm(s: AttendanceSettings): SettingsForm {
  return {
    slackAlerts: s.slack_alerts_enabled,
    studentDm: s.student_dm_enabled,
    slackKindsOff: [...s.slack_alert_kinds_off].sort(),
    dmKindsOff: [...s.dm_kinds_off].sort(),
    zepChannel: s.zep_log_channel_id ?? null,
    bootcampChannel: s.bootcamp_slack_channel_id ?? null,
    classDays: [...s.class_days].sort(),
    entry: s.entry_time,
    exit: s.exit_time,
    lunchStart: s.lunch_start_time,
    lunchEnd: s.lunch_end_time,
    breakLimit: breakLimitOf(s.break_limit_minutes),
    closedDays: [...s.closed_days].sort(),
  };
}

/** 이전 기수 설정을 지금 폼에 채운다. ZEP 로그 채널·과정 알림 채널·휴강일은 그대로 둔다 (T90 ②) */
export function applyCopy(current: SettingsForm, c: CopyValues): SettingsForm {
  return {
    ...current,
    slackAlerts: c.slack_alerts_enabled,
    studentDm: c.student_dm_enabled,
    slackKindsOff: [...c.slack_alert_kinds_off].sort(),
    dmKindsOff: [...c.dm_kinds_off].sort(),
    classDays: [...c.class_days].sort(),
    entry: c.entry_time,
    exit: c.exit_time,
    lunchStart: c.lunch_start_time,
    lunchEnd: c.lunch_end_time,
    breakLimit: breakLimitOf(c.break_limit_minutes),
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
    // 폼 값은 서버가 준 종류 이름에서만 나온다
    slack_alert_kinds_off: [...v.slackKindsOff].sort() as SlackAlertKind[],
    dm_kinds_off: [...v.dmKindsOff].sort() as DmKind[],
    zep_log_channel_id: v.zepChannel,
    class_days: [...v.classDays].sort(),
    entry_time: v.entry,
    exit_time: v.exit,
    lunch_start_time: v.lunchStart,
    lunch_end_time: v.lunchEnd,
    closed_days: [...v.closedDays].sort(),
    break_limit_minutes: Number(v.breakLimit),
  };
}

/** 시각 칸 형식이 모두 맞을 때만 미리 계산을 부른다 */
export function timesValid(v: SettingsForm): boolean {
  return [v.entry, v.exit, v.lunchStart, v.lunchEnd].every((t) => TIME.test(t));
}

/** "470분" → "7시간 50분" */
export function hoursLabel(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return [h ? `${h}시간` : "", m ? `${m}분` : ""].filter(Boolean).join(" ") || "0분";
}

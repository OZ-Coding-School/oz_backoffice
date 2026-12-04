import { formatKst } from "@/lib/datetime";

import type { BotTaskCreate, BotTaskDetail, BotTaskUpdate, CohortStage, TaskKind } from "./bot-tasks";
import type { UserVariable } from "./message-templates";
import { DEFAULT_PICK, fromCron, pickError, toCron, type RepeatPick } from "./schedule";

/** 위저드 단계 (F127): 종류 → 일정 → 내용 → 대상 → 확인. 수정은 종류를 뺀다 */
export type WizardStep = "kind" | "schedule" | "content" | "targets" | "review";
export const STEP_LABELS: Record<WizardStep, string> = {
  kind: "종류",
  schedule: "일정",
  content: "내용",
  targets: "대상",
  review: "확인",
};
export const WIZARD_STEPS: WizardStep[] = ["kind", "schedule", "content", "targets", "review"];

export interface TargetDraft {
  cohortId: string;
  values: Record<string, string>;
}

export interface TaskDraft {
  kind: TaskKind | null;
  name: string;
  description: string;
  scheduleType: "CRON" | "ONCE";
  repeat: RepeatPick;
  /** 수정: 고를 수 없는 기존 반복 일정을 그대로 둔다 */
  keepCron: boolean;
  onceDate: string;
  onceTime: string;
  /** 1회 메시지를 등록하면서 바로 보낸다 */
  sendNow: boolean;
  source: "template" | "direct";
  templateId: string | null;
  /** 템플릿의 변수 선언·범위 (수정은 작업에 복사된 값) */
  variables: UserVariable[];
  scopeBootcampId: string | null;
  scopeCohortId: string | null;
  body: string;
  channelName: string;
  resultChannelName: string;
  taskValues: Record<string, string>;
  stages: CohortStage[];
  sendUntil: string;
  targets: TargetDraft[];
  guildId: string;
  isActive: boolean;
}

export function emptyDraft(now: number): TaskDraft {
  return {
    kind: null,
    name: "",
    description: "",
    scheduleType: "CRON",
    repeat: DEFAULT_PICK,
    keepCron: false,
    onceDate: formatKst(now, "yyyy-MM-dd"),
    onceTime: "10:00",
    sendNow: false,
    source: "template",
    templateId: null,
    variables: [],
    scopeBootcampId: null,
    scopeCohortId: null,
    body: "",
    channelName: "",
    resultChannelName: "",
    taskValues: {},
    stages: [],
    sendUntil: "",
    targets: [],
    guildId: "",
    isActive: true,
  };
}

export function draftOf(t: BotTaskDetail, now: number): TaskDraft {
  const picked = fromCron(t.cron_expression);
  const at = t.once_scheduled_at;
  return {
    ...emptyDraft(now),
    kind: t.target_type === "ALUMNI" ? "ALUMNI" : t.task_type,
    name: t.name,
    description: t.description ?? "",
    scheduleType: t.schedule_type,
    repeat: picked ?? DEFAULT_PICK,
    keepCron: t.schedule_type === "CRON" && !picked,
    onceDate: at ? formatKst(at, "yyyy-MM-dd") : formatKst(now, "yyyy-MM-dd"),
    onceTime: at ? formatKst(at, "HH:mm") : "10:00",
    source: t.template_id ? "template" : "direct",
    templateId: t.template_id,
    variables: t.message_variables,
    scopeBootcampId: t.template_bootcamp_id,
    scopeCohortId: t.template_cohort_id,
    body: t.message_body ?? "",
    channelName: t.target_channel_name ?? "",
    resultChannelName: t.result_channel_name ?? "",
    taskValues: t.message_values ?? {},
    stages: t.send_stages ?? [],
    sendUntil: t.send_until ?? "",
    isActive: t.is_active,
  };
}

export const isMessage = (d: Pick<TaskDraft, "kind">) => d.kind === "RESERVATION_MESSAGE";
/** 대상 단계에 기수 단계·종료일이 있는 반복 메시지 */
export const isRepeatMessage = (d: Pick<TaskDraft, "kind" | "scheduleType">) =>
  isMessage(d) && d.scheduleType === "CRON";

export const onceAt = (d: Pick<TaskDraft, "onceDate" | "onceTime">) => `${d.onceDate}T${d.onceTime}:00+09:00`;

/** 단계 목록: 수정은 종류가 없고, 대상은 반복 메시지(기수 단계)만 */
export function stepsOf(d: TaskDraft, editing: boolean): WizardStep[] {
  if (!editing) return WIZARD_STEPS;
  return WIZARD_STEPS.filter((s) => s !== "kind" && (s !== "targets" || isRepeatMessage(d)));
}

/** 수정: 1회 시각을 그대로 두면 지난 시각이어도 다른 칸은 고칠 수 있다 */
function unchangedOnce(d: TaskDraft, original?: BotTaskDetail): boolean {
  const at = original?.once_scheduled_at;
  return original?.schedule_type === "ONCE" && !!at && Date.parse(at) === Date.parse(onceAt(d));
}

const required = (vars: UserVariable[], input: "TASK" | "COHORT", values: Record<string, string>) =>
  vars.filter((v) => v.input === input && !v.default && !values[v.name]?.trim()).map((v) => v.name);

/** 단계별 입력 확인 (나머지는 서버가 검사하고 문구를 그대로 보여 준다) */
export function stepProblems(step: WizardStep, d: TaskDraft, now: number, original?: BotTaskDetail): string[] {
  const editing = !!original;
  const out: string[] = [];
  if (step === "kind" && !d.kind) out.push("작업 종류를 고르세요.");
  if (step === "schedule") {
    if (d.scheduleType === "CRON" && !d.keepCron) {
      const e = pickError(d.repeat);
      if (e) out.push(e);
    }
    if (d.scheduleType === "ONCE" && !d.sendNow) {
      if (!d.onceDate || !/^\d{2}:\d{2}$/.test(d.onceTime)) out.push("날짜와 시각을 고르세요.");
      else if (Date.parse(onceAt(d)) <= now && !unchangedOnce(d, original)) out.push("지금보다 뒤의 시각을 고르세요.");
    }
  }
  if (step === "content") {
    if (!d.name.trim()) out.push("이름을 입력하세요.");
    if (isMessage(d)) {
      if (!editing && d.source === "template" && !d.templateId) out.push("템플릿을 고르세요.");
      if (!d.body.trim()) out.push("본문을 입력하세요.");
      else if (d.body.length > 2000) out.push("본문은 2,000자까지예요.");
      if (!d.channelName.trim()) out.push("보낼 채널 이름을 입력하세요.");
      const missing = required(d.variables, "TASK", d.taskValues);
      if (missing.length) out.push(`작업 공통 값을 입력하세요: ${missing.join(", ")}`);
    }
  }
  if (step === "targets") {
    if (d.kind === "ALUMNI" && !d.guildId) out.push("대상 서버를 고르세요.");
    if (isRepeatMessage(d) && d.stages.length === 0) out.push("보낼 기수 단계를 하나 이상 고르세요.");
    if (d.sendNow && d.targets.length === 0) out.push("즉시 발송하려면 대상 기수를 하나 이상 고르세요.");
    if (isMessage(d)) {
      for (const t of d.targets) {
        const missing = required(d.variables, "COHORT", t.values);
        if (missing.length) {
          out.push(`기수별 값을 입력하세요: ${missing.join(", ")}`);
          break;
        }
      }
    }
  }
  return out;
}

const text = (v: string) => v.trim() || null;
const values = (v: Record<string, string>) => {
  const kept = Object.fromEntries(Object.entries(v).filter(([, x]) => x.trim()));
  return Object.keys(kept).length ? kept : null;
};

function schedule(d: TaskDraft, cron: string | null) {
  if (d.scheduleType === "CRON")
    return { schedule_type: "CRON" as const, cron_expression: cron, once_scheduled_at: null };
  return { schedule_type: "ONCE" as const, cron_expression: null, once_scheduled_at: d.sendNow ? null : onceAt(d) };
}

function messageFields(d: TaskDraft) {
  const repeat = d.scheduleType === "CRON";
  return {
    message_body: d.body,
    target_channel_name: d.channelName.trim(),
    message_values: values(d.taskValues),
    send_stages: repeat ? d.stages : null,
    send_until: repeat ? text(d.sendUntil) : null,
  };
}

/** 등록 요청 */
export function createBody(d: TaskDraft): BotTaskCreate {
  const kind = d.kind ?? "ROLE_AUTOMATION";
  const base = {
    name: d.name.trim(),
    description: text(d.description),
    task_type: kind === "RESERVATION_MESSAGE" ? ("RESERVATION_MESSAGE" as const) : ("ROLE_AUTOMATION" as const),
    target_type: kind === "ALUMNI" ? ("ALUMNI" as const) : ("COHORT" as const),
    ...schedule(d, toCron(d.repeat)),
    is_active: d.isActive,
    send_immediately: isMessage(d) && d.scheduleType === "ONCE" && d.sendNow,
  };
  if (kind === "ALUMNI") {
    return {
      ...base,
      result_channel_name: text(d.resultChannelName),
      guild_target: { guild_id: d.guildId, is_active: true, result_disabled: false },
    };
  }
  const targets = d.targets.map((t) => ({
    cohort_id: t.cohortId,
    is_active: true,
    result_disabled: false,
    ...(kind === "RESERVATION_MESSAGE" ? { values: values(t.values) } : {}),
  }));
  if (kind === "ROLE_AUTOMATION") return { ...base, result_channel_name: text(d.resultChannelName), targets };
  return {
    ...base,
    ...messageFields(d),
    ...(d.source === "template" && d.templateId ? { template_id: d.templateId } : {}),
    targets,
  };
}

/** 수정 요청: 일정은 바뀌었을 때만 보낸다(지난 1회 작업도 다른 칸은 고칠 수 있게) */
export function updateBody(d: TaskDraft, t: BotTaskDetail): BotTaskUpdate {
  const cron = d.keepCron ? t.cron_expression : toCron(d.repeat);
  const next = schedule(d, cron);
  const scheduleChanged =
    next.schedule_type !== t.schedule_type ||
    next.cron_expression !== (t.cron_expression ?? null) ||
    (next.once_scheduled_at !== null &&
      (!t.once_scheduled_at || Date.parse(next.once_scheduled_at) !== Date.parse(t.once_scheduled_at)));
  return {
    name: d.name.trim(),
    description: text(d.description),
    ...(scheduleChanged ? next : {}),
    ...(isMessage(d) ? messageFields(d) : { result_channel_name: text(d.resultChannelName) }),
  };
}

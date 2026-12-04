import { infiniteQueryOptions, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type BotTaskListItem = components["schemas"]["DiscordBotTaskListItem"];
export type BotTaskDetail = components["schemas"]["DiscordBotTaskDetailResponse"];
export type BotTaskType = components["schemas"]["BotTaskType"];
export type TaskTarget = components["schemas"]["DiscordTaskTargetResponse"];
export type GuildTarget = components["schemas"]["DiscordGuildTargetResponse"];
export type TargetStatus = components["schemas"]["TargetStatus"];
export type CohortStage = components["schemas"]["CohortStage"];
export type Execution = components["schemas"]["DiscordExecutionResponse"];
export type ExecutionStatus = components["schemas"]["ExecutionStatus"];
export type FailureCategory = components["schemas"]["FailureCategory"];
export type TaskKindCounts = components["schemas"]["DiscordBotTaskKindCounts"];
export type BotTaskCreate = components["schemas"]["DiscordBotTaskCreateRequest"];
export type BotTaskUpdate = components["schemas"]["DiscordBotTaskUpdateRequest"];

/** 목록 탭 (F126): 역할부여(기수 대상) · 예약 메시지 · 수료생 서버 */
export type TaskKind = keyof TaskKindCounts;
export const KIND_ORDER: TaskKind[] = ["ROLE_AUTOMATION", "RESERVATION_MESSAGE", "ALUMNI"];
export const KIND_LABELS: Record<TaskKind, string> = {
  ROLE_AUTOMATION: "역할부여",
  RESERVATION_MESSAGE: "예약 메시지",
  ALUMNI: "수료생 서버",
};
export const KIND_VARIANT = { ROLE_AUTOMATION: "info", RESERVATION_MESSAGE: "violet", ALUMNI: "warning" } as const;

export function taskKind(t: Pick<BotTaskListItem, "task_type" | "target_type">): TaskKind {
  if (t.target_type === "ALUMNI") return "ALUMNI";
  return t.task_type;
}

/** 탭 → 목록 필터 */
function kindQuery(kind: TaskKind | undefined) {
  if (kind === "ALUMNI") return { target_type: "ALUMNI" as const };
  if (kind === "ROLE_AUTOMATION") return { task_type: kind, target_type: "COHORT" as const };
  if (kind === "RESERVATION_MESSAGE") return { task_type: kind };
  return {};
}

export const TARGET_STATUS_LABELS: Record<TargetStatus, string> = {
  WAITING: "대기",
  IN_PROGRESS: "진행 중",
  ENDED: "종료",
};
export const STAGE_LABELS: Record<CohortStage, string> = {
  PREPARING: "준비",
  RECRUITING: "모집·베이스캠프",
  IN_PROGRESS: "진행 중",
  FINISHED: "종료",
};
export const EXECUTION_STATUS_LABELS: Record<ExecutionStatus, string> = {
  PENDING: "대기",
  IN_PROGRESS: "진행 중",
  COMPLETED: "완료",
  FAILED: "실패",
  CANCELED: "취소",
};
export const EXECUTION_STATUS_VARIANT = {
  PENDING: "secondary",
  IN_PROGRESS: "info",
  COMPLETED: "success",
  FAILED: "destructive",
  CANCELED: "outline",
} as const;
export const FAILURE_CATEGORY_LABELS: Record<FailureCategory, string> = {
  EXPIRED: "만료",
  TIMEOUT: "시간 초과",
  BOT_RESTARTED: "봇 재시작",
  GUILD: "서버",
  PERMISSION: "권한",
  SETTING: "설정",
  EXTERNAL: "외부 서비스",
  UNSUPPORTED: "지원하지 않음",
  UNKNOWN: "알 수 없음",
};

export interface TaskFilter {
  kind?: TaskKind;
  /** 켜짐 필터: true 켜짐 · false 꺼짐 */
  active?: boolean;
  q?: string;
}

const PAGE_SIZE = 50;

export const taskKeys = {
  all: ["admin-discord", "bot-tasks"] as const,
  list: (f: TaskFilter) => ["admin-discord", "bot-tasks", "list", f.kind, f.active, f.q] as const,
  detail: (id: number) => ["admin-discord", "bot-tasks", "detail", id] as const,
  nextRuns: (id: number) => ["admin-discord", "bot-tasks", "next-runs", id] as const,
  executions: (id: number) => ["admin-discord", "bot-tasks", "executions", id] as const,
};

/** 목록 (최근 등록 순). `counts`는 종류·대상 필터만 뺀 탭별 건수 (G28) */
export function tasksQuery(f: TaskFilter) {
  return infiniteQueryOptions({
    queryKey: taskKeys.list(f),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/discord/bot-tasks", {
          params: {
            query: {
              limit: PAGE_SIZE,
              offset: pageParam,
              ...kindQuery(f.kind),
              ...(f.active === undefined ? {} : { is_active: f.active }),
              ...(f.q ? { q: f.q } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
  });
}

export const taskQuery = (id: number) =>
  queryOptions({
    queryKey: taskKeys.detail(id),
    queryFn: () => unwrap(api.GET("/api/v1/admin/discord/bot-tasks/{task_id}", { params: { path: { task_id: id } } })),
  });

/** 일정 기준 다음 실행 5개 (1회는 하나) */
export const nextRunsQuery = (id: number) =>
  queryOptions({
    queryKey: taskKeys.nextRuns(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/bot-tasks/{task_id}/next-runs", { params: { path: { task_id: id } } }),
      ).then((r) => r.items),
  });

/** 이 작업의 최근 실행 20개 */
export const taskExecutionsQuery = (id: number) =>
  queryOptions({
    queryKey: taskKeys.executions(id),
    queryFn: () =>
      unwrap(api.GET("/api/v1/admin/discord/executions", { params: { query: { bot_task_id: id, limit: 20 } } })),
  });

/** 작업 켜기·끄기 */
export function useToggleTask(id: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (isActive: boolean) =>
      unwrap(
        api.PATCH("/api/v1/admin/discord/bot-tasks/{task_id}", {
          params: { path: { task_id: id } },
          body: { is_active: isActive },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: taskKeys.all }),
  });
}

/** 등록 (F127): 대상 기수·대상 서버를 함께 보낸다. 1회 메시지는 등록과 함께 바로 보낼 수 있다 */
export function useCreateTask() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: BotTaskCreate) => unwrap(api.POST("/api/v1/admin/discord/bot-tasks", { body })),
    onSuccess: () => client.invalidateQueries({ queryKey: taskKeys.all }),
  });
}

/** 수정 (F127): 보낸 칸만 바뀐다 (종류·템플릿·변수 선언·대상은 그대로) */
export function useUpdateTask(id: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: BotTaskUpdate) =>
      unwrap(api.PATCH("/api/v1/admin/discord/bot-tasks/{task_id}", { params: { path: { task_id: id } }, body })),
    onSuccess: () => client.invalidateQueries({ queryKey: taskKeys.all }),
  });
}

/** 삭제: 대기·진행 중 실행이 있으면 409 `bot_task_execution_running` */
export function useDeleteTask(id: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      unwrap(api.DELETE("/api/v1/admin/discord/bot-tasks/{task_id}", { params: { path: { task_id: id } } })),
    onSuccess: () => {
      client.removeQueries({ queryKey: taskKeys.detail(id) });
      return client.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

const WEEKDAYS: Record<string, string> = {
  "0": "일",
  "1": "월",
  "2": "화",
  "3": "수",
  "4": "목",
  "5": "금",
  "6": "토",
  "7": "일",
  SUN: "일",
  MON: "월",
  TUE: "화",
  WED: "수",
  THU: "목",
  FRI: "금",
  SAT: "토",
};

/** 요일 칸 → '월·수·금' (범위 `1-5`도 펼친다). 모르는 형식이면 null */
function weekdays(field: string): string | null {
  const order = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];
  const index = (v: string) => (/^\d$/.test(v) ? Number(v) % 7 : order.indexOf(v));
  const days = new Set<number>();
  for (const part of field.toUpperCase().split(",")) {
    const range = /^(\w+)-(\w+)$/.exec(part);
    if (range) {
      const from = /^\d$/.test(range[1] ?? "") ? Number(range[1]) : order.indexOf(range[1] ?? "");
      const to = /^\d$/.test(range[2] ?? "") ? Number(range[2]) : order.indexOf(range[2] ?? "");
      if (from < 0 || to < from || to > 7) return null;
      for (let d = from; d <= to; d++) days.add(d % 7);
    } else {
      if (!WEEKDAYS[part]) return null;
      days.add(index(part));
    }
  }
  // 월요일부터 (일요일은 마지막)
  return [...days]
    .sort((a, b) => ((a + 6) % 7) - ((b + 6) % 7))
    .map((d) => WEEKDAYS[String(d)] ?? "")
    .join("·");
}

/** 숫자 목록 칸 `1,15` · `1-3` → [1, 15] · [1, 2, 3]. 모르는 형식이면 null */
function numbers(field: string, min: number, max: number): number[] | null {
  const out = new Set<number>();
  for (const part of field.split(",")) {
    const range = /^(\d+)-(\d+)$/.exec(part);
    const one = /^\d+$/.test(part) ? Number(part) : null;
    const [from, to] = range ? [Number(range[1]), Number(range[2])] : [one, one];
    if (from === null || to === null || from < min || to > max || to < from) return null;
    for (let n = from; n <= to; n++) out.add(n);
  }
  return [...out].sort((a, b) => a - b);
}

const pad = (n: number) => String(n).padStart(2, "0");
const step = (field: string) => /^\*\/(\d+)$/.exec(field)?.[1];

/** 하루 중 언제: '09:30' · '09:00·13:00' · '매시 30분' · '3시간마다' · '10분마다' · '09~18시 매시 00분'. 모르면 null */
function timeOfDay(min: string, hour: string): { text: string; repeat: boolean } | null {
  const minuteStep = step(min);
  const hourRange = /^(\d+)-(\d+)$/.exec(hour);
  const span = hourRange ? `${pad(Number(hourRange[1]))}~${pad(Number(hourRange[2]))}시 ` : null;
  if (min === "*" && hour === "*") return { text: "1분마다", repeat: true };
  if (minuteStep) {
    if (hour === "*") return { text: `${minuteStep}분마다`, repeat: true };
    return span ? { text: `${span}${minuteStep}분마다`, repeat: true } : null;
  }
  if (!/^\d{1,2}$/.test(min)) return null;
  const m = Number(min);
  if (m > 59) return null;
  if (hour === "*") return { text: `매시 ${pad(m)}분`, repeat: true };
  const hourStep = step(hour);
  if (hourStep) return { text: `${hourStep}시간마다 (${pad(m)}분)`, repeat: true };
  if (span) return { text: `${span}매시 ${pad(m)}분`, repeat: true };
  const hours = numbers(hour, 0, 23);
  if (!hours) return null;
  return { text: hours.map((h) => `${pad(h)}:${pad(m)}`).join("·"), repeat: false };
}

/**
 * 일정 요약 (한국 시간): 비개발자도 읽을 수 있는 말로 풀어 쓴다.
 * `0 10 * * *` → '매일 10:00', `30 9 * * 1-5` → '평일 09:30', `0 9 1 * *` → '매월 1일 09:00'.
 * 풀 수 없는 일정은 '반복 일정'(다음 실행 시각으로 확인).
 */
export function scheduleSummary(
  t: Pick<BotTaskListItem, "schedule_type" | "cron_expression" | "once_scheduled_at">,
  format: (at: string) => string,
): string {
  if (t.schedule_type === "ONCE") return t.once_scheduled_at ? `1회 · ${format(t.once_scheduled_at)}` : "1회";
  const parts = (t.cron_expression ?? "").trim().split(/\s+/);
  const [min, hour, dom, month, dow] = parts;
  const FALLBACK = "반복 일정";
  if (parts.length !== 5 || !min || !hour || !dom || !month || !dow) return FALLBACK;
  const time = timeOfDay(min, hour);
  if (!time) return FALLBACK;

  let day: string | null;
  if (dom === "*" && month === "*" && dow === "*") day = time.repeat ? "" : "매일";
  else if (dom === "*" && month === "*") {
    const days = weekdays(dow);
    day = days === "월·화·수·목·금" ? "평일" : days === "토·일" ? "주말" : days ? `매주 ${days}` : null;
  } else if (dow === "*") {
    const dates = numbers(dom, 1, 31);
    const months = month === "*" ? [] : numbers(month, 1, 12);
    day = dates && months ? `${months.length ? `매년 ${months.join("·")}월` : "매월"} ${dates.join("·")}일` : null;
    if (dom === "*" && months?.length) day = `매년 ${months.join("·")}월 매일`;
  } else day = null;
  if (day === null) return FALLBACK;
  return day ? `${day} ${time.text}` : time.text;
}

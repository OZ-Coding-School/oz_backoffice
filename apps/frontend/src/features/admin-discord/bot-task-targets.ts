import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

import { taskKeys, type Execution, type ExecutionStatus } from "./bot-tasks";

export type TargetUpsert = components["schemas"]["DiscordTaskTargetUpsertRequest"];
export type GuildTargetUpdate = components["schemas"]["DiscordGuildTargetUpdateRequest"];
export type RunOptions = components["schemas"]["DiscordExecutionRequest"];

/** 대상 기수 추가·수정 (F128): 켜짐·기수별 값·채널(비우면 작업의 채널 이름)·결과 남기지 않기 */
export function useSaveTarget(taskId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ cohortId, body }: { cohortId: string; body: TargetUpsert }) =>
      unwrap(
        api.PUT("/api/v1/admin/discord/bot-tasks/{task_id}/cohorts/{cohort_id}", {
          params: { path: { task_id: taskId, cohort_id: cohortId } },
          body,
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: taskKeys.all }),
  });
}

/** 대상 기수 빼기: 대기·진행 중 실행이 있으면 409 */
export function useDeleteTarget(taskId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (cohortId: string) =>
      unwrap(
        api.DELETE("/api/v1/admin/discord/bot-tasks/{task_id}/cohorts/{cohort_id}", {
          params: { path: { task_id: taskId, cohort_id: cohortId } },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: taskKeys.all }),
  });
}

/** 수료생 서버 대상 수정: 켜짐·결과 채널·결과 남기지 않기 */
export function useSaveGuildTarget(taskId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: GuildTargetUpdate) =>
      unwrap(
        api.PATCH("/api/v1/admin/discord/bot-tasks/{task_id}/guild-target", {
          params: { path: { task_id: taskId } },
          body,
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: taskKeys.all }),
  });
}

/** 수동 실행 요청 (F128): 기수 대상은 기수 ID, 수료생 서버 대상은 null. 꺼진 대상도 실행한다 */
export function useRunTask(taskId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ cohortId, options }: { cohortId: string | null; options: RunOptions }) =>
      cohortId
        ? unwrap(
            api.POST("/api/v1/admin/discord/bot-tasks/{task_id}/cohorts/{cohort_id}/executions", {
              params: { path: { task_id: taskId, cohort_id: cohortId } },
              body: options,
            }),
          )
        : unwrap(
            api.POST("/api/v1/admin/discord/bot-tasks/{task_id}/executions", {
              params: { path: { task_id: taskId } },
              body: options,
            }),
          ),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: taskKeys.all }),
        client.invalidateQueries({ queryKey: ["admin-discord", "executions"] }),
      ]),
  });
}

export const isRunning = (s: ExecutionStatus) => s === "PENDING" || s === "IN_PROGRESS";

/** 실행 하나: 대기·진행 중이면 3초마다 다시 조회한다 (확인 창의 진행 보기) */
export const executionQuery = (id: string) =>
  queryOptions({
    queryKey: ["admin-discord", "executions", "detail", id] as const,
    queryFn: () =>
      unwrap(api.GET("/api/v1/admin/discord/executions/{execution_id}", { params: { path: { execution_id: id } } })),
    refetchInterval: (q) => (q.state.data && !isRunning(q.state.data.status) ? false : 3000),
  });

/** 진행 단계 (백엔드 실행기의 stage) */
export const PROGRESS_STAGE_LABELS: Record<string, string> = {
  STARTED: "시작",
  FETCH_ROSTER: "명단 확인",
  APPLY_ROLES: "역할 바꾸는 중",
  UPDATE_AIRTABLE: "에어테이블 기록",
  NOTIFY_DM: "닉네임 안내 DM",
  RESULT_LOG: "결과 남기기",
  RESOLVE_CHANNEL: "채널 찾기",
  SENDING: "보내는 중",
  SENT: "보냄",
};

export interface Progress {
  stage: string;
  done: number | null;
  total: number | null;
}

export function progressOf(e: Pick<Execution, "progress">): Progress | null {
  const p = e.progress;
  if (!p || typeof p.stage !== "string") return null;
  const num = (v: unknown) => (typeof v === "number" ? v : null);
  return { stage: p.stage, done: num(p.done), total: num(p.total) };
}

export function progressText(p: Progress): string {
  const label = PROGRESS_STAGE_LABELS[p.stage] ?? p.stage;
  return p.total !== null ? `${label} ${p.done ?? 0}/${p.total}` : label;
}

/** 역할부여 결과 요약 (집계 칸만, 멤버 목록은 실행 이력 화면 FD-5) */
const ROLE_COUNTS: [string, string][] = [
  ["target_count", "대상"],
  ["matched_count", "매칭"],
  ["granted_count", "역할 부여"],
  ["grant_failed_count", "부여 실패"],
  ["unmatched_count", "매칭 안 됨"],
  ["invalid_nickname_count", "닉네임 형식 오류"],
  ["dm_sent", "DM 보냄"],
  ["dm_failed", "DM 실패"],
];

export function resultLines(e: Pick<Execution, "result">): [string, string][] {
  const r = e.result;
  if (!r) return [];
  if (r.skipped === "out_of_period") return [["결과", "역할부여 기간이 아니라 건너뛰었어요"]];
  if (typeof r.message_id === "string") {
    return [["결과", r.channel_created ? "채널을 만들고 메시지를 보냈어요" : "메시지를 보냈어요"]];
  }
  return ROLE_COUNTS.filter(([k]) => typeof r[k] === "number").map(([k, label]) => [label, `${r[k] as number}명`]);
}

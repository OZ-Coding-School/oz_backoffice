import { infiniteQueryOptions, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";

import { isRunning } from "./bot-task-targets";
import type { ExecutionStatus } from "./bot-tasks";

/** 패널 실행 이력 탭 (F129): 작업 하나의 실행 이력, 상태·기수로 거른다 */
export interface ExecutionFilter {
  taskId: number;
  status?: ExecutionStatus;
  cohortId?: string;
}

const PAGE_SIZE = 20;

export const executionKeys = {
  all: ["admin-discord", "executions"] as const,
  list: (f: ExecutionFilter) => ["admin-discord", "executions", "list", f.taskId, f.status, f.cohortId] as const,
  counts: (taskId: number, cohortId?: string) => ["admin-discord", "executions", "counts", taskId, cohortId] as const,
};

/** 최신순 20건씩 (무한 스크롤). 불러온 것 중 대기·진행 중이 있으면 5초마다 다시 조회한다 */
export function executionsQuery(f: ExecutionFilter) {
  return infiniteQueryOptions({
    queryKey: executionKeys.list(f),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/discord/executions", {
          params: {
            query: {
              bot_task_id: f.taskId,
              limit: PAGE_SIZE,
              offset: pageParam,
              ...(f.status ? { status: f.status } : {}),
              ...(f.cohortId ? { cohort_id: f.cohortId } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
    refetchInterval: (q) => (q.state.data?.pages.some((p) => p.items.some((e) => isRunning(e.status))) ? 5000 : false),
  });
}

/** 상태별 건수 (상태 탭) */
export const executionCountsQuery = (taskId: number, cohortId?: string) =>
  queryOptions({
    queryKey: executionKeys.counts(taskId, cohortId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/executions/status-counts", {
          params: { query: { bot_task_id: taskId, ...(cohortId ? { cohort_id: cohortId } : {}) } },
        }),
      ),
  });

/** 대기 중 실행 취소: 이미 시작했으면 409 `execution_not_cancelable` */
export function useCancelExecution() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.POST("/api/v1/admin/discord/executions/{execution_id}/cancel", { params: { path: { execution_id: id } } }),
      ),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: executionKeys.all }),
        client.invalidateQueries({ queryKey: ["admin-discord", "bot-tasks"] }),
      ]),
  });
}

/** 역할부여 실패 멤버 이유 (백엔드 failed_groups 순서) */
export const MEMBER_GROUP_LABELS: Record<string, string> = {
  grant_failed: "역할 부여 실패",
  unmatched: "명단과 맞지 않음",
  other_cohort: "다른 기수",
  invalid_nickname: "닉네임 형식 오류",
  dm_failed: "DM 실패",
};

export interface MemberGroup {
  key: string;
  label: string;
  members: { name: string; reason: string | null }[];
  more: number;
}

/** 실행 결과의 실패 멤버를 이유별로 (멤버가 있는 이유만) */
export function memberGroups(result: Record<string, unknown> | null): MemberGroup[] {
  const members = result?.members;
  if (!members || typeof members !== "object") return [];
  const truncated = (result.members_truncated ?? {}) as Record<string, unknown>;
  return Object.entries(MEMBER_GROUP_LABELS).flatMap(([key, label]) => {
    const list = (members as Record<string, unknown>)[key];
    if (!Array.isArray(list) || !list.length) return [];
    const more = truncated[key];
    return [
      {
        key,
        label,
        members: list.map((m: { name?: unknown; user_id?: unknown; reason?: unknown }) => ({
          name: typeof m.name === "string" && m.name ? m.name : String(m.user_id ?? ""),
          reason: typeof m.reason === "string" ? m.reason : null,
        })),
        more: typeof more === "number" ? more : 0,
      },
    ];
  });
}

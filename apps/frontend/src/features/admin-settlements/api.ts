import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type AdminSettlement = components["schemas"]["SettlementSummary"];
export type AggregateResult = components["schemas"]["AggregateResponse"];
export type CloseManyResult = components["schemas"]["CloseManyResponse"];
export type UnrecordedSession = components["schemas"]["UnrecordedResponse"];

export const adminSettlementKeys = {
  all: ["admin-settlements"] as const,
  list: (cohortId: string, month: string) => ["admin-settlements", "list", cohortId, month] as const,
};

/** 기수·월 정산서 목록 (A55·A120: 멘토 × 기수 × 세션 시작 월) */
export function cohortSettlementsQuery(cohortId: string, month: string) {
  return queryOptions({
    queryKey: adminSettlementKeys.list(cohortId, month),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements", {
          params: { path: { cohort_id: cohortId }, query: { month } },
        }),
      ),
  });
}

function useInvalidate() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: adminSettlementKeys.all });
}

/** 집계 (DRAFT 다시 계산). 마감된 정산서는 그대로 */
export function useAggregate(cohortId: string) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (month: string) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/aggregate", {
          params: { path: { cohort_id: cohortId } },
          body: { month },
        }),
      ),
    onSuccess: invalidate,
  });
}

/** 일괄 마감 (A121): confirm이 없으면 미제출이 있을 때 마감하지 않고 목록을 돌려준다 */
export function useCloseMany(cohortId: string) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (input: { ids: string[]; confirm: boolean }) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/close", {
          params: { path: { cohort_id: cohortId } },
          body: { settlement_ids: input.ids, confirm: input.confirm },
        }),
      ),
    onSuccess: (result) => (result.applied ? invalidate() : undefined),
  });
}

/** 다시 열기 (A121): 사유 필수 */
export function useReopen(cohortId: string) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (input: { id: string; reason: string }) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/{settlement_id}/reopen", {
          params: { path: { cohort_id: cohortId, settlement_id: input.id } },
          body: { reason: input.reason },
        }),
      ),
    onSuccess: invalidate,
  });
}

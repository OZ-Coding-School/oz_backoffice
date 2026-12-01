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

export type AdminSettlementDetail = components["schemas"]["SettlementDetail"];
export type AdminSettlementItem = components["schemas"]["SettlementItemResponse"];

/** 정산서 명세 (A55·A80) */
export function settlementDetailQuery(cohortId: string, settlementId: string) {
  return queryOptions({
    queryKey: ["admin-settlements", "detail", cohortId, settlementId] as const,
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/{settlement_id}", {
          params: { path: { cohort_id: cohortId, settlement_id: settlementId } },
        }),
      ),
  });
}

/** CSV 선택 열 (A56). 기본 열은 항상 들어간다 */
export const CSV_COLUMNS = [
  { key: "topic", label: "주제" },
  { key: "summary", label: "요약" },
  { key: "recorded_minutes", label: "기록한 진행 시간" },
  { key: "meet_started_at", label: "Meet 실제 시작" },
  { key: "meet_ended_at", label: "Meet 실제 종료" },
] as const;
export type CsvColumn = (typeof CSV_COLUMNS)[number]["key"];

export type CsvTarget = { kind: "month"; month: string } | { kind: "one"; settlementId: string };

/** CSV를 내려받아 브라우저에 저장한다 (F105). 파일 이름은 화면이 정한다 */
export async function downloadSettlementCsv(
  cohortId: string,
  target: CsvTarget,
  columns: readonly CsvColumn[],
  filename: string,
): Promise<void> {
  const picked = columns.length ? columns.join(",") : undefined;
  const result =
    target.kind === "one"
      ? await api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/{settlement_id}/export.csv", {
          params: {
            path: { cohort_id: cohortId, settlement_id: target.settlementId },
            query: picked ? { columns: picked } : {},
          },
          parseAs: "blob",
        })
      : await api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/export.csv", {
          params: {
            path: { cohort_id: cohortId },
            query: { month: target.month, ...(picked ? { columns: picked } : {}) },
          },
          parseAs: "blob",
        });
  if (!result.response.ok || !(result.data instanceof Blob)) throw new Error("csv_download_failed");
  const url = URL.createObjectURL(result.data);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

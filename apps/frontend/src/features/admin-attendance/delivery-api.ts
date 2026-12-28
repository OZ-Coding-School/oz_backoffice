import { infiniteQueryOptions, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type Delivery = components["schemas"]["DeliveryItemResponse"];
export type DeliveryDetail = components["schemas"]["DeliveryDetailResponse"];
export type DeliveryStatus = components["schemas"]["DeliveryStatus"];
export type DeliveryTab = "slack" | "dm";
export type DeliveryFilter = "sent" | "failed" | "cancelled";
export type ReviewAction = components["schemas"]["ReviewAction"];

const PAGE = 30;
const TAB: Record<DeliveryTab, components["schemas"]["DeliveryTab"]> = { slack: "SLACK", dm: "DM" };
const FILTER: Record<DeliveryFilter, components["schemas"]["DeliveryFilter"]> = {
  sent: "SENT",
  failed: "FAILED",
  cancelled: "CANCELLED",
};

export const deliveryKeys = {
  all: (cohortId: string) => ["admin-attendance", "deliveries", cohortId] as const,
  list: (cohortId: string, tab: DeliveryTab, status: DeliveryFilter | undefined, q: string) =>
    ["admin-attendance", "deliveries", cohortId, "list", tab, status ?? "all", q] as const,
  detail: (cohortId: string, id: string) => ["admin-attendance", "deliveries", cohortId, "detail", id] as const,
};

/** 발송 이력 목록 (T97): 최신순·커서, 이 탭의 상태별 건수와 탭별 건수(검색어만 따름) */
export function deliveriesQuery(cohortId: string, tab: DeliveryTab, status: DeliveryFilter | undefined, q: string) {
  return infiniteQueryOptions({
    queryKey: deliveryKeys.list(cohortId, tab, status, q),
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/deliveries", {
          params: {
            path: { cohort_id: cohortId },
            query: {
              tab: TAB[tab],
              status: status ? FILTER[status] : "ALL",
              limit: PAGE,
              ...(q ? { q } : {}),
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

/** 발송 한 건: 보낸 문구·상태 이력·근거 히스토리·확인 처리 */
export function deliveryQuery(cohortId: string, id: string) {
  return queryOptions({
    queryKey: deliveryKeys.detail(cohortId, id),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/deliveries/{delivery_id}", {
          params: { path: { cohort_id: cohortId, delivery_id: id } },
        }),
      ),
  });
}

/** [전달됨]·[다시 보내기] (T97, `attendance.delivery.manage`) */
export function useReviewDelivery(cohortId: string, id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (action: ReviewAction) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/attendance/deliveries/{delivery_id}/review", {
          params: { path: { cohort_id: cohortId, delivery_id: id } },
          body: { action },
        }),
      ),
    onSuccess: (data) => {
      client.setQueryData(deliveryKeys.detail(cohortId, id), data);
      void client.invalidateQueries({ queryKey: deliveryKeys.all(cohortId) });
      // 수강생 출결 상세의 알림 칩도 같은 발송을 보여 준다
      void client.invalidateQueries({ queryKey: ["admin-attendance", "student", cohortId] });
      void client.invalidateQueries({ queryKey: ["admin-attendance", "history", cohortId] });
    },
  });
}

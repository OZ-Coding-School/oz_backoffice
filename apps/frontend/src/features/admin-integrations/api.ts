import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type IntegrationOverview = components["schemas"]["IntegrationOverviewResponse"];
export type IntegrationItem = components["schemas"]["IntegrationItemResponse"];
export type IntegrationKind = IntegrationItem["kind"];
export type IntegrationState = IntegrationItem["state"];

export const integrationsKey = ["admin-integrations"] as const;

/** 외부 연결 6개 (T66): 서버가 점검 결과를 1분 동안 다시 쓰므로 화면도 1분 동안 다시 부르지 않는다 */
export const integrationsQuery = queryOptions({
  queryKey: integrationsKey,
  queryFn: () => unwrap(api.GET("/api/v1/admin/integrations")),
  staleTime: 60_000,
});

/** [다시 점검]: 지금 새로 점검한 결과로 바꾼다 */
export function useRecheckIntegrations() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/admin/integrations/check")),
    onSuccess: (data) => client.setQueryData(integrationsKey, data),
  });
}

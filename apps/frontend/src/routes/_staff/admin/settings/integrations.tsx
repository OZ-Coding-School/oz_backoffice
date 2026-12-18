import { createFileRoute } from "@tanstack/react-router";

import { integrationsQuery } from "@/features/admin-integrations/api";
import { IntegrationsPage } from "@/features/admin-integrations/components/integrations-page";

/** 설정 > 외부 연결 (T66). 최고 관리자만 (서버 403) */
export const Route = createFileRoute("/_staff/admin/settings/integrations")({
  loader: ({ context }) => context.queryClient.prefetchQuery(integrationsQuery),
  component: IntegrationsPage,
});

import { createFileRoute, redirect } from "@tanstack/react-router";

import { requireAccount } from "@/features/auth/guards";
import { sessionQuery } from "@/features/sessions/api";

/** 예전 세션 상세 → 그 세션의 예약 상세 세션 탭 (F103). 세션을 읽어 예약(신청) ID를 찾는다 */
export const Route = createFileRoute("/_member/mentoring/sessions/$sessionId")({
  beforeLoad: async ({ context, location, params }) => {
    await requireAccount(context.queryClient, ["STUDENT"], location);
    const session = await context.queryClient.ensureQueryData(sessionQuery(params.sessionId));
    throw redirect({
      to: "/mentoring/reservations/$requestId",
      params: { requestId: session.request_id },
      replace: true,
    });
  },
});

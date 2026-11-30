import type { BadgeProps } from "@/components/ui/badge";
import { toEpochMs } from "@/lib/datetime";

import type { AdminRequest } from "./team-activity-api";

type Tone = NonNullable<BadgeProps["variant"]>;

/** 운영진 화면의 예약(신청) 상태 (F100·F102): 승인된 예약은 '확정' */
export const RESERVATION_STATUS: Record<AdminRequest["status"], { label: string; badge: Tone }> = {
  PENDING: { label: "승인 대기", badge: "primary" },
  APPROVED: { label: "확정", badge: "success" },
  REJECTED: { label: "반려", badge: "destructive" },
  CANCELED: { label: "취소", badge: "warning" },
};

/** 기록 미제출: 예정 시작이 지났고 기록이 없는 예정·진행 중 세션 (A118) */
export function isUnrecorded(
  session: Pick<NonNullable<AdminRequest["session"]>, "status" | "recorded" | "starts_at"> | null | undefined,
  now: number = Date.now(),
): boolean {
  return (
    !!session &&
    (session.status === "SCHEDULED" || session.status === "IN_PROGRESS") &&
    !session.recorded &&
    toEpochMs(session.starts_at) < now
  );
}

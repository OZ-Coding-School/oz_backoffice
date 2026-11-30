import type { BadgeProps } from "@/components/ui/badge";
import type { MentoringRequest } from "@/features/requests/api";
import { STATUS_STYLE as REQUEST_STATUS } from "@/features/requests/labels";
import { STATUS_STYLE as SESSION_STATUS } from "@/features/sessions/labels";

type Tone = NonNullable<BadgeProps["variant"]>;

/** 예약 색·배지 (F103): 확정된 예약은 세션 상태(예정·진행 중·완료·노쇼·취소)를 따른다 */
export function reservationStyle(request: Pick<MentoringRequest, "status" | "session">): {
  label: string;
  badge: Tone;
  card: string;
  bar: string;
} {
  if (request.status === "APPROVED" && request.session) return SESSION_STATUS[request.session.status];
  return REQUEST_STATUS[request.status];
}

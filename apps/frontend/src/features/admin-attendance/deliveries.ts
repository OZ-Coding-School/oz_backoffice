import type { BadgeProps } from "@/components/ui/badge";

import type { Delivery, DeliveryStatus } from "./delivery-api";
import { DM_NOTICE, SLACK_NOTICE } from "./labels";

type Variant = NonNullable<BadgeProps["variant"]>;

/** 발송 상태 화면 이름 (T97, 앱 전체 공통) */
export const DELIVERY_STATUS: Record<DeliveryStatus, { label: string; variant: Variant }> = {
  PENDING: { label: "전송 대기", variant: "secondary" },
  SENDING: { label: "전송중", variant: "secondary" },
  SENT: { label: "전송 완료", variant: "success" },
  FAILED: { label: "전송 실패", variant: "destructive" },
  UNCERTAIN: { label: "확인 필요", variant: "warning" },
  CANCELLED: { label: "취소됨", variant: "secondary" },
};

/** 알림 종류 배지 색: 휴식 초과는 빨강, 입실 점검·불참 발생은 주황, 결석·외출 처리는 보라, 안내·요약은 파랑.
 * 휴가(V16): 신청·승인은 보라, 취소·반려는 빨강, 취소 처리 완료는 파랑 */
const NOTICE_VARIANT: Record<string, Variant> = {
  BREAK_OVER_LIMIT: "destructive",
  DAILY_BREAK_OVER: "destructive",
  BREAK_OVERUSE: "destructive",
  WARNING_CONFIRMED: "destructive",
  NON_PARTICIPATION: "warning",
  QR_MISSING: "warning",
  ZEP_ABSENT: "warning",
  CAMERA_OFF: "warning",
  ABSENCE_TARGET: "violet",
  OUTING_TARGET: "violet",
  END_SUMMARY: "info",
  BREAK_REMAINING: "info",
  NO_CHECKOUT_SHARE: "secondary",
  NO_CHECKOUT: "secondary",
  VACATION_REQUESTED: "violet",
  VACATION_APPROVED: "violet",
  VACATION_CANCELED: "destructive",
  VACATION_REJECTED: "destructive",
  VACATION_STAFF_CANCELED: "destructive",
  VACATION_REFUNDED: "info",
};

/** 수강생 DM 발송 (출결 DM·휴가 DM) */
export function isDmDelivery(d: Pick<Delivery, "channel">): boolean {
  return d.channel === "DISCORD";
}

export function noticeBadge(d: Pick<Delivery, "channel" | "notice">): { label: string; variant: Variant } {
  const dm = isDmDelivery(d);
  if (!d.notice) return { label: dm ? "수강생 DM" : "Slack 알림", variant: "secondary" };
  const label = (dm ? DM_NOTICE : SLACK_NOTICE)[d.notice] ?? d.notice;
  return { label, variant: NOTICE_VARIANT[d.notice] ?? "secondary" };
}

/** 사람 칸 (T97): Slack 요약은 '김민준 외 N명'·없으면 '없음', 수강생별 발송은 그 수강생 */
export function peopleText(people: string[] | null): string {
  if (people === null) return "—";
  const [first] = people;
  if (first === undefined) return "없음";
  return people.length > 1 ? `${first} 외 ${people.length - 1}명` : first;
}

/** 요약처럼 여러 명이 든 칸은 흐리게 (수강생 한 명이면 굵게) */
export function isSinglePerson(d: Pick<Delivery, "kind" | "people">): boolean {
  return d.kind !== "DAILY_SUMMARY" && (d.people?.length ?? 0) === 1;
}

const ERROR_TEXT: Record<string, string> = {
  lease_expired: "작업이 멈춰 전달 여부를 모름",
  network_error: "연결하지 못함",
  timeout: "응답이 늦어 끊김",
  invalid_response: "알 수 없는 응답",
  unknown_error: "알 수 없는 오류",
  ratelimited: "요청이 많아 거절됨",
  http_429: "요청이 많아 거절됨",
  not_in_channel: "봇이 채널에 없음",
  channel_not_found: "채널을 찾을 수 없음",
  no_channel: "과정 알림 채널이 없음",
  dm_blocked: "수강생이 DM을 막아 둠",
  unknown_user: "Discord 사용자를 찾을 수 없음",
  no_discord_id: "수강생 Discord 연결이 없음",
  alerts_off: "알림을 꺼 둠",
  dm_off: "DM을 꺼 둠",
  day_passed: "그날 안에 보내지 못함",
  too_late: "보낼 때가 지남",
  history_missing: "근거 히스토리가 없어짐",
  student_missing: "수강생을 찾을 수 없음",
  no_targets: "보낼 대상이 없음",
  vacation_day: "승인된 휴가 날",
};

/** 실패·확인 필요·취소 사유 코드 → 짧은 설명 */
export function deliveryErrorText(code: string | null): string | null {
  if (!code) return null;
  const known = ERROR_TEXT[code];
  if (known) return known;
  const http = /^http_(\d{3})$/.exec(code);
  if (http) return `서버가 오류로 답함 (${http[1]})`;
  return code;
}

const REASON_TEXT: Record<string, string> = {
  reviewed_delivered: "[전달됨]으로 처리",
  manual_retry: "[다시 보내기]",
};

/** 상태 이력 한 줄의 설명 */
export function transitionText(status: DeliveryStatus, reason: string | null): string | null {
  if (reason)
    return (
      REASON_TEXT[reason] ?? (status === "UNCERTAIN" ? "30초 안에 결과가 기록되지 않음" : deliveryErrorText(reason))
    );
  return status === "UNCERTAIN" ? "30초 안에 결과가 기록되지 않음" : null;
}

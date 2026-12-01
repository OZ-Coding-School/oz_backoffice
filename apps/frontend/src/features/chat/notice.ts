import type { components } from "@/api/schema.gen";
import { slotLabel } from "@/features/requests/labels";
import { formatKst, formatKstDay, formatMinutes } from "@/lib/datetime";

/** 채팅 멘토링 안내 카드 도우미 (F112·A128) */
type Message = components["schemas"]["MessageResponse"];
export type ChatNotice = NonNullable<Message["notice"]>;

/** 채팅을 보는 사람: 수강생·멘토(본인 대화) 또는 운영진(읽기 전용, F112) */
export type NoticeViewer = "STUDENT" | "MENTOR" | "STAFF";

export const NOTICE_TITLE: Record<ChatNotice["type"], string> = {
  REQUESTED: "멘토링 신청",
  CHANGED: "멘토링 변경",
  APPROVED: "멘토링 승인",
  REJECTED: "멘토링 반려",
  CANCELED: "멘토링 취소",
  COMPLETED: "멘토링 완료",
  NO_SHOW: "멘토링 노쇼",
};

type Tone = "default" | "success" | "warning" | "secondary" | "destructive";

/** 지금 예약 상태 (F112): 세션이 끝났으면 세션 결과, 아니면 예약 상태 */
export function noticeStatus(n: Pick<ChatNotice, "request_status" | "session_status">): {
  label: string;
  badge: Tone;
} {
  if (n.session_status === "COMPLETED") return { label: "진행 완료", badge: "success" };
  if (n.session_status === "NO_SHOW") return { label: "노쇼", badge: "warning" };
  switch (n.request_status) {
    case "PENDING":
      return { label: "승인 대기", badge: "default" };
    case "APPROVED":
      return { label: "확정", badge: "success" };
    case "REJECTED":
      return { label: "반려", badge: "destructive" };
    default:
      return { label: "취소", badge: "secondary" };
  }
}

export interface NoticeRow {
  label: string;
  /** 여러 값(희망 일시)은 줄마다 */
  value: string | string[];
}

/**
 * 카드 본문 '라벨 | 값' 줄 (A129: 메시지 글이 아니라 예약 데이터로).
 * 신청·변경은 주제·진행 시간·희망 일시(순위)·신청자, 승인은 확정 일시·주제, 반려는 주제·사유,
 * 취소는 일시(확정됐으면)·주제·사유, 완료는 일시·주제·진행 시간, 노쇼는 일시·주제.
 * 신청자는 멘토·운영진에게만 보인다.
 */
export function noticeRows(n: ChatNotice, viewer: NoticeViewer): NoticeRow[] {
  const when =
    n.session_starts_at && n.session_ends_at
      ? `${formatKstDay(n.session_starts_at)} ${formatKst(n.session_starts_at, "HH:mm")} ~ ${formatKst(n.session_ends_at, "HH:mm")}`
      : null;
  const topic = { label: "주제", value: n.topic };
  const rows: (NoticeRow | null)[] = (() => {
    switch (n.type) {
      case "REQUESTED":
      case "CHANGED":
        return [
          topic,
          { label: "진행 시간", value: formatMinutes(n.duration) },
          {
            label: "희망 일시",
            value: n.desired_times.map((t, i) => `${i + 1}순위 ${slotLabel(t, n.duration)}`),
          },
          viewer !== "STUDENT" && n.requester_name ? { label: "신청자", value: n.requester_name } : null,
        ];
      case "APPROVED":
        return [when ? { label: "확정 일시", value: when } : null, topic];
      case "REJECTED":
        return [topic, n.reject_reason ? { label: "반려 사유", value: n.reject_reason } : null];
      case "CANCELED":
        return [
          when ? { label: "일시", value: when } : null,
          topic,
          n.cancel_reason ? { label: "취소 사유", value: n.cancel_reason } : null,
        ];
      case "COMPLETED":
        return [
          when ? { label: "일시", value: when } : null,
          topic,
          n.record_duration_minutes ? { label: "진행 시간", value: formatMinutes(n.record_duration_minutes) } : null,
        ];
      case "NO_SHOW":
        return [when ? { label: "일시", value: when } : null, topic];
    }
  })();
  return rows.filter((r): r is NoticeRow => r !== null);
}

/** 카드를 둘 쪽 (F112): 행동한 사람 쪽. 운영진·자동 처리는 왼쪽 */
export function noticeSide(n: Pick<ChatNotice, "actor">, viewer: NoticeViewer): "end" | "start" {
  if (viewer === "STAFF") return n.actor === "MENTOR" ? "end" : "start"; // 운영진 열람: 멘토 오른쪽 (F99-1)
  return n.actor === viewer ? "end" : "start";
}

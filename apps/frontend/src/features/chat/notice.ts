import type { components } from "@/api/schema.gen";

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

/** 카드 본문 줄: '[멘토링 승인] 11/20(금) 14:00~15:00 · 주제: …' → ['11/20(금) 14:00~15:00', '주제: …'] */
export function noticeLines(body: string | null): string[] {
  const text = (body ?? "").replace(/^\[[^\]]*\]\s*/, "");
  return text ? text.split(" · ") : [];
}

/** 카드를 둘 쪽 (F112): 행동한 사람 쪽. 운영진·자동 처리는 왼쪽 */
export function noticeSide(n: Pick<ChatNotice, "actor">, viewer: NoticeViewer): "end" | "start" {
  if (viewer === "STAFF") return n.actor === "MENTOR" ? "end" : "start"; // 운영진 열람: 멘토 오른쪽 (F99-1)
  return n.actor === viewer ? "end" : "start";
}

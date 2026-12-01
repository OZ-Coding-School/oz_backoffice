import { Link } from "@tanstack/react-router";
import { CalendarCheck, ChevronRight } from "lucide-react";
import { Fragment } from "react";

import type { components } from "@/api/schema.gen";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

import { messageTime } from "../labels";
import {
  NOTICE_TITLE as TITLE,
  noticeRows,
  noticeSide,
  noticeStatus,
  type ChatNotice,
  type NoticeViewer,
} from "../notice";

type Message = components["schemas"]["MessageResponse"];

/** 카드 버튼 (F112): 수강생 내 예약 상세, 멘토 받은 신청 상세. 운영진은 `onOpen`(제자리 예약 패널) */
function NoticeAction({
  notice: n,
  viewer,
  onOpen,
}: {
  notice: ChatNotice;
  viewer: NoticeViewer;
  onOpen?: (requestId: string) => void;
}) {
  const className =
    "inline-flex items-center gap-1 rounded-md border border-border bg-background px-2.5 py-1.5 text-label text-foreground outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring";
  const label = (
    text: string, // 버튼 글
  ) => (
    <>
      {text}
      <ChevronRight aria-hidden className="size-3.5" />
    </>
  );
  if (viewer === "STUDENT")
    return (
      <Link to="/mentoring/reservations/$requestId" params={{ requestId: n.request_id }} className={className}>
        {label("내 예약 확인")}
      </Link>
    );
  if (viewer === "MENTOR")
    return (
      <Link to="/mentor/requests/$requestId" params={{ requestId: n.request_id }} className={className}>
        {label(n.request_status === "PENDING" ? "예약 요청 확인" : "예약 내용 보기")}
      </Link>
    );
  return onOpen ? (
    <button type="button" onClick={() => onOpen(n.request_id)} className={className}>
      {label("예약 보기")}
    </button>
  ) : null;
}

/** 멘토링 안내 카드 (F112·A128): 행동한 사람 쪽 말풍선 자리, 제목·일시·주제·사유, 버튼, 지금 상태 줄 */
export function NoticeCard({
  message,
  notice: n,
  viewer,
  onOpen,
}: {
  message: Pick<Message, "body" | "created_at">;
  notice: ChatNotice;
  viewer: NoticeViewer;
  onOpen?: (requestId: string) => void;
}) {
  const side = noticeSide(n, viewer);
  const operator = n.actor === "STAFF" || n.actor === "SYSTEM";
  const who = operator ? "운영 안내" : viewer !== "STAFF" && n.actor === viewer ? "나" : (n.actor_name ?? "");
  const status = noticeStatus(n);
  return (
    <div className={cn("flex flex-col gap-1", side === "end" ? "items-end" : "items-start")}>
      <span className="text-caption text-muted-foreground">
        {who} · {messageTime(message)}
      </span>
      <article
        aria-label={TITLE[n.type]}
        className={cn(
          "flex w-72 max-w-[85%] flex-col gap-2 rounded-2xl border px-4 py-3",
          operator
            ? "border-border bg-muted"
            : side === "end"
              ? "border-primary/30 bg-accent"
              : "border-border bg-card",
        )}
      >
        <h4 className="flex items-center gap-1.5 text-body-strong text-foreground">
          <CalendarCheck aria-hidden className="size-4 text-primary-text" />
          {TITLE[n.type]}
        </h4>
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
          {noticeRows(n, viewer).map((row) => (
            <Fragment key={row.label}>
              <dt className="text-body-sm text-muted-foreground">{row.label}</dt>
              <dd className="text-body-sm break-words text-foreground">
                {Array.isArray(row.value)
                  ? row.value.map((v) => (
                      <span key={v} className="block">
                        {v}
                      </span>
                    ))
                  : row.value}
              </dd>
            </Fragment>
          ))}
        </dl>
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-2">
          <span className="flex items-center gap-1.5 text-caption text-muted-foreground">
            예약 상태 <Badge variant={status.badge}>{status.label}</Badge>
          </span>
          <NoticeAction notice={n} viewer={viewer} onOpen={onOpen} />
        </div>
      </article>
    </div>
  );
}

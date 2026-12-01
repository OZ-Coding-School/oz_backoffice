import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useLayoutEffect, useRef, useState } from "react";
import { Inbox, MessagesSquare } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { Badge } from "@/components/ui/badge";
import { Spinner } from "@/components/ui/spinner";
import { Avatar } from "@/components/ui/avatar";
import { NoticeCard } from "@/features/chat/components/notice-card";
import { messageTime, preview } from "@/features/chat/labels";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import {
  ownerRequestsQuery,
  ownerThreadsQuery,
  threadMessagesQuery,
  type AdminMessage,
  type ReservationOwner,
} from "../team-activity-api";
import { ReservationPanel, ReservationSheet, ReservationTable } from "./reservations";

/** 채팅 상자 아래 여백과 최소 높이 */
const FIT_GAP_PX = 24;
const FIT_MIN_PX = 360;

/**
 * 상자를 화면 아래까지 채우는 높이 (화면 높이 − 상자 시작 위치 − 아래 여백, 최소 360px).
 * 창 크기가 바뀌면 다시 잰다. 메시지는 그 안에서 스크롤된다.
 */
function useFitHeight() {
  const [el, setEl] = useState<HTMLElement | null>(null);
  const [height, setHeight] = useState<number | null>(null);
  useLayoutEffect(() => {
    if (!el) return;
    const measure = () => {
      const top = el.getBoundingClientRect().top + window.scrollY;
      setHeight(Math.max(FIT_MIN_PX, window.innerHeight - top - FIT_GAP_PX));
    };
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [el]);
  return [setEl, height ? { height } : undefined] as const;
}

function Loading() {
  return (
    <div className="flex justify-center py-10">
      <Spinner />
    </div>
  );
}

// ------------------------------------------------------------------ 예약 탭

/** 예약 탭 (F102): 팀·수강생 예약 표(최신순) → 행을 누르면 예약 패널(연결 세션은 아래쪽 섹션) */
export function ReservationsTab({
  cohortId,
  owner,
  open,
  onOpen,
  onClose,
  canCancel,
  canReadRecord,
}: {
  cohortId: string;
  owner: ReservationOwner;
  open?: string;
  onOpen: (id: string) => void;
  onClose: () => void;
  canCancel: boolean;
  canReadRecord: boolean;
}) {
  const list = useInfiniteQuery(ownerRequestsQuery(cohortId, owner));
  const label = owner.kind === "team" ? "팀 예약" : "1:1 예약";
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const opened = items.find((r) => r.id === open);
  if (list.isPending) return <Loading />;
  if (list.isError) return <ErrorState onRetry={() => void list.refetch()} />;
  if (items.length === 0) return <EmptyState icon={Inbox} title={`아직 ${label}이 없어요`} />;
  return (
    <>
      <ReservationTable
        items={items}
        label={label}
        open={open}
        onOpen={onOpen}
        hasNextPage={!!list.hasNextPage}
        loadingMore={list.isFetchingNextPage}
        onLoadMore={() => void list.fetchNextPage()}
      />
      {opened ? (
        <ReservationSheet
          cohortId={cohortId}
          request={opened}
          canCancel={canCancel}
          canReadRecord={canReadRecord}
          onClose={onClose}
        />
      ) : null}
    </>
  );
}

// ------------------------------------------------------------------ 채팅 탭

/**
 * 채팅 탭 (F99·F99-1): 팀 채팅방 또는 수강생의 1:1 채팅방 읽기 전용. 멘토는 오른쪽, 수강생은 왼쪽.
 * 1:1은 멘토가 정해져 있지 않아 대화 중인 멘토 방 목록과 고른 방을 나란히 보여 준다 (F101 보완).
 */
export function ChatTab({ cohortId, owner }: { cohortId: string; owner: ReservationOwner }) {
  const threads = useQuery(ownerThreadsQuery(cohortId, owner));
  const rooms = (threads.data?.items ?? []).filter((t) => t.kind === (owner.kind === "team" ? "TEAM" : "DIRECT"));
  const [picked, setPicked] = useState<string | null>(null);
  const thread = rooms.find((t) => t.id === picked) ?? rooms[0];
  const label = owner.kind === "team" ? "팀 채팅" : "1:1 채팅";
  const [fitNode, fitStyle] = useFitHeight();
  if (threads.isPending) return <Loading />;
  if (threads.isError) return <ErrorState onRetry={() => void threads.refetch()} />;
  if (!thread) {
    return (
      <EmptyState
        icon={MessagesSquare}
        title={`아직 ${label}이 없어요`}
        description={
          owner.kind === "team"
            ? "팀원이나 멘토가 처음 메시지를 보내면 채팅방이 생겨요."
            : "수강생이나 멘토가 처음 메시지를 보내면 채팅방이 생겨요."
        }
      />
    );
  }
  if (owner.kind === "student") {
    // 1:1은 멘토가 정해져 있지 않다: 대화 중인 멘토 방 목록 | 고른 방 (F101 보완)
    return (
      <section
        ref={fitNode}
        style={fitStyle}
        aria-label={label}
        className="grid grid-cols-[280px_minmax(0,1fr)] overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
      >
        <nav aria-label="대화 목록" className="flex min-h-0 flex-col border-r border-border">
          <div className="flex items-center gap-2 border-b border-border px-4 py-3">
            <MessagesSquare aria-hidden className="size-4 text-muted-foreground" />
            <span className="text-body-strong text-foreground">대화 {rooms.length}</span>
          </div>
          <ul className="flex min-h-0 flex-1 flex-col overflow-y-auto">
            {rooms.map((t) => {
              const active = t.id === thread.id;
              return (
                <li key={t.id}>
                  <button
                    type="button"
                    aria-current={active ? "true" : undefined}
                    onClick={() => setPicked(t.id)}
                    className={cn(
                      "relative flex w-full cursor-pointer items-start gap-3 border-b border-border px-4 py-3 text-left outline-none transition-colors hover:bg-sidebar-accent/40 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
                      // 고른 방: 진한 배경 + 왼쪽 보라 띠
                      active &&
                        "bg-sidebar-accent/70 before:absolute before:inset-y-0 before:left-0 before:w-0.5 before:bg-primary hover:bg-sidebar-accent/70",
                    )}
                  >
                    <Avatar name={t.mentor_display_name} size="sm" />
                    <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                      <span className="flex items-center gap-2">
                        <span className="min-w-0 flex-1 truncate text-body-strong text-foreground">
                          멘토 {t.mentor_display_name}
                        </span>
                        {t.last_message_at ? (
                          <span className="shrink-0 text-caption text-muted-foreground">
                            {formatKst(t.last_message_at, "MM/dd")}
                          </span>
                        ) : null}
                      </span>
                      <span className="truncate text-caption text-muted-foreground">{preview(t)}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>
        <div className="flex min-h-0 min-w-0 flex-col">
          <div className="flex items-center gap-2 border-b border-border px-5 py-3">
            <span className="text-body-strong text-foreground">멘토 {thread.mentor_display_name}</span>
            <span className="flex-1" />
            <Badge variant="outline">읽기 전용</Badge>
          </div>
          <Messages key={thread.id} cohortId={cohortId} threadId={thread.id} />
        </div>
      </section>
    );
  }
  return (
    <section
      ref={fitNode}
      style={fitStyle}
      aria-label={label}
      className="flex flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
    >
      <div className="flex items-center gap-2 border-b border-border px-5 py-3">
        <MessagesSquare aria-hidden className="size-4 text-muted-foreground" />
        <span className="text-body-strong text-foreground">
          {thread.team_label ?? "팀"} · 멘토 {thread.mentor_display_name}
        </span>
        <span className="flex-1" />
        <Badge variant="outline">읽기 전용</Badge>
      </div>
      <Messages key={thread.id} cohortId={cohortId} threadId={thread.id} />
    </section>
  );
}

/**
 * 메시지 목록 (읽기 전용). 처음 열면 맨 아래(최신)로 내려가고, 위로 올려 맨 위가 보일 때만
 * 이전 50개를 불러온다. 위에 붙일 때는 늘어난 높이만큼 스크롤을 보정해 보던 자리를 지킨다
 * (회원 채팅 F40과 같은 방식).
 */
function Messages({ cohortId, threadId }: { cohortId: string; threadId: string }) {
  const list = useInfiniteQuery(threadMessagesQuery(cohortId, threadId));
  // 안내 카드의 [예약 보기] → 제자리 예약 패널 (F110·F112)
  const [opened, setOpened] = useState<string | null>(null);
  // 응답은 최신부터 → 화면은 오래된 것부터
  const items = [...(list.data?.pages.flatMap((p) => p.items) ?? [])].reverse();
  const scroller = useRef<HTMLDivElement>(null);
  const keep = useRef<{ height: number; top: number } | null>(null);
  const count = items.length;
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el || count === 0) return;
    if (keep.current) {
      el.scrollTop = el.scrollHeight - keep.current.height + keep.current.top;
      keep.current = null;
    } else {
      el.scrollTop = el.scrollHeight;
    }
  }, [count]);
  const loadOlder = () => {
    const el = scroller.current;
    if (el) keep.current = { height: el.scrollHeight, top: el.scrollTop };
    void list.fetchNextPage();
  };
  if (list.isPending) return <Loading />;
  if (list.isError) return <ErrorState onRetry={() => void list.refetch()} />;
  if (items.length === 0)
    return <p className="px-6 py-8 text-center text-body text-muted-foreground">메시지가 없어요.</p>;
  return (
    <div ref={scroller} className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-6 py-4">
      {list.hasNextPage ? (
        <LoadMore loading={list.isFetchingNextPage} label="이전 메시지를 불러오는 중…" onVisible={loadOlder} />
      ) : null}
      <ol aria-label="메시지" className="flex flex-col gap-3">
        {items.map((m) => (
          <li key={m.id}>
            <MessageItem message={m} onOpen={setOpened} />
          </li>
        ))}
      </ol>
      {opened ? <ReservationPanel cohortId={cohortId} requestId={opened} onClose={() => setOpened(null)} /> : null}
    </div>
  );
}

function MessageItem({ message: m, onOpen }: { message: AdminMessage; onOpen: (requestId: string) => void }) {
  if (m.sender_kind === "SYSTEM" && m.notice) {
    return <NoticeCard message={m} notice={m.notice} viewer="STAFF" onOpen={onOpen} />;
  }
  if (m.sender_kind === "SYSTEM") {
    return (
      <p className="mx-auto w-fit max-w-full rounded-full bg-muted px-3 py-1.5 text-center text-caption text-muted-foreground">
        {m.body}
      </p>
    );
  }
  const mentor = m.sender_kind === "MENTOR";
  return (
    <div className={cn("flex flex-col gap-1", mentor ? "items-end" : "items-start")}>
      <span className="text-caption text-muted-foreground">
        {mentor ? `멘토 ${m.sender_name ?? ""}` : (m.sender_name ?? "팀원")} · {messageTime(m)}
      </span>
      <p
        className={cn(
          "max-w-[70%] rounded-2xl px-4 py-2.5 text-body break-words whitespace-pre-wrap",
          m.is_deleted
            ? "bg-muted text-muted-foreground"
            : mentor
              ? "bg-primary text-primary-foreground"
              : "border border-border bg-card text-foreground",
        )}
      >
        {m.is_deleted ? "삭제된 메시지입니다." : m.body}
      </p>
    </div>
  );
}

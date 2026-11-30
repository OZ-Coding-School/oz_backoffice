import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { CalendarCheck, Inbox, MessagesSquare } from "lucide-react";
import { useId, useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { Markdown } from "@/components/markdown";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { messageTime } from "@/features/chat/labels";
import {
  STATUS_STYLE as REQUEST_STATUS,
  balanceLine,
  canceledTail,
  sessionLabel,
  slotLabel,
} from "@/features/requests/labels";
import { STATUS_STYLE as SESSION_STATUS, balanceNote, cancelNote, scheduleLabel } from "@/features/sessions/labels";
import { formatKst, formatKstDayTime, formatMinutes } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import {
  sessionArtifactsQuery,
  sessionNoteQuery,
  sessionQuery,
  teamRequestsQuery,
  teamSessionsQuery,
  teamThreadsQuery,
  threadMessagesQuery,
  useStaffCancel,
  type AdminMessage,
  type AdminRequest,
  type SessionArtifact,
} from "../team-activity-api";

const CANCEL_REASON_MAX = 300;
const REQUEST_COLUMNS = "grid grid-cols-[100px_minmax(0,1.6fr)_120px_minmax(0,1.4fr)_96px] items-center gap-3";
const SESSION_COLUMNS = "grid grid-cols-[minmax(0,1.3fr)_minmax(0,1.6fr)_120px_120px_96px] items-center gap-3";

const ARTIFACT: Record<SessionArtifact["artifact_type"], string> = {
  VIDEO: "녹화",
  TRANSCRIPT: "전사본",
  SUMMARY: "스마트 메모",
};

function Loading() {
  return (
    <div className="flex justify-center py-10">
      <Spinner />
    </div>
  );
}

// ------------------------------------------------------------------ 신청 탭

/** 신청 탭 (F99): 팀 신청 표(최신순) → 행을 누르면 오른쪽 패널 */
export function RequestsTab({
  cohortId,
  teamId,
  open,
  onOpen,
  onClose,
  onOpenSession,
  canCancel,
}: {
  cohortId: string;
  teamId: string;
  open?: string;
  onOpen: (id: string) => void;
  onClose: () => void;
  onOpenSession: (id: string) => void;
  canCancel: boolean;
}) {
  const list = useInfiniteQuery(teamRequestsQuery(cohortId, teamId));
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const opened = items.find((r) => r.id === open);
  if (list.isPending) return <Loading />;
  if (list.isError) return <ErrorState onRetry={() => void list.refetch()} />;
  if (items.length === 0) return <EmptyState icon={Inbox} title="아직 팀 신청이 없어요" />;
  return (
    <>
      <div
        role="table"
        aria-label="팀 신청"
        className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
      >
        <div
          role="row"
          className={cn(
            REQUEST_COLUMNS,
            "border-b border-border bg-muted px-5 py-2.5 text-caption text-muted-foreground",
          )}
        >
          <span role="columnheader">신청일</span>
          <span role="columnheader">주제</span>
          <span role="columnheader">신청자</span>
          <span role="columnheader">일시</span>
          <span role="columnheader">상태</span>
        </div>
        {items.map((r) => (
          <button
            key={r.id}
            type="button"
            role="row"
            aria-label={r.topic}
            onClick={() => onOpen(r.id)}
            className={cn(
              REQUEST_COLUMNS,
              "w-full border-b border-border px-5 py-3 text-left outline-none last:border-b-0 hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
              r.id === open && "bg-sidebar-accent/40",
            )}
          >
            <span role="cell" className="text-body text-muted-foreground">
              {r.created_at ? formatKst(r.created_at, "MM/dd HH:mm") : "-"}
            </span>
            <span role="cell" className="truncate text-body-strong text-foreground">
              {r.topic}
            </span>
            <span role="cell" className="truncate text-body text-foreground">
              {r.requester_name}
            </span>
            <span role="cell" className="truncate text-body text-foreground">
              {r.session ? sessionLabel(r.session) : `희망 ${r.desired_times.length}개 · ${formatMinutes(r.duration)}`}
            </span>
            <span role="cell">
              <Badge variant={REQUEST_STATUS[r.status].badge}>{REQUEST_STATUS[r.status].label}</Badge>
            </span>
          </button>
        ))}
        {list.hasNextPage ? (
          <LoadMore
            loading={list.isFetchingNextPage}
            label="신청을 더 불러오는 중…"
            onVisible={() => void list.fetchNextPage()}
          />
        ) : null}
      </div>
      {opened ? (
        <RequestSheet
          cohortId={cohortId}
          teamId={teamId}
          request={opened}
          canCancel={canCancel}
          onClose={onClose}
          onOpenSession={onOpenSession}
        />
      ) : null}
    </>
  );
}

function RequestSheet({
  cohortId,
  teamId,
  request: r,
  canCancel,
  onClose,
  onOpenSession,
}: {
  cohortId: string;
  teamId: string;
  request: AdminRequest;
  canCancel: boolean;
  onClose: () => void;
  onOpenSession: (id: string) => void;
}) {
  const [cancelling, setCancelling] = useState(false);
  const cancellable = canCancel && (r.status === "PENDING" || r.status === "APPROVED");
  const balance = balanceLine(r);
  const mentor =
    r.mentor_display_name !== r.mentor_name ? `${r.mentor_display_name} (${r.mentor_name})` : r.mentor_name;
  return (
    <Sheet open onOpenChange={(o) => (o ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-140">
        <PanelHead
          title={r.topic}
          description={`${r.team_label ?? "팀"} · ${r.requester_name} 신청`}
          badges={<Badge variant={REQUEST_STATUS[r.status].badge}>{REQUEST_STATUS[r.status].label}</Badge>}
          actions={
            cancellable ? (
              <Button
                variant="outline"
                size="sm"
                className="border-destructive-text text-destructive-text hover:bg-destructive-subtle hover:text-destructive-text"
                onClick={() => setCancelling(true)}
              >
                신청 취소
              </Button>
            ) : null
          }
          onClose={onClose}
        />
        <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
          <PanelSection title="신청">
            <PanelRow label="신청자">{r.requester_name}</PanelRow>
            <PanelRow label="멘토">{mentor}</PanelRow>
            <PanelRow label="신청 시간">{formatMinutes(r.duration)}</PanelRow>
            <PanelRow label="신청일">{r.created_at ? formatKstDayTime(r.created_at) : "-"}</PanelRow>
            {balance ? <PanelRow label="차감">{balance}</PanelRow> : null}
          </PanelSection>
          <PanelSection title={r.session ? "확정 일시" : "희망 일시"}>
            {r.session ? (
              <PanelRow label="일시">
                <span className="flex flex-wrap items-center gap-2">
                  {sessionLabel(r.session)}
                  <Button variant="link" size="sm" className="h-auto px-0" onClick={() => onOpenSession(r.session!.id)}>
                    세션 보기
                  </Button>
                </span>
              </PanelRow>
            ) : (
              <ol aria-label="희망 일시" className="flex flex-col gap-1.5">
                {r.desired_times.map((t, i) => (
                  <li key={t} className="text-body text-foreground">
                    <span className="mr-2 text-caption text-muted-foreground">{i + 1}순위</span>
                    {slotLabel(t, r.duration)}
                  </li>
                ))}
              </ol>
            )}
          </PanelSection>
          <PanelSection title="내용">
            {r.detail ? <Markdown>{r.detail}</Markdown> : <p className="text-body text-muted-foreground">없음</p>}
          </PanelSection>
          {r.status === "REJECTED" ? (
            <PanelSection title="반려">
              <PanelRow label="사유" top>
                {r.reject_reason ?? "-"}
              </PanelRow>
              <PanelRow label="반려일">{r.rejected_at ? formatKstDayTime(r.rejected_at) : "-"}</PanelRow>
            </PanelSection>
          ) : null}
          {r.status === "CANCELED" ? (
            <PanelSection title="취소">
              <PanelRow label="사유" top>
                {r.cancel_reason ?? "-"}
              </PanelRow>
              <PanelRow label="취소">{canceledTail(r, false) ?? "-"}</PanelRow>
            </PanelSection>
          ) : null}
        </div>
        {cancelling ? (
          <CancelDialog cohortId={cohortId} teamId={teamId} request={r} onClose={() => setCancelling(false)} />
        ) : null}
      </SheetContent>
    </Sheet>
  );
}

const CANCEL_ERRORS: Record<string, string> = {
  request_not_cancelable: "이미 처리된 신청이에요. 목록을 새로 불러와 주세요.",
  session_not_cancelable: "예정된 세션만 취소할 수 있어요. 진행 중이거나 끝난 세션이에요.",
};

/** 운영진 취소 (A44·F99-1): 사유 필수, 승인된 신청은 '시간 돌려주기'가 기본으로 켜져 있다 */
function CancelDialog({
  cohortId,
  teamId,
  request: r,
  onClose,
}: {
  cohortId: string;
  teamId: string;
  request: AdminRequest;
  onClose: () => void;
}) {
  const id = useId();
  const cancel = useStaffCancel(cohortId, teamId);
  const [reason, setReason] = useState("");
  const [refund, setRefund] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const approved = r.status === "APPROVED";
  const confirm = async () => {
    setError(null);
    if (!reason.trim()) {
      setError("취소 사유를 적어 주세요.");
      return;
    }
    try {
      await cancel.mutateAsync({ requestId: r.id, reason: reason.trim(), refund: approved ? refund : true });
      toast.success(approved && !refund ? "신청을 취소했어요. 시간은 돌려주지 않았어요" : "신청을 취소했어요");
      onClose();
    } catch (e) {
      const code = e instanceof ApiError ? e.code : undefined;
      setError((code && CANCEL_ERRORS[code]) ?? "취소하지 못했어요. 잠시 후 다시 시도해 주세요.");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">신청을 취소할까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {approved
            ? "확정된 세션도 함께 취소되고 멘토와 팀원에게 알려요."
            : "승인 대기 중인 신청이에요. 차감 예정이던 시간은 팀 계좌로 돌아가요."}
        </DialogDescription>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-reason`} className="text-label text-foreground">
            취소 사유
          </label>
          <Textarea
            id={`${id}-reason`}
            maxLength={CANCEL_REASON_MAX}
            rows={3}
            placeholder="예: 멘토 일정 변경으로 운영진이 취소"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </div>
        {approved ? (
          <label className="flex items-center gap-2 text-body text-foreground">
            <Checkbox
              checked={refund}
              onCheckedChange={(v) => setRefund(v === true)}
              aria-label="차감한 시간 돌려주기"
            />
            차감한 시간 돌려주기 ({formatMinutes(r.balance.minutes)})
          </label>
        ) : null}
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            돌아가기
          </Button>
          <Button variant="destructive" disabled={cancel.isPending} onClick={() => void confirm()}>
            신청 취소
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ------------------------------------------------------------------ 세션 탭

/** 세션 탭 (F99): 팀 세션 표 → 행을 누르면 오른쪽 패널(일정·참여자·기록·내부 메모·녹화) */
export function SessionsTab({
  cohortId,
  teamId,
  open,
  onOpen,
  onClose,
  canReadRecord,
}: {
  cohortId: string;
  teamId: string;
  open?: string;
  onOpen: (id: string) => void;
  onClose: () => void;
  canReadRecord: boolean;
}) {
  const list = useInfiniteQuery(teamSessionsQuery(cohortId, teamId));
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  if (list.isPending) return <Loading />;
  if (list.isError) return <ErrorState onRetry={() => void list.refetch()} />;
  return (
    <>
      {items.length === 0 ? (
        <EmptyState
          icon={CalendarCheck}
          title="아직 팀 세션이 없어요"
          description="멘토가 신청을 승인하면 세션이 생겨요."
        />
      ) : (
        <div
          role="table"
          aria-label="팀 세션"
          className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
        >
          <div
            role="row"
            className={cn(
              SESSION_COLUMNS,
              "border-b border-border bg-muted px-5 py-2.5 text-caption text-muted-foreground",
            )}
          >
            <span role="columnheader">일시</span>
            <span role="columnheader">주제</span>
            <span role="columnheader">신청자</span>
            <span role="columnheader">진행</span>
            <span role="columnheader">상태</span>
          </div>
          {items.map((s) => (
            <button
              key={s.id}
              type="button"
              role="row"
              aria-label={s.topic}
              onClick={() => onOpen(s.id)}
              className={cn(
                SESSION_COLUMNS,
                "w-full border-b border-border px-5 py-3 text-left outline-none last:border-b-0 hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
                s.id === open && "bg-sidebar-accent/40",
              )}
            >
              <span role="cell" className="truncate text-body text-foreground">
                {scheduleLabel(s)}
              </span>
              <span role="cell" className="truncate text-body-strong text-foreground">
                {s.topic}
              </span>
              <span role="cell" className="truncate text-body text-foreground">
                {s.requester_name}
              </span>
              <span role="cell" className="text-body text-foreground">
                {s.record_duration_minutes !== null ? formatMinutes(s.record_duration_minutes) : "-"}
              </span>
              <span role="cell">
                <Badge variant={SESSION_STATUS[s.status].badge}>{SESSION_STATUS[s.status].label}</Badge>
              </span>
            </button>
          ))}
          {list.hasNextPage ? (
            <LoadMore
              loading={list.isFetchingNextPage}
              label="세션을 더 불러오는 중…"
              onVisible={() => void list.fetchNextPage()}
            />
          ) : null}
        </div>
      )}
      {open ? (
        <SessionSheet cohortId={cohortId} sessionId={open} canReadRecord={canReadRecord} onClose={onClose} />
      ) : null}
    </>
  );
}

/** 세션 패널: 신청 탭의 '세션 보기'도 같은 패널을 연다 */
export function SessionSheet({
  cohortId,
  sessionId,
  canReadRecord,
  onClose,
}: {
  cohortId: string;
  sessionId: string;
  canReadRecord: boolean;
  onClose: () => void;
}) {
  const session = useQuery(sessionQuery(cohortId, sessionId));
  const s = session.data;
  return (
    <Sheet open onOpenChange={(o) => (o ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-140">
        {!s ? (
          <>
            <PanelHead title="세션" description="" onClose={onClose} />
            {session.isError ? <ErrorState onRetry={() => void session.refetch()} /> : <Loading />}
          </>
        ) : (
          <>
            <PanelHead
              title={s.topic}
              description={`${s.team_label ?? "팀"} · ${scheduleLabel(s)}`}
              badges={<Badge variant={SESSION_STATUS[s.status].badge}>{SESSION_STATUS[s.status].label}</Badge>}
              onClose={onClose}
            />
            <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
              <PanelSection title="일정">
                <PanelRow label="예정">{scheduleLabel(s)}</PanelRow>
                {s.actual_started_at ? (
                  <PanelRow label="실제 진행">
                    {formatKst(s.actual_started_at, "HH:mm")} ~{" "}
                    {s.actual_ended_at ? formatKst(s.actual_ended_at, "HH:mm") : "진행 중"}
                  </PanelRow>
                ) : null}
                <PanelRow label="멘토">
                  {s.mentor_display_name !== s.mentor_name
                    ? `${s.mentor_display_name} (${s.mentor_name})`
                    : s.mentor_name}
                </PanelRow>
                <PanelRow label="신청자">{s.requester_name}</PanelRow>
                <PanelRow label="참여자" top>
                  {s.participants.map((p) => p.name).join(", ") || "-"}
                </PanelRow>
              </PanelSection>
              {s.status === "COMPLETED" || s.status === "NO_SHOW" ? (
                <PanelSection title="기록">
                  {s.record_duration_minutes !== null ? (
                    <PanelRow label="진행 시간">{formatMinutes(s.record_duration_minutes)}</PanelRow>
                  ) : null}
                  {balanceNote(s) ? <PanelRow label="차감">{balanceNote(s)}</PanelRow> : null}
                  {s.uncharged_overtime_minutes ? (
                    <PanelRow label="미차감 초과" help="잔여가 모자라 차감하지 못한 초과 진행 시간이에요 (A78)">
                      {formatMinutes(s.uncharged_overtime_minutes)}
                    </PanelRow>
                  ) : null}
                  <PanelRow label={s.status === "NO_SHOW" ? "노쇼 사유" : "요약"} top>
                    {s.summary ? <Markdown>{s.summary}</Markdown> : "-"}
                  </PanelRow>
                  <PanelRow label="제출">{s.recorded_at ? formatKstDayTime(s.recorded_at) : "-"}</PanelRow>
                </PanelSection>
              ) : s.status === "CANCELED" ? (
                <PanelSection title="취소">
                  <p className="text-body text-foreground">{cancelNote(s, false)}</p>
                </PanelSection>
              ) : balanceNote(s) ? (
                <PanelSection title="차감">
                  <PanelRow label="차감">{balanceNote(s)}</PanelRow>
                </PanelSection>
              ) : null}
              {canReadRecord && (s.status === "COMPLETED" || s.status === "NO_SHOW") ? (
                <>
                  <NoteSection cohortId={cohortId} sessionId={s.id} />
                  <ArtifactsSection cohortId={cohortId} sessionId={s.id} />
                </>
              ) : null}
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

function NoteSection({ cohortId, sessionId }: { cohortId: string; sessionId: string }) {
  const note = useQuery(sessionNoteQuery(cohortId, sessionId));
  return (
    <PanelSection title="멘토 내부 메모">
      {note.isPending ? (
        <Spinner />
      ) : note.data?.body ? (
        <Markdown>{note.data.body}</Markdown>
      ) : (
        <p className="text-body text-muted-foreground">작성한 메모가 없어요.</p>
      )}
    </PanelSection>
  );
}

function ArtifactsSection({ cohortId, sessionId }: { cohortId: string; sessionId: string }) {
  const list = useQuery(sessionArtifactsQuery(cohortId, sessionId));
  return (
    <PanelSection title="녹화·전사본">
      {list.isPending ? (
        <Spinner />
      ) : (list.data ?? []).length === 0 ? (
        <p className="text-body text-muted-foreground">아직 모은 녹화가 없어요.</p>
      ) : (
        <ul aria-label="녹화·전사본" className="divide-y divide-border overflow-hidden rounded-md border border-border">
          {(list.data ?? []).map((a) => (
            <li key={a.id} className="flex items-center gap-2 px-3 py-2">
              <Badge variant="secondary">{ARTIFACT[a.artifact_type]}</Badge>
              <span className="min-w-0 flex-1 truncate text-body text-foreground">{a.file_name ?? "-"}</span>
              {a.started_at ? (
                <span className="text-caption text-muted-foreground">
                  {formatKst(a.started_at, "HH:mm")}
                  {a.ended_at ? ` ~ ${formatKst(a.ended_at, "HH:mm")}` : ""}
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </PanelSection>
  );
}

// ------------------------------------------------------------------ 채팅 탭

/** 채팅 탭 (F99·F99-1): 팀 채팅방 읽기 전용. 멘토는 오른쪽, 팀원은 왼쪽 */
export function ChatTab({ cohortId, teamId }: { cohortId: string; teamId: string }) {
  const threads = useQuery(teamThreadsQuery(cohortId, teamId));
  const thread = threads.data?.items.find((t) => t.kind === "TEAM");
  if (threads.isPending) return <Loading />;
  if (threads.isError) return <ErrorState onRetry={() => void threads.refetch()} />;
  if (!thread) {
    return (
      <EmptyState
        icon={MessagesSquare}
        title="아직 팀 채팅이 없어요"
        description="팀원이나 멘토가 처음 메시지를 보내면 채팅방이 생겨요."
      />
    );
  }
  return (
    <section
      aria-label="팀 채팅"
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
      <Messages cohortId={cohortId} threadId={thread.id} />
    </section>
  );
}

function Messages({ cohortId, threadId }: { cohortId: string; threadId: string }) {
  const list = useInfiniteQuery(threadMessagesQuery(cohortId, threadId));
  // 응답은 최신부터 → 화면은 오래된 것부터
  const items = [...(list.data?.pages.flatMap((p) => p.items) ?? [])].reverse();
  if (list.isPending) return <Loading />;
  if (list.isError) return <ErrorState onRetry={() => void list.refetch()} />;
  if (items.length === 0)
    return <p className="px-6 py-8 text-center text-body text-muted-foreground">메시지가 없어요.</p>;
  return (
    <div className="flex max-h-160 flex-col gap-3 overflow-y-auto px-6 py-4">
      {list.hasNextPage ? (
        <LoadMore
          loading={list.isFetchingNextPage}
          label="이전 메시지를 불러오는 중…"
          onVisible={() => void list.fetchNextPage()}
        />
      ) : null}
      <ol aria-label="메시지" className="flex flex-col gap-3">
        {items.map((m) => (
          <li key={m.id}>
            <MessageItem message={m} />
          </li>
        ))}
      </ol>
    </div>
  );
}

function MessageItem({ message: m }: { message: AdminMessage }) {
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

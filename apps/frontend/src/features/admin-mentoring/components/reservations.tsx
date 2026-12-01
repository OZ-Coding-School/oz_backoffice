import { useQuery } from "@tanstack/react-query";
import { CalendarCheck, ClipboardList, Video, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { useId, useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { Markdown } from "@/components/markdown";
import { PanelFullView, PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { balanceLine, canceledTail, sessionLabel, slotLabel } from "@/features/requests/labels";
import { STATUS_STYLE as SESSION_STATUS, balanceNote, cancelNote, scheduleLabel } from "@/features/sessions/labels";
import { formatKst, formatKstDayTime, formatMinutes } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { hasPermissionIn, staffAccessQuery } from "@/features/staff/api";

import {
  requestQuery,
  sessionArtifactsQuery,
  sessionNoteQuery,
  sessionQuery,
  useStaffCancel,
  type AdminRequest,
  type SessionArtifact,
} from "../team-activity-api";
import { RESERVATION_STATUS, isUnrecorded } from "../reservation-labels";

const ARTIFACT: Record<SessionArtifact["artifact_type"], string> = {
  VIDEO: "녹화",
  TRANSCRIPT: "전사본",
  SUMMARY: "스마트 메모",
};

const CANCEL_REASON_MAX = 300;
const COLUMNS = "grid grid-cols-[100px_minmax(0,1.6fr)_minmax(0,1fr)_minmax(0,1.4fr)_minmax(0,1fr)] items-center gap-3";

/** 예약 한 줄의 상태 배지: 예약 상태 + (연결 세션이 있으면) 세션 상태·기록 미제출 */
export function ReservationBadges({ request: r }: { request: AdminRequest }) {
  const s = r.session;
  return (
    <span className="flex flex-wrap items-center gap-1">
      <Badge variant={RESERVATION_STATUS[r.status].badge}>{RESERVATION_STATUS[r.status].label}</Badge>
      {s && r.status === "APPROVED" ? (
        isUnrecorded(s) ? (
          <Badge variant="warning">기록 미제출</Badge>
        ) : (
          <Badge variant={SESSION_STATUS[s.status].badge}>{SESSION_STATUS[s.status].label}</Badge>
        )
      ) : null}
    </span>
  );
}

/** 예약 표 (F102): 신청일 · 주제 · 신청자(팀) · 일시 · 상태. 행을 누르면 예약 패널 */
export function ReservationTable({
  items,
  label,
  open,
  onOpen,
  hasNextPage,
  loadingMore,
  onLoadMore,
}: {
  items: AdminRequest[];
  label: string;
  open?: string;
  onOpen: (id: string) => void;
  hasNextPage: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
}) {
  return (
    <div role="table" aria-label={label} className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm">
      <div
        role="row"
        className={cn(COLUMNS, "border-b border-border bg-muted px-5 py-2.5 text-caption text-muted-foreground")}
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
            COLUMNS,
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
          <span role="cell" className="flex min-w-0 flex-col">
            <span className="truncate text-body text-foreground">{r.requester_name}</span>
            <span className="truncate text-caption text-muted-foreground">
              {r.team_id ? (r.team_label ?? "팀") : "1:1"} · {r.mentor_display_name}
            </span>
          </span>
          <span role="cell" className="truncate text-body text-foreground">
            {r.session ? sessionLabel(r.session) : `희망 ${r.desired_times.length}개 · ${formatMinutes(r.duration)}`}
          </span>
          <span role="cell">
            <ReservationBadges request={r} />
          </span>
        </button>
      ))}
      {hasNextPage ? <LoadMore loading={loadingMore} label="예약을 더 불러오는 중…" onVisible={onLoadMore} /> : null}
    </div>
  );
}

/** 예약 패널 (F102): 예약 정보 + 연결된 세션이 있으면 아래쪽에 세션 섹션 */
export function ReservationSheet({
  cohortId,
  request: r,
  canCancel,
  canReadRecord,
  back,
  fullView = false,
  onClose,
}: {
  cohortId: string;
  request: AdminRequest;
  canCancel: boolean;
  canReadRecord: boolean;
  /** 같은 자리의 이전 패널로 (F110) */
  back?: { label: string; onClick: () => void };
  /** 다른 메뉴에서 제자리로 열었으면 예약 관리로 가는 링크 (F110) */
  fullView?: boolean;
  onClose: () => void;
}) {
  const [cancelling, setCancelling] = useState(false);
  const cancellable =
    canCancel && (r.status === "PENDING" || (r.status === "APPROVED" && r.session?.status === "SCHEDULED"));
  const balance = balanceLine(r);
  const mentor =
    r.mentor_display_name !== r.mentor_name ? `${r.mentor_display_name} (${r.mentor_name})` : r.mentor_name;
  return (
    <Sheet open onOpenChange={(o) => (o ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-140">
        <PanelHead
          title={r.topic}
          description={`${r.team_id ? (r.team_label ?? "팀") : "1:1"} · ${r.requester_name} 예약`}
          badges={<ReservationBadges request={r} />}
          back={back}
          actions={
            <>
              {fullView ? (
                <PanelFullView
                  link={{ to: "/admin/mentoring/reservations", search: { cohort: cohortId, request: r.id } }}
                />
              ) : null}
              {cancellable ? (
                <Button
                  variant="outline"
                  size="sm"
                  className="border-destructive-text text-destructive-text hover:bg-destructive-subtle hover:text-destructive-text"
                  onClick={() => setCancelling(true)}
                >
                  예약 취소
                </Button>
              ) : null}
            </>
          }
          onClose={onClose}
        />
        <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
          <GroupTitle icon={ClipboardList}>신청 내용</GroupTitle>
          <PanelSection title="예약">
            <PanelRow label="신청자">{r.requester_name}</PanelRow>
            <PanelRow label="종류">{r.team_id ? `팀 · ${r.team_label ?? "팀"}` : "1:1"}</PanelRow>
            <PanelRow label="멘토">{mentor}</PanelRow>
            <PanelRow label="시간">{formatMinutes(r.duration)}</PanelRow>
            <PanelRow label="신청일">{r.created_at ? formatKstDayTime(r.created_at) : "-"}</PanelRow>
            {balance ? <PanelRow label="차감">{balance}</PanelRow> : null}
          </PanelSection>
          <PanelSection title={r.session ? "확정 일시" : "희망 일시"}>
            {r.session ? (
              <PanelRow label="일시">{sessionLabel(r.session)}</PanelRow>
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
          <PanelSection title="요청 사항">
            {r.detail ? <Markdown>{r.detail}</Markdown> : <p className="text-body text-muted-foreground">없음</p>}
          </PanelSection>
          {r.status === "REJECTED" ? (
            <PanelSection title="반려">
              <PanelRow label="사유" top="text">
                {r.reject_reason ?? "-"}
              </PanelRow>
              <PanelRow label="반려일">{r.rejected_at ? formatKstDayTime(r.rejected_at) : "-"}</PanelRow>
            </PanelSection>
          ) : null}
          {r.status === "CANCELED" ? (
            <PanelSection title="취소">
              <PanelRow label="사유" top="text">
                {r.cancel_reason ?? "-"}
              </PanelRow>
              <PanelRow label="취소">{canceledTail(r, false) ?? "-"}</PanelRow>
            </PanelSection>
          ) : null}
          {r.session ? (
            <SessionSections cohortId={cohortId} sessionId={r.session.id} canReadRecord={canReadRecord} />
          ) : null}
        </div>
        {cancelling ? <CancelDialog cohortId={cohortId} request={r} onClose={() => setCancelling(false)} /> : null}
      </SheetContent>
    </Sheet>
  );
}

/**
 * 예약 id로 여는 예약 패널 (F110): 다른 메뉴(대시보드·정산)에서 화면을 옮기지 않고 제자리로 연다.
 * 권한은 그 기수 기준, 머리에 '전체 화면에서 보기'(예약 관리)
 */
export function ReservationPanel({
  cohortId,
  requestId,
  back,
  onClose,
}: {
  cohortId: string;
  requestId: string;
  back?: { label: string; onClick: () => void };
  onClose: () => void;
}) {
  const access = useQuery(staffAccessQuery);
  const found = useQuery(requestQuery(cohortId, requestId));
  const cohort = access.data?.cohorts.find((c) => c.id === cohortId);
  const can = (code: string) => !!access.data && !!cohort && hasPermissionIn(access.data, code, cohort);
  if (found.data) {
    return (
      <ReservationSheet
        cohortId={cohortId}
        request={found.data}
        canCancel={can("mentoring.request.cancel")}
        canReadRecord={can("mentoring.record.read")}
        back={back}
        fullView
        onClose={onClose}
      />
    );
  }
  return (
    <Sheet open onOpenChange={(o) => (o ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-140">
        <PanelHead title="예약" description="예약 정보를 불러오고 있어요" back={back} onClose={onClose} />
        <div className="flex flex-1 items-center justify-center p-6">
          {found.isError ? (
            <ErrorState
              title={
                found.error instanceof ApiError && found.error.status === 404 ? "예약을 찾을 수 없어요" : undefined
              }
              onRetry={() => void found.refetch()}
            />
          ) : (
            <Spinner />
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

/** 연결된 세션 (F102): 일정·참여자 · 기록 · 멘토 내부 메모 · 녹화 */
function SessionSections({
  cohortId,
  sessionId,
  canReadRecord,
}: {
  cohortId: string;
  sessionId: string;
  canReadRecord: boolean;
}) {
  const session = useQuery(sessionQuery(cohortId, sessionId));
  const s = session.data;
  const recorded = s && (s.status === "COMPLETED" || s.status === "NO_SHOW");
  return (
    <section aria-label="연결된 세션" className="flex flex-col gap-4 border-t border-dashed border-border pt-5">
      <GroupTitle
        icon={CalendarCheck}
        badge={s ? <Badge variant={SESSION_STATUS[s.status].badge}>{SESSION_STATUS[s.status].label}</Badge> : null}
        action={
          s && (s.status === "SCHEDULED" || s.status === "IN_PROGRESS") && s.google_meet_url ? (
            <Button asChild size="sm">
              <a href={s.google_meet_url} target="_blank" rel="noopener noreferrer">
                <Video aria-hidden />
                Meet 참여
              </a>
            </Button>
          ) : null
        }
      >
        세션
      </GroupTitle>
      {session.isPending ? (
        <Spinner />
      ) : session.isError || !s ? (
        <ErrorState onRetry={() => void session.refetch()} />
      ) : (
        <>
          <PanelSection title="일정">
            <PanelRow label="예정">{scheduleLabel(s)}</PanelRow>
            {s.actual_started_at ? (
              <PanelRow label="실제 진행">
                {formatKst(s.actual_started_at, "HH:mm")} ~{" "}
                {s.actual_ended_at ? formatKst(s.actual_ended_at, "HH:mm") : "진행 중"}
              </PanelRow>
            ) : null}
            {s.record_duration_minutes !== null ? (
              <PanelRow label="진행 시간">{formatMinutes(s.record_duration_minutes)}</PanelRow>
            ) : null}
            {balanceNote(s) ? <PanelRow label="차감">{balanceNote(s)}</PanelRow> : null}
            {s.uncharged_overtime_minutes ? (
              <PanelRow label="미차감 초과" help="잔여가 모자라 차감하지 못한 초과 진행 시간이에요 (A78)">
                {formatMinutes(s.uncharged_overtime_minutes)}
              </PanelRow>
            ) : null}
            <PanelRow label="참여자" top="text">
              {s.participants.map((p) => p.name).join(", ") || "-"}
            </PanelRow>
          </PanelSection>
          {recorded ? (
            <PanelSection title="멘토 기록">
              <PanelRow label={s.status === "NO_SHOW" ? "노쇼 사유" : "요약"} top="text">
                {s.summary ? <Markdown className="font-normal">{s.summary}</Markdown> : "-"}
              </PanelRow>
              <PanelRow label="제출 일시">{s.recorded_at ? formatKstDayTime(s.recorded_at) : "-"}</PanelRow>
            </PanelSection>
          ) : s.status === "CANCELED" ? (
            <PanelSection title="취소">
              <p className="text-body text-foreground">{cancelNote(s, false)}</p>
            </PanelSection>
          ) : isUnrecorded({ status: s.status, recorded: s.recorded_at !== null, starts_at: s.starts_at }) ? (
            <Alert
              variant="warning"
              title="기록 미제출"
              description="예정 시작이 지났는데 멘토가 아직 기록을 내지 않았어요."
            />
          ) : null}
          {canReadRecord && recorded ? (
            <>
              <NoteSection cohortId={cohortId} sessionId={s.id} />
              <ArtifactsSection cohortId={cohortId} sessionId={s.id} />
            </>
          ) : null}
        </>
      )}
    </section>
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

const CANCEL_ERRORS: Record<string, string> = {
  request_not_cancelable: "이미 처리된 예약이에요. 목록을 새로 불러와 주세요.",
  session_not_cancelable: "예정된 세션만 취소할 수 있어요. 진행 중이거나 끝난 세션이에요.",
};

/** 운영진 취소 (A44·F99-1): 사유 필수, 확정된 예약은 '차감한 시간 돌려주기'가 기본으로 켜져 있다 */
function CancelDialog({
  cohortId,
  request: r,
  onClose,
}: {
  cohortId: string;
  request: AdminRequest;
  onClose: () => void;
}) {
  const id = useId();
  const cancel = useStaffCancel(cohortId);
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
      toast.success(approved && !refund ? "예약을 취소했어요. 시간은 돌려주지 않았어요" : "예약을 취소했어요");
      onClose();
    } catch (e) {
      const code = e instanceof ApiError ? e.code : undefined;
      setError((code && CANCEL_ERRORS[code]) ?? "취소하지 못했어요. 잠시 후 다시 시도해 주세요.");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">예약을 취소할까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {approved
            ? "확정된 세션도 함께 취소되고 멘토와 신청자에게 알려요."
            : "승인 대기 중인 예약이에요. 차감 예정이던 시간은 계좌로 돌아가요."}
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
            예약 취소
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** 패널 안 묶음 제목 (F102): 아이콘 · 제목 · 배지, 오른쪽 동작 */
function GroupTitle({
  icon: Icon,
  badge,
  action,
  children,
}: {
  icon: LucideIcon;
  badge?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex min-h-8 items-center gap-2">
      <span className="inline-flex size-7 shrink-0 items-center justify-center rounded-lg bg-sidebar-accent text-sidebar-accent-foreground">
        <Icon aria-hidden className="size-4" />
      </span>
      <h3 className="text-h3 leading-none text-foreground">{children}</h3>
      {badge}
      <span className="flex-1" />
      {action}
    </div>
  );
}

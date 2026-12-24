import { useQuery } from "@tanstack/react-query";

import { ErrorState } from "@/components/error-state";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { DiscordMessage } from "@/features/admin-discord/components/discord-message";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { DM_NOTICE, SLACK_NOTICE } from "../labels";
import { hhmm } from "../live";
import { BREAK_END_REASON, WARNING_DECISION, historyBadge, type HistoryDelivery } from "../student";
import { historyQuery, type History, type StudentDay } from "../student-api";
import { SlackMessage } from "./slack-message";

/** 히스토리 패널 (F172): 히스토리 정보 + 보낸 알림을 Slack·Discord 앱 메시지 모양으로 (T96) */
export function HistorySheet({
  cohortId,
  studentName,
  historyId,
  day,
  onClose,
}: {
  cohortId: string;
  studentName: string;
  historyId: string | undefined;
  day: StudentDay | undefined;
  onClose: () => void;
}) {
  return (
    <Sheet open={!!historyId} onOpenChange={(next) => !next && onClose()}>
      <SheetContent aria-describedby={undefined} className="w-142">
        {historyId ? (
          <HistoryBody
            key={historyId}
            cohortId={cohortId}
            studentName={studentName}
            historyId={historyId}
            day={day}
            onClose={onClose}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  );
}

function HistoryBody({
  cohortId,
  studentName,
  historyId,
  day,
  onClose,
}: {
  cohortId: string;
  studentName: string;
  historyId: string;
  day: StudentDay | undefined;
  onClose: () => void;
}) {
  const query = useQuery(historyQuery(cohortId, historyId));
  if (query.isPending)
    return (
      <>
        <PanelHead title="히스토리" description={studentName} onClose={onClose} />
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      </>
    );
  if (query.isError)
    return (
      <>
        <PanelHead title="히스토리" description={studentName} onClose={onClose} />
        <ErrorState onRetry={() => void query.refetch()} />
      </>
    );
  const h = query.data;
  const badge = historyBadge(h);
  return (
    <>
      <PanelHead
        title={badge.label}
        description={`${formatKst(h.occurred_at, "M월 d일 (EEE) HH:mm")} · ${h.student_name}`}
        onClose={onClose}
      />
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto bg-muted/40 p-5">
        <PanelSection title="히스토리">
          <HistoryRows h={h} day={day} />
        </PanelSection>
        <PanelSection title="보낸 알림">
          {h.deliveries.length ? (
            h.deliveries.map((d, i) => <DeliveryCard key={i} d={d} history={h} />)
          ) : (
            <p className="text-body-sm text-muted-foreground">이 히스토리로 보낸 알림이 없어요.</p>
          )}
        </PanelSection>
      </div>
      <div className="flex items-center justify-end gap-2 border-t border-border bg-card px-5 py-3">
        <Button variant="outline" onClick={onClose}>
          닫기
        </Button>
      </div>
    </>
  );
}

/** 시각 줄 덧붙임: 이 히스토리가 생긴 때 */
function occurredNote(h: History, day: StudentDay | undefined): string | null {
  switch (h.type) {
    case "BREAK_OVER_LIMIT":
      return "한 번의 휴식이 제한을 넘은 때";
    case "DAILY_BREAK_OVER":
      return day ? `하루 휴식 누계가 ${day.break_limit_minutes}분을 넘은 때` : "하루 휴식 누계가 제한을 넘은 때";
    case "HRD_ENTERED":
    case "HRD_EXITED":
      return "HRD-Net 기록 시각";
    default:
      return null;
  }
}

const START_LABEL = { CAMERA_OFF: "카메라 OFF", ZEP_EXIT: "ZEP 중도퇴실" } as const;
const RETURN_LABEL = { CAMERA_ON: "카메라 ON", ZEP_REENTRY: "ZEP 재입실" } as const;

function HistoryRows({ h, day }: { h: History; day: StudentDay | undefined }) {
  const i = h.interval;
  const badge = historyBadge(h);
  const brk = i ? day?.breaks.find((b) => b.id === i.id) : undefined;
  const note = occurredNote(h, day);
  /** 경고 결정·사유·그달 경고는 1회 휴식 제한 초과 히스토리에만 */
  const once = h.type === "BREAK_OVER_LIMIT";
  const endLabel = i?.returned_by
    ? RETURN_LABEL[i.returned_by]
    : i?.end_reason
      ? BREAK_END_REASON[i.end_reason]
      : i
        ? "진행 중"
        : null;
  const overflow = day?.breaks.filter((b) => b.overflow_started_at);
  const overflowMinutes = day?.breaks.reduce((sum, b) => sum + b.overflow_minutes, 0) ?? 0;
  return (
    <>
      <PanelRow label="유형">
        <Badge variant={badge.variant}>{badge.label}</Badge>
      </PanelRow>
      <PanelRow label="시각">
        <span className="tabular-nums">{hhmm(h.occurred_at)}</span>
        {note ? <span className="ml-2 text-caption font-normal text-muted-foreground">{note}</span> : null}
      </PanelRow>
      {i ? (
        <PanelRow label="연결된 휴식">
          <span className="tabular-nums">
            {hhmm(i.started_at)} ~ {i.ended_at ? hhmm(i.ended_at) : "진행 중"} · {i.minutes}분
          </span>
          <span className="ml-2 text-caption font-normal text-muted-foreground">
            {START_LABEL[i.kind]} → {endLabel}
          </span>
        </PanelRow>
      ) : null}
      {once && i?.warning_decision ? (
        <PanelRow label="경고 결정">
          <Badge variant={i.warning_decision === "PENDING" ? "warning" : "secondary"}>
            {WARNING_DECISION[i.warning_decision]}
          </Badge>
          {brk?.decided_by_name ? (
            <span className="ml-2 text-caption font-normal text-muted-foreground">{brk.decided_by_name}</span>
          ) : null}
        </PanelRow>
      ) : null}
      {once && h.warning_order ? (
        <PanelRow label="그달 경고">
          <span className="tabular-nums">{h.warning_order}번째</span>
          {h.warning_order >= 2 ? (
            <span className="ml-2 text-caption font-normal text-muted-foreground">외출 처리 대상</span>
          ) : null}
        </PanelRow>
      ) : null}
      {once && brk?.warning_reason ? (
        <PanelRow label="사유" top="text">
          <span className="font-normal whitespace-pre-line">{brk.warning_reason}</span>
        </PanelRow>
      ) : null}
      {day ? (
        <PanelRow
          label="하루 휴식"
          help="그날 수업 시간 안 휴식 합계예요. 1일 휴식 제한을 넘은 만큼은 훈련 불참이에요."
        >
          <span className="tabular-nums">
            {day.break_minutes} / {day.break_limit_minutes}분
          </span>
          {overflowMinutes > 0 ? (
            <span className="ml-2 text-caption font-normal text-muted-foreground tabular-nums">
              불참 {overflowMinutes}분
              {overflow?.length === 1 && overflow[0]?.overflow_started_at
                ? ` (${hhmm(overflow[0].overflow_started_at)} ~ ${overflow[0].ended_at ? hhmm(overflow[0].ended_at) : "진행 중"})`
                : ""}
            </span>
          ) : null}
        </PanelRow>
      ) : null}
      {h.message_text ? (
        <PanelRow label="근거 로그" top="text">
          <span className="text-body-sm font-normal whitespace-pre-line">{h.message_text}</span>
        </PanelRow>
      ) : null}
    </>
  );
}

const STATUS: Record<HistoryDelivery["status"], { label: string; tone: "ok" | "failed" | "muted" }> = {
  SENT: { label: "보냄", tone: "ok" },
  FAILED: { label: "실패", tone: "failed" },
  UNCERTAIN: { label: "실패", tone: "failed" },
  PENDING: { label: "보내기 전", tone: "muted" },
  SENDING: { label: "보내는 중", tone: "muted" },
  CANCELLED: { label: "취소", tone: "muted" },
};

/** 보낸 알림 한 건: 종류·상태·보낸 시각 + 실제 문구 (Slack 메시지 · Discord DM) */
function DeliveryCard({ d, history }: { d: HistoryDelivery; history: History }) {
  const dm = d.kind === "STUDENT_DM";
  const status = STATUS[d.status];
  const name = d.notice ? ((dm ? DM_NOTICE : SLACK_NOTICE)[d.notice] ?? d.notice) : dm ? "수강생 DM" : "Slack 알림";
  const at = d.sent_at ?? history.occurred_at;
  return (
    <article
      aria-label={`${dm ? "DM" : "Slack"} ${name}`}
      className={cn(
        "flex flex-col gap-2.5 rounded-xl border p-3",
        status.tone === "failed" ? "border-destructive/40 bg-destructive-subtle" : "border-border bg-muted/40",
      )}
    >
      <div className="flex items-center gap-2">
        <Badge variant={dm ? "info" : "violet"}>{dm ? "DM" : "Slack"}</Badge>
        <span className="flex-1 text-body-strong text-foreground">{name}</span>
        <Badge variant={status.tone === "ok" ? "success" : status.tone === "failed" ? "destructive" : "secondary"}>
          {status.label}
        </Badge>
        {d.sent_at ? <span className="text-caption text-muted-foreground tabular-nums">{hhmm(d.sent_at)}</span> : null}
      </div>
      {dm ? (
        d.dm_content ? (
          <DiscordMessage body={d.dm_content} at={at} />
        ) : (
          <NoContent />
        )
      ) : d.slack ? (
        <SlackMessage preview={d.slack} mentionNames={d.slack.mention_names} at={d.sent_at} />
      ) : (
        <NoContent />
      )}
      {status.tone === "failed" ? (
        <p className="text-caption text-destructive-text">
          {dm
            ? "보내지 못했어요. 수강생의 Discord 연결을 확인해 주세요."
            : "보내지 못했어요. Slack 봇과 과정 알림 채널을 확인해 주세요."}
        </p>
      ) : null}
    </article>
  );
}

function NoContent() {
  return <p className="text-caption text-muted-foreground">저장된 문구가 없는 알림이에요.</p>;
}

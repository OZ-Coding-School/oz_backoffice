import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { DiscordMessage } from "@/features/admin-discord/components/discord-message";
import { hasPermission, hasPermissionIn, staffAccessQuery } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { slackChannelsQuery } from "../api";
import {
  DELIVERY_STATUS,
  deliveryErrorText,
  isDmDelivery,
  noticeBadge,
  peopleText,
  transitionText,
} from "../deliveries";
import { deliveryQuery, useReviewDelivery, type DeliveryDetail, type ReviewAction } from "../delivery-api";
import { errorMessage } from "../labels";
import { HISTORY_TYPE } from "../student";
import { SlackMessage } from "./slack-message";

/** 발송 패널 (FA-6, T97): 발송 정보 · 보낸 문구 · 상태 이력, 전송 실패·확인 필요는 [전달됨]·[다시 보내기] */
export function DeliverySheet({
  cohortId,
  deliveryId,
  onClose,
}: {
  cohortId: string;
  deliveryId: string | undefined;
  onClose: () => void;
}) {
  return (
    <Sheet open={!!deliveryId} onOpenChange={(next) => !next && onClose()}>
      <SheetContent aria-describedby={undefined} className="w-142">
        {deliveryId ? <DeliveryBody key={deliveryId} cohortId={cohortId} id={deliveryId} onClose={onClose} /> : null}
      </SheetContent>
    </Sheet>
  );
}

function DeliveryBody({ cohortId, id, onClose }: { cohortId: string; id: string; onClose: () => void }) {
  const query = useQuery(deliveryQuery(cohortId, id));
  if (query.isPending || query.isError)
    return (
      <>
        <PanelHead title="발송" description="발송 이력" onClose={onClose} />
        {query.isPending ? (
          <div className="flex justify-center py-10">
            <Spinner />
          </div>
        ) : (
          <ErrorState onRetry={() => void query.refetch()} />
        )}
      </>
    );
  return <DeliveryView cohortId={cohortId} d={query.data} onClose={onClose} />;
}

function DeliveryView({ cohortId, d, onClose }: { cohortId: string; d: DeliveryDetail; onClose: () => void }) {
  const access = useQuery(staffAccessQuery);
  const cohort = access.data?.cohorts.find((c) => c.id === cohortId);
  const canManage = !!access.data && !!cohort && hasPermissionIn(access.data, "attendance.delivery.manage", cohort);
  const dm = isDmDelivery(d);
  const channels = useQuery({
    ...slackChannelsQuery,
    enabled: !dm && !!d.provider_channel_id && !!access.data && hasPermission(access.data, "attendance.settings.read"),
  });
  const channelName = channels.data?.items.find((c) => c.id === d.provider_channel_id)?.name;
  const review = useReviewDelivery(cohortId, d.id);
  const [error, setError] = useState<string | null>(null);
  const notice = noticeBadge(d);
  const status = DELIVERY_STATUS[d.status];
  const at = d.sent_at ?? d.created_at;
  const cohortName = cohort ? `${cohort.bootcamp_name} ${cohort.cohort_number}기` : null;

  const act = (action: ReviewAction) => {
    setError(null);
    review.mutate(action, {
      onSuccess: () =>
        toast.success(action === "DELIVERED" ? "전달됨으로 처리했어요" : "다시 보내기를 요청했어요. 곧 보내요."),
      onError: (e) =>
        setError(errorMessage(e instanceof ApiError ? e.code : undefined, "처리하지 못했어요. 다시 시도해 주세요.")),
    });
  };

  return (
    <>
      <PanelHead
        title={notice.label}
        badges={<Badge variant={status.variant}>{status.label}</Badge>}
        description={[
          dm ? "수강생 DM" : "Slack 알림",
          formatKst(at, "M월 d일 (EEE) HH:mm"),
          d.people === null ? null : peopleText(d.people),
        ]
          .filter(Boolean)
          .join(" · ")}
        onClose={onClose}
      />
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto bg-muted/40 p-5">
        <PanelSection title="발송 정보">
          <PanelRow label="상태">
            <span className="flex flex-wrap items-center gap-2">
              <Badge variant={status.variant}>{status.label}</Badge>
              {deliveryErrorText(d.error) ? (
                <span className="text-body-sm font-normal text-muted-foreground">{deliveryErrorText(d.error)}</span>
              ) : null}
            </span>
          </PanelRow>
          <PanelRow label="종류">
            <Badge variant={notice.variant}>{notice.label}</Badge>
          </PanelRow>
          <PanelRow label="보낸 곳">
            {dm ? (
              "수강생 Discord DM"
            ) : (
              <span className="flex items-baseline gap-2">
                {channelName ? <span>#{channelName}</span> : null}
                <span className={channelName ? "text-body-sm font-normal text-muted-foreground" : undefined}>
                  과정 알림 채널
                </span>
              </span>
            )}
          </PanelRow>
          <PanelRow label={dm ? "대상" : "해당 인원"} top="text">
            <span className="flex flex-wrap items-baseline gap-x-2">
              <span>{d.people === null ? "—" : d.people.length ? d.people.join(", ") : "없음"}</span>
              {cohortName ? <span className="text-body-sm font-normal text-muted-foreground">{cohortName}</span> : null}
            </span>
          </PanelRow>
          <PanelRow label="재시도">
            <span className="flex items-baseline gap-2">
              <span className="tabular-nums">
                {d.manual_retries} / {d.max_manual_retries}
              </span>
              <span className="text-body-sm font-normal text-muted-foreground">[다시 보내기]는 최대 3번</span>
            </span>
          </PanelRow>
          {d.reviewed_at ? (
            <PanelRow label="확인 처리">
              <span className="flex flex-wrap items-baseline gap-2">
                <span>{d.review_decision === "DELIVERED" ? "전달됨" : "다시 보내기"}</span>
                <span className="text-body-sm font-normal text-muted-foreground">
                  {[d.reviewed_by_name, formatKst(d.reviewed_at, "M/d HH:mm")].filter(Boolean).join(" · ")}
                </span>
              </span>
            </PanelRow>
          ) : null}
          {d.history && d.student_id ? (
            <PanelRow label="관련 히스토리">
              <Link
                to="/admin/attendance/students/$studentId"
                params={{ studentId: d.student_id }}
                search={{ cohort: cohortId, date: d.history.attend_date, history: d.history.id }}
                className="inline-flex items-center gap-0.5 text-primary-text hover:underline"
              >
                {HISTORY_TYPE[d.history.type]} · {formatKst(d.history.occurred_at, "HH:mm")}
                <ChevronRight aria-hidden className="size-4" />
              </Link>
            </PanelRow>
          ) : null}
        </PanelSection>
        <PanelSection title="보낸 문구">
          <article
            aria-label={`${dm ? "DM" : "Slack"} ${notice.label}`}
            className={cn(
              "flex flex-col gap-2.5 rounded-xl border p-3",
              d.status === "FAILED" ? "border-destructive/40 bg-destructive-subtle" : "border-border bg-muted/40",
            )}
          >
            <div className="flex items-center gap-2">
              <Badge variant={dm ? "info" : "violet"}>{dm ? "DM" : "Slack"}</Badge>
              <span className="flex-1 text-body-strong text-foreground">{notice.label}</span>
              <span className="text-caption text-muted-foreground tabular-nums">{formatKst(at, "HH:mm")}</span>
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
          </article>
        </PanelSection>
        <PanelSection title="상태 이력">
          <ol className="flex flex-col gap-2">
            {d.transitions.map((t, i) => {
              const note =
                i === 0 && t.status === "PENDING" && !t.reason ? created(d) : transitionText(t.status, t.reason);
              return (
                <li key={i} className="flex items-baseline gap-2.5 text-body-sm">
                  <span aria-hidden className={cn("size-2 shrink-0 translate-y-[-1px] rounded-full", DOT[t.status])} />
                  <span className="w-16 shrink-0 text-muted-foreground tabular-nums">
                    {formatKst(t.at, "HH:mm:ss")}
                  </span>
                  <span className="shrink-0 font-semibold text-foreground">{DELIVERY_STATUS[t.status].label}</span>
                  {note ? <span className="text-muted-foreground">{note}</span> : null}
                </li>
              );
            })}
          </ol>
        </PanelSection>
      </div>
      {error ? <Alert variant="error" title={error} className="mx-5 mb-3" /> : null}
      <div className="flex items-center gap-2 border-t border-border bg-card px-5 py-3">
        {d.reviewable && canManage ? (
          <>
            <span className="flex-1 text-caption text-muted-foreground">
              {dm
                ? "전달됐는지 수강생에게 확인한 뒤 처리해 주세요"
                : "전달됐는지 Slack 채널에서 확인한 뒤 처리해 주세요"}
            </span>
            <Button variant="outline" disabled={review.isPending} onClick={() => act("DELIVERED")}>
              전달됨
            </Button>
            <Button disabled={review.isPending || !d.can_resend} onClick={() => act("RESEND")}>
              다시 보내기
            </Button>
          </>
        ) : (
          <>
            <span className="flex-1" />
            <Button variant="outline" onClick={onClose}>
              닫기
            </Button>
          </>
        )}
      </div>
    </>
  );
}

const DOT: Record<DeliveryDetail["status"], string> = {
  PENDING: "bg-muted-foreground",
  SENDING: "bg-info",
  SENT: "bg-success",
  FAILED: "bg-destructive",
  UNCERTAIN: "bg-warning",
  CANCELLED: "bg-muted-foreground",
};

/** 처음 만든 줄: 근거 히스토리가 있으면 그 히스토리에서 만든 것 */
function created(d: DeliveryDetail): string {
  if (d.history) return `${HISTORY_TYPE[d.history.type]} 히스토리에서 만듦`;
  return d.kind === "DAILY_SUMMARY" ? "정해진 시각에 만듦" : "만듦";
}

function NoContent() {
  return <p className="text-caption text-muted-foreground">저장된 문구가 없는 발송이에요.</p>;
}

import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowLeft, FileSearch, User, Users, Video } from "lucide-react";

import { ApiError } from "@/api/errors";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { requestQuery, type MentoringRequest } from "@/features/requests/api";
import { RequestDetailBody } from "@/features/requests/components/request-detail-page";
import { kindLabel } from "@/features/requests/labels";
import { sessionQuery, type MentoringSession } from "@/features/sessions/api";
import { ChatButton, SessionDetailBody } from "@/features/sessions/components/session-detail-page";
import { cn } from "@/lib/utils";

import type { ReservationDetailTab } from "../api";
import { reservationStyle } from "../labels";

/**
 * 예약 상세 (F103): 머리(주제·멘토·상태·Meet 입장·채팅) + 탭 '신청 내용' · '세션'.
 * 세션이 없으면(승인 대기·반려·취소) 세션 탭을 숨긴다. 처음 탭은 세션이 있으면 세션.
 */
export function ReservationDetailPage({ requestId, tab }: { requestId: string; tab?: ReservationDetailTab }) {
  const detail = useQuery(requestQuery(requestId));
  return (
    <div className="flex flex-col gap-6">
      <Link
        to="/mentoring/reservations"
        className="inline-flex w-fit items-center gap-1.5 text-body-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft aria-hidden className="size-4" />내 예약
      </Link>
      {detail.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : detail.isError ? (
        detail.error instanceof ApiError && detail.error.status === 404 ? (
          <EmptyState
            icon={FileSearch}
            title="예약을 찾을 수 없어요"
            description="삭제됐거나 볼 수 없는 예약이에요. 내 예약에서 다시 골라 주세요."
          />
        ) : (
          <ErrorState onRetry={() => void detail.refetch()} />
        )
      ) : (
        <Detail request={detail.data} tab={tab} />
      )}
    </div>
  );
}

function Detail({ request, tab }: { request: MentoringRequest; tab?: ReservationDetailTab }) {
  const sessionId = request.session?.id;
  const session = useQuery({ ...sessionQuery(sessionId ?? ""), enabled: !!sessionId });
  const current: ReservationDetailTab = sessionId ? (tab ?? "session") : "request";
  return (
    <div className="flex flex-col gap-4">
      <Head request={request} session={session.data} />
      {sessionId ? (
        <nav aria-label="예약 상세">
          <ul className="flex gap-1 border-b border-border">
            {(
              [
                { value: "session", label: "세션" },
                { value: "request", label: "신청 내용" },
              ] as const
            ).map((t) => (
              <li key={t.value}>
                <Link
                  to="/mentoring/reservations/$requestId"
                  params={{ requestId: request.id }}
                  search={t.value === "session" ? {} : { tab: t.value }}
                  replace
                  aria-current={t.value === current ? "page" : undefined}
                  className={cn(
                    "-mb-px inline-flex h-10 items-center border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    t.value === current
                      ? "border-primary text-primary-text"
                      : "border-transparent text-muted-foreground hover:text-foreground",
                  )}
                >
                  {t.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      ) : null}
      {current === "request" ? (
        <RequestDetailBody request={request} />
      ) : session.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : session.isError || !session.data ? (
        <ErrorState onRetry={() => void session.refetch()} />
      ) : (
        <SessionDetailBody session={session.data} />
      )}
    </div>
  );
}

function Head({ request, session }: { request: MentoringRequest; session: MentoringSession | undefined }) {
  const style = reservationStyle(request);
  const KindIcon = request.team_id ? Users : User;
  const upcoming = session && (session.status === "SCHEDULED" || session.status === "IN_PROGRESS");
  return (
    <header
      className={cn(
        "flex flex-col gap-4 rounded-2xl border border-border px-4 py-6 shadow-sm md:px-7 lg:flex-row lg:items-end",
        style.card,
      )}
    >
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-full bg-background px-2 py-0.5 text-caption-strong text-accent-foreground">
            <KindIcon aria-hidden className="size-3.5" />
            {kindLabel(request)}
          </span>
          <Badge variant={style.badge}>{style.label}</Badge>
        </div>
        <h1 className="text-display text-foreground">{request.topic}</h1>
        <div className="flex items-center gap-2.5">
          <Avatar name={request.mentor_display_name} />
          <div className="flex min-w-0 flex-col">
            <span className="text-body-strong text-foreground">{request.mentor_display_name}</span>
            {request.mentor_headline ? (
              <span className="text-caption text-muted-foreground">{request.mentor_headline}</span>
            ) : null}
          </div>
        </div>
      </div>
      <div className="flex flex-wrap gap-2 lg:justify-end">
        {upcoming && session.google_meet_url ? (
          <Button asChild className="flex-1 lg:flex-none">
            <a href={session.google_meet_url} target="_blank" rel="noopener noreferrer">
              <Video aria-hidden />
              Meet 입장
            </a>
          </Button>
        ) : null}
        <ChatButton session={request} />
      </div>
    </header>
  );
}

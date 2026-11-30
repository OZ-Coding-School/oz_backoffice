import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { MessageSquare, CalendarDays, Timer, Video } from "lucide-react";
import { useMemo } from "react";

import { Markdown } from "@/components/markdown";
import { Button } from "@/components/ui/button";
import { findThread, threadsQuery } from "@/features/chat/api";
import { enrollmentsQuery } from "@/features/member/api";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { type MentoringSession } from "../api";
import { actualMinutes, balanceNote, isMine, plannedMinutes, scheduleLabel } from "../labels";
import { ReplaySection } from "./replay-section";
import { ParticipantChips, SessionNote } from "./session-card";

/**
 * 예약 상세의 '세션' 탭 (F103, 예전 세션 상세 F33·F34). 머리(주제·멘토·Meet 입장·채팅)는 예약 상세가 그린다.
 * 완료 세션은 다시 보기(F35)와 멘토 기록을 둔다.
 */
export function SessionDetailBody({ session }: { session: MentoringSession }) {
  return <Detail session={session} />;
}

function Detail({ session }: { session: MentoringSession }) {
  const enrollments = useQuery(enrollmentsQuery);
  const myStudentIds = useMemo(() => new Set((enrollments.data ?? []).map((e) => e.student_id)), [enrollments.data]);
  const completed = session.status === "COMPLETED";
  const actual = actualMinutes(session);
  const note = balanceNote(session);

  return (
    <div className="flex flex-col gap-4 lg:gap-6">
      <article className="flex min-w-0 flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-sm">
        <div className="flex min-w-0 flex-wrap items-center gap-2 border-b border-border px-4 py-3.5 md:px-7">
          <span className="text-caption text-muted-foreground">참여자</span>
          <ParticipantChips session={session} myStudentIds={myStudentIds} />
        </div>
        <dl
          className={cn(
            "grid grid-cols-1 divide-y divide-border md:divide-x md:divide-y-0",
            completed ? "md:grid-cols-3" : "md:grid-cols-2",
          )}
        >
          <Fact
            icon={CalendarDays}
            label="예약 일시"
            value={scheduleLabel(session)}
            sub={`신청 ${plannedMinutes(session)}분`}
          />
          {completed ? (
            <Fact
              icon={Video}
              label="실제 진행"
              mono
              value={
                session.actual_started_at && session.actual_ended_at
                  ? `${formatKst(session.actual_started_at, "HH:mm")} ~ ${formatKst(session.actual_ended_at, "HH:mm")}`
                  : "-"
              }
              sub={actual === null ? "Meet 기록 없음" : `Meet 기록 ${actual}분`}
            />
          ) : null}
          <Fact
            icon={Timer}
            label="진행 시간"
            value={`${completed && session.record_duration_minutes !== null ? session.record_duration_minutes : plannedMinutes(session)}분`}
            sub={note}
          />
        </dl>
        {session.status === "NO_SHOW" || session.status === "CANCELED" ? (
          <div className="px-4 py-5 md:px-7">
            <SessionNote session={session} mine={isMine(session, myStudentIds)} />
          </div>
        ) : null}
      </article>
      {completed ? <ReplaySection session={session} /> : null}
      {completed && session.recorded_at ? <MentorRecord session={session} recordedAt={session.recorded_at} /> : null}
    </div>
  );
}

function Fact({
  icon: Icon,
  label,
  value,
  sub,
  mono = false,
}: {
  icon: typeof Timer;
  label: string;
  value: string;
  sub: string | null;
  mono?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1 px-4 py-3.5 md:px-7">
      <dt className="inline-flex items-center gap-1.5 text-caption text-muted-foreground">
        <Icon aria-hidden className="size-3.5" />
        {label}
      </dt>
      <dd className={cn("text-body-strong text-foreground", mono && "font-mono")}>{value}</dd>
      {sub ? <dd className="text-caption text-muted-foreground">{sub}</dd> : null}
    </div>
  );
}

/** 멘토 기록 (A53): 기록이 있을 때만 전체 폭 (F34) */
function MentorRecord({ session, recordedAt }: { session: MentoringSession; recordedAt: string }) {
  return (
    <section
      aria-labelledby="mentor-record"
      className="flex flex-col rounded-2xl border border-border bg-card shadow-sm"
    >
      <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-4 md:px-5">
        <h2 id="mentor-record" className="text-h3 text-foreground">
          멘토 기록
        </h2>
        <span className="text-caption text-muted-foreground">{formatKst(recordedAt, "MM/dd HH:mm")} 제출</span>
      </div>
      <div className="flex flex-col gap-1.5 border-b border-border px-4 py-4 md:px-5">
        <span className="text-caption text-muted-foreground">멘토링 주제</span>
        <p className="text-body-lg text-foreground">{session.topic}</p>
      </div>
      <div className="flex flex-col gap-2 px-4 py-4 md:px-5">
        <span className="text-caption text-muted-foreground">요약</span>
        {session.summary ? (
          <div className="rounded-lg border border-border bg-muted px-4 py-4">
            <Markdown>{session.summary}</Markdown>
          </div>
        ) : null}
      </div>
    </section>
  );
}

/** 그 예약의 방으로 (F41): 1:1은 신청 수강 등록-멘토, 팀은 팀-멘토. 방이 없으면 숨긴다 */
export function ChatButton({ session }: { session: Pick<MentoringSession, "mentor_id" | "team_id" | "requester_id"> }) {
  const threads = useInfiniteQuery(threadsQuery);
  const thread = findThread(threads.data, {
    mentorId: session.mentor_id,
    teamId: session.team_id,
    studentId: session.requester_id,
  });
  if (!thread) return null;
  return (
    <Button asChild variant="outline" className="flex-1 lg:flex-none">
      <Link to="/mentoring/chat/$threadId" params={{ threadId: thread.id }}>
        <MessageSquare aria-hidden />
        채팅
      </Link>
    </Button>
  );
}

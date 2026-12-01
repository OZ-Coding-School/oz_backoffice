import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ArrowLeft, CalendarCheck, Clock, Inbox, UserRound, Users } from "lucide-react";

import { ApiError } from "@/api/errors";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { ProfileHero } from "@/components/profile-hero";
import { StatTile } from "@/components/stat-tile";
import { Badge } from "@/components/ui/badge";
import { Spinner } from "@/components/ui/spinner";
import { ENROLLMENT } from "@/features/admin-students/labels";
import { hasPermissionIn, staffAccessQuery } from "@/features/staff/api";
import { formatMinutes } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { menteeQuery } from "../mentees-api";
import { AccountTab } from "./account-tab";
import { ChatTab, ReservationsTab } from "./team-activity";

export type OneOnOneTab = "account" | "reservations" | "chat";

const TABS: { value: OneOnOneTab; label: string; permission?: string }[] = [
  { value: "account", label: "시간 계좌" },
  { value: "reservations", label: "예약" },
  { value: "chat", label: "채팅", permission: "mentoring.chat.read" },
];

/** 멘토링 › 1:1 멘토링 › 수강생 (F101): 머리(이름·수강 상태·소속 팀) + 요약 + 탭 시간 계좌·예약·채팅 */
export function OneOnOneDetailPage({
  cohortId,
  studentId,
  tab,
  request,
}: {
  cohortId: string;
  studentId: string;
  tab: OneOnOneTab;
  /** 예약 탭에서 연 예약 패널 */
  request?: string;
}) {
  const navigate = useNavigate();
  const mentee = useQuery(menteeQuery(cohortId, studentId));
  const access = useQuery(staffAccessQuery);
  const cohort = access.data?.cohorts.find((c) => c.id === cohortId);
  const can = (code: string) => !!access.data && !!cohort && hasPermissionIn(access.data, code, cohort);
  const cohortTitle = cohort ? `${cohort.bootcamp_name} ${cohort.cohort_number}기` : "";
  const tabs = TABS.filter((t) => !t.permission || can(t.permission));
  const owner = { kind: "student" as const, id: studentId };
  const go = (search: { tab?: OneOnOneTab; request?: string }, replace = false) =>
    void navigate({
      to: "/admin/mentoring/one-on-one/$studentId",
      params: { studentId },
      search: { ...search, cohort: cohortId, tab: search.tab === "account" ? undefined : search.tab },
      replace,
    });
  const m = mentee.data;
  return (
    <div className="flex flex-col gap-5">
      <Link
        to="/admin/mentoring/one-on-one"
        search={{ cohort: cohortId }}
        className="inline-flex w-fit items-center gap-1.5 text-body text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ArrowLeft aria-hidden className="size-4" />
        1:1 멘토링
      </Link>
      {mentee.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : mentee.isError && mentee.error instanceof ApiError && mentee.error.status === 404 ? (
        <EmptyState
          icon={UserRound}
          title="수강생을 찾을 수 없어요"
          description="다른 기수의 수강생이거나 명단에서 빠졌어요."
        />
      ) : mentee.isError || !m ? (
        <ErrorState onRetry={() => void mentee.refetch()} />
      ) : (
        <>
          <ProfileHero
            name={m.name}
            badges={
              <>
                <Badge variant={ENROLLMENT[m.status].badge}>{ENROLLMENT[m.status].label}</Badge>
                {m.is_signed_up ? null : <Badge variant="outline">미가입</Badge>}
              </>
            }
            description={
              <>
                {cohortTitle}
                {m.team ? (
                  <>
                    {" · 소속 팀 "}
                    <Link
                      to="/admin/mentoring/teams/$teamId"
                      params={{ teamId: m.team.id }}
                      search={{ cohort: cohortId }}
                      className="text-primary-text hover:underline"
                    >
                      {m.team.label}
                    </Link>
                  </>
                ) : (
                  " · 소속 팀 없음"
                )}
              </>
            }
          />
          <div className="grid grid-cols-4 gap-4">
            <StatTile
              icon={Clock}
              label="1:1 잔여"
              value={m.account ? formatMinutes(m.account.remaining_minutes) : "지급 전"}
              valueClassName={cn(!m.account && "text-muted-foreground")}
              hint={
                m.account
                  ? `차감 예정 ${formatMinutes(m.account.held_minutes)} · 사용 ${formatMinutes(m.account.used_minutes)}`
                  : undefined
              }
            />
            <StatTile icon={Inbox} label="대기 예약" value={`${m.pending_request_count}건`} />
            <StatTile icon={CalendarCheck} label="예정 세션" value={`${m.upcoming_session_count}회`} />
            <StatTile icon={Users} label="완료 세션" value={`${m.completed_session_count}회`} />
          </div>
          <nav aria-label="1:1 멘토링 상세">
            <ul className="flex gap-1 border-b border-border">
              {tabs.map((x) => (
                <li key={x.value}>
                  <Link
                    to="/admin/mentoring/one-on-one/$studentId"
                    params={{ studentId }}
                    search={x.value === "account" ? { cohort: cohortId } : { cohort: cohortId, tab: x.value }}
                    aria-current={x.value === tab ? "page" : undefined}
                    className={cn(
                      "-mb-px inline-flex h-10 items-center border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                      x.value === tab
                        ? "border-primary text-primary-text"
                        : "border-transparent text-muted-foreground hover:text-foreground",
                    )}
                  >
                    {x.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          {tab === "reservations" ? (
            <ReservationsTab
              cohortId={cohortId}
              owner={owner}
              open={request}
              onOpen={(id) => go({ tab: "reservations", request: id })}
              onClose={() => go({ tab: "reservations" }, true)}
              canCancel={can("mentoring.request.cancel")}
              canReadRecord={can("mentoring.record.read")}
            />
          ) : tab === "chat" ? (
            <ChatTab cohortId={cohortId} owner={owner} />
          ) : (
            <AccountTab
              kind="student"
              ownerId={m.student_id}
              label={m.name}
              account={m.account}
              cohortId={cohortId}
              cohortTitle={cohortTitle}
              canManage={can("mentoring.balance.manage")}
            />
          )}
        </>
      )}
    </div>
  );
}

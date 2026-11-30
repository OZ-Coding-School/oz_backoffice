import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ArrowLeft, CalendarCheck, Clock, Ellipsis, Inbox, UserMinus, UserPlus, Users } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { ProfileHero } from "@/components/profile-hero";
import { SectionCard } from "@/components/section-card";
import { StatTile } from "@/components/stat-tile";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { ENROLLMENT } from "@/features/admin-students/labels";
import { hasPermissionIn, staffAccessQuery } from "@/features/staff/api";
import { formatMinutes } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { teamQuery, useDeleteTeam, useRemoveMember } from "../team-detail-api";
import type { AdminTeam } from "../teams-api";
import { AddMembersSheet, EditTeamSheet } from "./team-sheets";
import { TeamAccountTab } from "./team-account-tab";
import { ChatTab, RequestsTab, SessionsTab } from "./team-activity";

export type TeamTab = "members" | "account" | "requests" | "sessions" | "chat";

const TABS: { value: TeamTab; label: string }[] = [
  { value: "members", label: "팀원" },
  { value: "account", label: "시간 계좌" },
  { value: "requests", label: "신청" },
  { value: "sessions", label: "세션" },
  { value: "chat", label: "채팅" },
];

/** 탭마다 필요한 조회 권한 (없으면 탭을 숨긴다) */
const TAB_PERMISSION: Partial<Record<TeamTab, string>> = {
  requests: "mentoring.request.read",
  sessions: "mentoring.request.read",
  chat: "mentoring.chat.read",
};

const FAILED = "처리하지 못했어요. 잠시 후 다시 시도해 주세요.";

/** 멘토링 › 팀 관리 › 팀 상세 (F99): 머리(요약·수정·삭제) + 탭 팀원·시간 계좌·신청·세션·채팅 */
export function TeamPage({
  cohortId,
  teamId,
  tab,
  request,
  session,
}: {
  cohortId: string;
  teamId: string;
  tab: TeamTab;
  /** 신청 탭에서 연 신청 패널 */
  request?: string;
  /** 세션 패널 (세션 탭, 또는 신청 패널의 '세션 보기') */
  session?: string;
}) {
  const navigate = useNavigate();
  const team = useQuery(teamQuery(cohortId, teamId));
  const access = useQuery(staffAccessQuery);
  const cohort = access.data?.cohorts.find((c) => c.id === cohortId);
  const can = (code: string) => !!access.data && !!cohort && hasPermissionIn(access.data, code, cohort);
  const canManage = can("mentoring.team.manage");
  const cohortTitle = cohort ? `${cohort.bootcamp_name} ${cohort.cohort_number}기` : "";
  const t = team.data;
  const tabs = TABS.filter((x) => !TAB_PERMISSION[x.value] || can(TAB_PERMISSION[x.value]!));
  const go = (search: { tab?: TeamTab; request?: string; session?: string }, replace = false) =>
    void navigate({
      to: "/admin/cohorts/$cohortId/mentoring/teams/$teamId",
      params: { cohortId, teamId },
      search: { ...search, tab: search.tab === "members" ? undefined : search.tab },
      replace,
    });
  return (
    <div className="flex flex-col gap-5">
      <Link
        to="/admin/cohorts/$cohortId/mentoring/teams"
        params={{ cohortId }}
        className="inline-flex w-fit items-center gap-1.5 text-body text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ArrowLeft aria-hidden className="size-4" />팀 관리
      </Link>
      {team.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : team.isError && team.error instanceof ApiError && team.error.status === 404 ? (
        <EmptyState icon={Users} title="팀을 찾을 수 없어요" description="삭제됐거나 다른 기수의 팀이에요." />
      ) : team.isError || !t ? (
        <ErrorState onRetry={() => void team.refetch()} />
      ) : (
        <>
          <Head team={t} cohortId={cohortId} cohortTitle={cohortTitle} canManage={canManage} />
          <div className="grid grid-cols-4 gap-4">
            <StatTile icon={Users} label="팀원" value={`${t.members.length}명`} />
            <StatTile
              icon={Clock}
              label="팀 계좌 잔여"
              value={t.account ? formatMinutes(t.account.remaining_minutes) : "지급 전"}
              valueClassName={cn(!t.account && "text-muted-foreground")}
              hint={
                t.account
                  ? `차감 예정 ${formatMinutes(t.account.held_minutes)} · 사용 ${formatMinutes(t.account.used_minutes)}`
                  : undefined
              }
            />
            <StatTile icon={Inbox} label="대기 신청" value={`${t.pending_request_count}건`} />
            <StatTile
              icon={CalendarCheck}
              label="세션"
              value={`예정 ${t.upcoming_session_count}`}
              hint={`완료 ${t.completed_session_count}회`}
            />
          </div>
          <nav aria-label="팀 상세">
            <ul className="flex gap-1 border-b border-border">
              {tabs.map((x) => (
                <li key={x.value}>
                  <Link
                    to="/admin/cohorts/$cohortId/mentoring/teams/$teamId"
                    params={{ cohortId, teamId }}
                    search={x.value === "members" ? {} : { tab: x.value }}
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
          {tab === "requests" ? (
            <RequestsTab
              cohortId={cohortId}
              teamId={teamId}
              open={request}
              onOpen={(id) => go({ tab: "requests", request: id })}
              onClose={() => go({ tab: "requests" }, true)}
              onOpenSession={(id) => go({ tab: "sessions", session: id })}
              canCancel={can("mentoring.request.cancel")}
            />
          ) : tab === "sessions" ? (
            <SessionsTab
              cohortId={cohortId}
              teamId={teamId}
              open={session}
              onOpen={(id) => go({ tab: "sessions", session: id })}
              onClose={() => go({ tab: "sessions" }, true)}
              canReadRecord={can("mentoring.record.read")}
            />
          ) : tab === "chat" ? (
            <ChatTab cohortId={cohortId} teamId={teamId} />
          ) : tab === "account" ? (
            <TeamAccountTab
              team={t}
              cohortId={cohortId}
              cohortTitle={cohortTitle}
              canManage={can("mentoring.balance.manage")}
            />
          ) : (
            <MembersTab team={t} cohortId={cohortId} canManage={canManage} />
          )}
        </>
      )}
    </div>
  );
}

function Head({
  team,
  cohortId,
  cohortTitle,
  canManage,
}: {
  team: AdminTeam;
  cohortId: string;
  cohortTitle: string;
  canManage: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const mentor =
    team.mentor.display_name !== team.mentor.name
      ? `${team.mentor.display_name} (${team.mentor.name})`
      : team.mentor.name;
  return (
    <>
      <ProfileHero
        name={team.label}
        avatar={
          <span className="inline-flex size-14 shrink-0 items-center justify-center rounded-full bg-sidebar-accent text-sidebar-accent-foreground ring-4 ring-card">
            <Users aria-hidden className="size-6" />
          </span>
        }
        badges={team.name ? <Badge variant="secondary">{team.team_number}팀</Badge> : null}
        description={`${cohortTitle} · 담당 멘토 ${mentor}`}
        actions={
          canManage ? (
            <>
              <Button variant="outline" onClick={() => setEditing(true)}>
                수정
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" aria-label="더보기" className="px-2.5">
                    <Ellipsis />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="min-w-36">
                  <DropdownMenuItem className="text-destructive-text" onSelect={() => setDeleting(true)}>
                    팀 삭제
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </>
          ) : null
        }
      />
      {editing ? (
        <EditTeamSheet team={team} cohortId={cohortId} cohortTitle={cohortTitle} onClose={() => setEditing(false)} />
      ) : null}
      {deleting ? <DeleteTeamDialog team={team} cohortId={cohortId} onClose={() => setDeleting(false)} /> : null}
    </>
  );
}

function DeleteTeamDialog({ team, cohortId, onClose }: { team: AdminTeam; cohortId: string; onClose: () => void }) {
  const navigate = useNavigate();
  const del = useDeleteTeam(cohortId, team.id);
  const [error, setError] = useState<string | null>(null);
  const confirm = async () => {
    setError(null);
    try {
      await del.mutateAsync();
      toast.success(`${team.label}을 삭제했어요`);
      void navigate({ to: "/admin/cohorts/$cohortId/mentoring/teams", params: { cohortId } });
    } catch (e) {
      setError(
        e instanceof ApiError && e.code === "team_in_use"
          ? "시간 계좌나 신청 기록이 있는 팀은 삭제할 수 없어요."
          : FAILED,
      );
    }
  };
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">{team.label}을 삭제할까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          팀원은 팀 없는 수강생으로 돌아가요. 시간 계좌나 신청 기록이 있는 팀은 삭제할 수 없어요.
        </DialogDescription>
        {error ? <p className="text-body text-destructive-text">{error}</p> : null}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            돌아가기
          </Button>
          <Button variant="destructive" disabled={del.isPending} onClick={() => void confirm()}>
            삭제
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** 팀원 탭 (F99): 팀원 목록 · [팀원 추가](팀 없는 수강생) · 줄마다 [빼기](확인 창) */
function MembersTab({ team, cohortId, canManage }: { team: AdminTeam; cohortId: string; canManage: boolean }) {
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<AdminTeam["members"][number] | null>(null);
  return (
    <SectionCard
      icon={Users}
      title={`팀원 ${team.members.length}명`}
      description="팀원은 언제든 넣고 뺄 수 있어요. 뺀 팀원이 낸 팀 대기 신청은 자동으로 취소돼요."
      action={
        canManage ? (
          <Button variant="outline" onClick={() => setAdding(true)}>
            <UserPlus aria-hidden />
            팀원 추가
          </Button>
        ) : null
      }
      rows
    >
      {team.members.length === 0 ? (
        <p className="px-6 py-8 text-center text-body text-muted-foreground">아직 팀원이 없어요.</p>
      ) : (
        team.members.map((m) => (
          <div key={m.student_id} className="flex items-center gap-3 px-6 py-3">
            <Avatar name={m.name} size="sm" />
            <Link
              to="/admin/academy/students/$studentId"
              params={{ studentId: m.student_id }}
              search={{ cohort: cohortId }}
              className="text-body-strong text-foreground outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
            >
              {m.name}
            </Link>
            <Badge variant={ENROLLMENT[m.status].badge}>{ENROLLMENT[m.status].label}</Badge>
            {m.is_signed_up ? null : <Badge variant="outline">미가입</Badge>}
            <span className="flex-1" />
            {canManage ? (
              <Button variant="ghost" size="sm" onClick={() => setRemoving(m)}>
                <UserMinus aria-hidden />
                빼기
              </Button>
            ) : null}
          </div>
        ))
      )}
      {adding ? <AddMembersSheet team={team} cohortId={cohortId} onClose={() => setAdding(false)} /> : null}
      {removing ? (
        <RemoveMemberDialog team={team} cohortId={cohortId} member={removing} onClose={() => setRemoving(null)} />
      ) : null}
    </SectionCard>
  );
}

function RemoveMemberDialog({
  team,
  cohortId,
  member,
  onClose,
}: {
  team: AdminTeam;
  cohortId: string;
  member: AdminTeam["members"][number];
  onClose: () => void;
}) {
  const remove = useRemoveMember(cohortId, team.id);
  const confirm = async () => {
    try {
      const res = await remove.mutateAsync(member.student_id);
      toast.success(
        res.canceled_pending_requests > 0
          ? `${member.name}님을 뺐어요. 대기 중인 팀 신청 ${res.canceled_pending_requests}건을 취소했어요`
          : `${member.name}님을 팀에서 뺐어요`,
      );
      onClose();
    } catch {
      toast.error(FAILED);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">
          {member.name}님을 {team.label}에서 뺄까요?
        </DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {member.name}님이 낸 팀 대기 신청은 자동으로 취소돼요. 이미 승인된 팀 세션은 그대로예요.
        </DialogDescription>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            돌아가기
          </Button>
          <Button variant="destructive" disabled={remove.isPending} onClick={() => void confirm()}>
            빼기
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

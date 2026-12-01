import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import {
  CalendarCheck,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  ClipboardX,
  Clock,
  Hourglass,
  LayoutDashboard,
  ListChecks,
  UserMinus,
  Users,
  Wallet,
  VideoOff,
  type LucideIcon,
} from "lucide-react";
import { useState, type ReactNode } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { StatTile } from "@/components/stat-tile";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { addMonths } from "@/features/admin-settlements/labels";
import { holidaysQuery } from "@/features/mentor-schedule/api";
import { monthTitle } from "@/features/mentor-settlements/labels";
import { STATUS_STYLE } from "@/features/sessions/labels";
import { dayTone, weekdayTone } from "@/lib/calendar-tone";
import { formatKst, formatKstDay, formatKstDayTime, formatMinutes } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import {
  dashboardQuery,
  daySessionsQuery,
  monthGrid,
  type BalanceTotals,
  type Dashboard,
  type DashboardMentor,
  type DashboardTodos,
} from "../dashboard-api";
import type { AdminSession } from "../team-activity-api";
import { ReservationPanel } from "./reservations";

export interface DashboardSearch {
  /** YYYY-MM, 없으면 이번 달 (KST) */
  month?: string;
  /** 달력·그날 일정 멘토 필터 */
  mentor?: string;
  /** 고른 날 YYYY-MM-DD, 없으면 오늘(이번 달) 또는 그 달 1일 */
  date?: string;
  /** 제자리로 연 예약 패널 (F110) */
  request?: string;
}

/** 대시보드에서 예약 패널을 여는 링크 (F110: 예약 관리로 옮기지 않고 제자리) */
type PanelLink = {
  to: "/admin/mentoring/dashboard";
  search: DashboardSearch & { cohort: string };
};

const ALL = "all";
const WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];

/**
 * 멘토링 › 대시보드 (F106·F107·A122·A123): 요약 → 달력(멘토 필터) · 고른 날 일정 → 할 일 →
 * 멘토별 표 · 시간 계좌 사용률
 */
export function DashboardPage({ cohortId, search }: { cohortId: string; search: DashboardSearch }) {
  const navigate = useNavigate();
  const [today] = useState(() => formatKst(Date.now(), "yyyy-MM-dd"));
  const month = search.month ?? today.slice(0, 7);
  const selected = search.date?.startsWith(month) ? search.date : today.startsWith(month) ? today : `${month}-01`;
  const dashboard = useQuery(dashboardQuery(cohortId, month, search.mentor));
  const go = (next: Partial<DashboardSearch>) =>
    void navigate({
      to: "/admin/mentoring/dashboard",
      search: { ...search, cohort: cohortId, ...next },
      replace: true,
    });
  const d = dashboard.data;
  const panel = (requestId: string): PanelLink => ({
    to: "/admin/mentoring/dashboard",
    search: { ...search, cohort: cohortId, request: requestId },
  });

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={LayoutDashboard}
        title="대시보드"
        description="이 기수의 멘토링 진행 현황과 운영진이 챙길 일을 한눈에 봐요."
        actions={
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              aria-label="이전 달"
              className="px-2.5"
              onClick={() => go({ month: addMonths(month, -1), date: undefined })}
            >
              <ChevronLeft />
            </Button>
            <h2 className="min-w-28 text-center text-h3 text-foreground" aria-live="polite">
              {monthTitle(month)}
            </h2>
            <Button
              variant="outline"
              aria-label="다음 달"
              className="px-2.5"
              onClick={() => go({ month: addMonths(month, 1), date: undefined })}
            >
              <ChevronRight />
            </Button>
          </div>
        }
      />
      {dashboard.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : dashboard.isError || !d ? (
        <ErrorState onRetry={() => void dashboard.refetch()} />
      ) : (
        <>
          <Summary dashboard={d} />
          <div className="grid grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] gap-4">
            <Calendar
              dashboard={d}
              month={month}
              today={today}
              selected={selected}
              mentor={search.mentor}
              onPick={(date) => go({ date })}
              onMentor={(mentor) => go({ mentor })}
            />
            <DayCard cohortId={cohortId} day={selected} mentor={search.mentor} panel={panel} />
          </div>
          <Todos cohortId={cohortId} todos={d.todos} panel={panel} />
          <div className="grid grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)] gap-4">
            <MentorTable mentors={d.mentors} />
            <Balances oneOnOne={d.one_on_one} team={d.team} />
          </div>
        </>
      )}
      {search.request ? (
        <ReservationPanel
          cohortId={cohortId}
          requestId={search.request}
          onClose={() =>
            void navigate({
              to: "/admin/mentoring/dashboard",
              search: { ...search, cohort: cohortId, request: undefined },
            })
          }
        />
      ) : null}
    </div>
  );
}

function Card({
  title,
  icon: Icon,
  actions,
  children,
  className,
}: {
  title: string;
  icon: LucideIcon;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      aria-label={title}
      className={cn("flex flex-col gap-4 rounded-2xl border border-border bg-card p-5 shadow-sm", className)}
    >
      <div className="flex items-center gap-2">
        <span className="inline-flex size-7 items-center justify-center rounded-lg bg-sidebar-accent text-sidebar-accent-foreground">
          <Icon aria-hidden className="size-4" />
        </span>
        <h3 className="flex-1 text-body-strong text-foreground">{title}</h3>
        {actions}
      </div>
      {children}
    </section>
  );
}

function Summary({ dashboard: d }: { dashboard: Dashboard }) {
  const s = d.summary;
  return (
    <div className="grid grid-cols-4 gap-4">
      <StatTile
        icon={CalendarCheck}
        label="이달 세션"
        value={`${s.total}회`}
        hint={`예정 ${s.scheduled} · 완료 ${s.completed} · 노쇼 ${s.no_show} · 취소 ${s.canceled}`}
      />
      <StatTile icon={ListChecks} label="완료율" value={`${s.completion_rate}%`} hint="완료 ÷ 취소를 뺀 세션" />
      <StatTile icon={Hourglass} label="승인 대기 예약" value={`${s.pending_requests}건`} hint="멘토가 처리 전" />
      <StatTile icon={ClipboardX} label="기록 미제출" value={`${s.unrecorded}건`} hint="이달 시작, 멘토 기록 전" />
    </div>
  );
}

function Calendar({
  dashboard: d,
  month,
  today,
  selected,
  mentor,
  onPick,
  onMentor,
}: {
  dashboard: Dashboard;
  month: string;
  today: string;
  selected: string;
  mentor: string | undefined;
  onPick: (date: string) => void;
  onMentor: (mentor: string | undefined) => void;
}) {
  const byDay = new Map(d.days.map((day) => [day.date, day]));
  const holidayList = useQuery(holidaysQuery(`${month}-01`, monthEnd(month)));
  const holidays = new Set((holidayList.data?.items ?? []).map((h) => h.holiday_date));
  return (
    <Card
      title="월 달력"
      icon={CalendarCheck}
      actions={
        <Select value={mentor ?? ALL} onValueChange={(v) => onMentor(v === ALL ? undefined : v)}>
          <SelectTrigger aria-label="멘토" className="h-9 w-48">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>모든 멘토</SelectItem>
            {d.mentors.map((m) => (
              <SelectItem key={m.mentor_id} value={m.mentor_id}>
                {mentorLabel(m)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      }
    >
      <div role="grid" aria-label={`${monthTitle(month)} 달력`} className="grid grid-cols-7 gap-1.5">
        {WEEKDAYS.map((w, i) => (
          <span
            key={w}
            role="columnheader"
            className={cn("pb-1 text-center text-caption text-muted-foreground", weekdayTone(i))}
          >
            {w}
          </span>
        ))}
        {monthGrid(month).map((day, i) => {
          if (!day) return <span key={`blank-${i}`} aria-hidden />;
          const counts = byDay.get(day);
          const on = day === selected;
          return (
            <button
              key={day}
              type="button"
              role="gridcell"
              aria-selected={on}
              aria-label={`${formatKstDay(`${day}T12:00:00+09:00`)}${counts ? ` 세션 ${counts.total + counts.canceled}건` : ""}`}
              onClick={() => onPick(day)}
              className={cn(
                "flex h-18 flex-col items-start gap-1 rounded-lg border px-2 py-1.5 text-left outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring",
                on ? "border-primary bg-sidebar-accent/60" : "border-border",
              )}
            >
              <span
                className={cn(
                  "text-caption",
                  day === today
                    ? "inline-flex size-5 items-center justify-center rounded-full bg-primary text-primary-foreground"
                    : (dayTone(day, holidays.has(day)) ?? "text-foreground"),
                )}
              >
                {Number(day.slice(8))}
              </span>
              {counts ? (
                <span className="flex flex-wrap gap-1">
                  {counts.scheduled ? <Dot className="bg-primary" n={counts.scheduled} /> : null}
                  {counts.completed ? <Dot className="bg-success" n={counts.completed} /> : null}
                  {counts.no_show ? <Dot className="bg-destructive" n={counts.no_show} /> : null}
                  {counts.canceled ? <Dot className="bg-warning" n={counts.canceled} /> : null}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
      <p className="flex flex-wrap gap-3 text-caption text-muted-foreground">
        <Legend className="bg-primary">예정</Legend>
        <Legend className="bg-success">완료</Legend>
        <Legend className="bg-destructive">노쇼</Legend>
        <Legend className="bg-warning">취소</Legend>
      </p>
    </Card>
  );
}

/** 날짜 칸의 상태별 수: 상태 색은 띠(점)에만 (F14) */
function Dot({ className, n }: { className: string; n: number }) {
  return (
    <span className="inline-flex items-center gap-0.5 text-caption text-foreground">
      <span aria-hidden className={cn("size-1.5 rounded-full", className)} />
      {n}
    </span>
  );
}

function Legend({ className, children }: { className: string; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1">
      <span aria-hidden className={cn("size-2 rounded-full", className)} />
      {children}
    </span>
  );
}

function DayCard({
  cohortId,
  day,
  mentor,
  panel,
}: {
  cohortId: string;
  day: string;
  mentor: string | undefined;
  panel: (requestId: string) => PanelLink;
}) {
  const sessions = useQuery(daySessionsQuery(cohortId, day, mentor));
  return (
    <Card title={`${formatKstDay(`${day}T12:00:00+09:00`)} 일정`} icon={Clock}>
      {sessions.isPending ? (
        <div className="flex justify-center py-6">
          <Spinner />
        </div>
      ) : sessions.isError ? (
        <ErrorState onRetry={() => void sessions.refetch()} />
      ) : sessions.data.length === 0 ? (
        <p className="py-6 text-center text-body text-muted-foreground">이날 일정이 없어요.</p>
      ) : (
        <ul aria-label="그날 일정" className="flex max-h-120 flex-col gap-2 overflow-y-auto">
          {sessions.data.map((s) => (
            <li key={s.id}>
              <SessionCard session={s} link={panel(s.request_id)} />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function SessionCard({ session: s, link }: { session: AdminSession; link: PanelLink }) {
  const style = STATUS_STYLE[s.status];
  return (
    <Link
      {...link}
      className="relative flex flex-col gap-1 overflow-hidden rounded-xl border border-border py-2.5 pr-3 pl-4 outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring"
    >
      <span aria-hidden className={cn("absolute inset-y-0 left-0 w-1", style.bar)} />
      <span className="flex items-center gap-2">
        <span className="text-body-strong text-foreground">
          {formatKst(s.starts_at, "HH:mm")} ~ {formatKst(s.ends_at, "HH:mm")}
        </span>
        <Badge variant={style.badge}>{style.label}</Badge>
      </span>
      <span className="truncate text-body text-foreground">{s.topic}</span>
      <span className="truncate text-caption text-muted-foreground">
        {s.team_id ? `팀 ${s.team_label ?? ""}` : `1:1 ${s.requester_name}`} · 멘토 {s.mentor_display_name}
      </span>
    </Link>
  );
}

function Todos({
  cohortId,
  todos: t,
  panel,
}: {
  cohortId: string;
  todos: DashboardTodos;
  panel: (requestId: string) => PanelLink;
}) {
  return (
    <section aria-label="할 일" className="flex flex-col gap-3">
      <h3 className="text-h3 text-foreground">할 일</h3>
      <div className="grid grid-cols-3 gap-4">
        <TodoCard
          title="기록 미제출 세션"
          icon={ClipboardX}
          total={t.unrecorded.total}
          empty="기록을 기다리는 세션이 없어요"
          more={
            <Link
              to="/admin/mentoring/reservations"
              search={{ cohort: cohortId, tab: "unrecorded" }}
              className="text-caption text-primary-text hover:underline"
            >
              모두 보기
            </Link>
          }
        >
          {t.unrecorded.items.map((s) => (
            <TodoRow
              key={s.session_id}
              link={panel(s.request_id)}
              title={s.title}
              sub={formatKstDayTime(s.starts_at)}
            />
          ))}
        </TodoCard>
        <TodoCard
          title="남은 시간 부족"
          icon={Wallet}
          total={t.low_balance.total}
          empty="남은 시간이 부족한 계좌가 없어요"
        >
          {t.low_balance.items.map((o) => (
            <TodoRow
              key={o.owner_id}
              link={ownerLink(cohortId, o.kind, o.owner_id)}
              title={o.kind === "TEAM" ? `팀 ${o.name}` : o.name}
              sub={`남은 ${formatMinutes(o.remaining_minutes ?? 0)}`}
            />
          ))}
        </TodoCard>
        <TodoCard
          title="시간 미지급"
          icon={CircleAlert}
          total={t.ungranted.total}
          empty="시간을 받지 않은 수강생·팀이 없어요"
          more={
            <Link
              to="/admin/mentoring/one-on-one"
              search={{ cohort: cohortId }}
              className="text-caption text-primary-text hover:underline"
            >
              1:1 멘토링
            </Link>
          }
        >
          {t.ungranted.items.map((o) => (
            <TodoRow
              key={o.owner_id}
              link={ownerLink(cohortId, o.kind, o.owner_id)}
              title={o.kind === "TEAM" ? `팀 ${o.name}` : o.name}
              sub={o.kind === "TEAM" ? "팀 계좌 없음" : "1:1 계좌 없음"}
            />
          ))}
        </TodoCard>
        <TodoCard
          title="팀 미배정 수강생"
          icon={UserMinus}
          total={t.unassigned.total}
          empty="모든 수강생이 팀에 있어요"
          more={
            <Link
              to="/admin/mentoring/teams"
              search={{ cohort: cohortId }}
              className="text-caption text-primary-text hover:underline"
            >
              팀 멘토링
            </Link>
          }
        >
          {t.unassigned.items.map((s) => (
            <TodoRow
              key={s.student_id}
              link={ownerLink(cohortId, "STUDENT", s.student_id)}
              title={s.name}
              sub="팀 없음"
            />
          ))}
        </TodoCard>
        <TodoCard
          title="녹화 수집 실패"
          icon={VideoOff}
          total={t.recording_failed.total}
          empty="정리에 실패한 녹화가 없어요"
        >
          {t.recording_failed.items.map((s) => (
            <TodoRow
              key={s.session_id}
              link={panel(s.request_id)}
              title={s.title}
              sub={formatKstDayTime(s.starts_at)}
            />
          ))}
        </TodoCard>
      </div>
    </section>
  );
}

type TodoLink =
  | PanelLink
  | { to: "/admin/mentoring/one-on-one/$studentId"; params: { studentId: string }; search: { cohort: string } }
  | { to: "/admin/mentoring/teams/$teamId"; params: { teamId: string }; search: { cohort: string } };

function ownerLink(cohortId: string, kind: "STUDENT" | "TEAM", id: string): TodoLink {
  return kind === "TEAM"
    ? { to: "/admin/mentoring/teams/$teamId", params: { teamId: id }, search: { cohort: cohortId } }
    : { to: "/admin/mentoring/one-on-one/$studentId", params: { studentId: id }, search: { cohort: cohortId } };
}

function TodoCard({
  title,
  icon: Icon,
  total,
  empty,
  more,
  children,
}: {
  title: string;
  icon: LucideIcon;
  total: number;
  empty: string;
  more?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="flex flex-col gap-3 rounded-2xl border border-border bg-card p-4 shadow-sm">
      <div className="flex items-center gap-2">
        <Icon aria-hidden className="size-4 text-muted-foreground" />
        <h4 className="flex-1 text-body-strong text-foreground">{title}</h4>
        <Badge variant={total ? "warning" : "secondary"}>{total}건</Badge>
      </div>
      {total === 0 ? (
        <p className="text-caption text-muted-foreground">{empty}</p>
      ) : (
        <ul className="flex flex-col">{children}</ul>
      )}
      {total > 5 && more ? <div className="flex justify-end">{more}</div> : null}
    </section>
  );
}

function TodoRow({ link, title, sub }: { link: TodoLink; title: string; sub: string }) {
  return (
    <li>
      <Link
        {...link}
        className="flex items-center gap-2 rounded-lg px-2 py-1.5 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
      >
        <span className="min-w-0 flex-1 truncate text-body text-foreground">{title}</span>
        <span className="shrink-0 text-caption text-muted-foreground">{sub}</span>
      </Link>
    </li>
  );
}

function mentorLabel(m: DashboardMentor): string {
  return m.mentor_display_name && m.mentor_display_name !== m.mentor_name && m.mentor_name
    ? `${m.mentor_display_name} (${m.mentor_name})`
    : m.mentor_display_name || m.mentor_name || "멘토";
}

const MENTOR_COLUMNS = "grid grid-cols-[minmax(0,1.6fr)_repeat(6,minmax(0,1fr))] items-center gap-2";

function MentorTable({ mentors }: { mentors: DashboardMentor[] }) {
  return (
    <Card title="멘토별 세션" icon={Users}>
      {mentors.length === 0 ? (
        <EmptyState icon={Users} title="이달에 배정·세션이 있는 멘토가 없어요" />
      ) : (
        <div role="table" aria-label="멘토별 세션" className="overflow-hidden rounded-xl border border-border">
          <div
            role="row"
            className={cn(
              MENTOR_COLUMNS,
              "border-b border-border bg-muted px-4 py-2 text-caption text-muted-foreground",
            )}
          >
            {["멘토", "예정", "완료", "노쇼", "취소", "이달", "누적"].map((h, i) => (
              <span key={h} role="columnheader" className={cn(i > 0 && "text-right")}>
                {h}
              </span>
            ))}
          </div>
          {mentors.map((m) => (
            <div
              key={m.mentor_id}
              role="row"
              aria-label={mentorLabel(m)}
              className={cn(MENTOR_COLUMNS, "border-b border-border px-4 py-2.5 text-body last:border-b-0")}
            >
              <span role="cell" className="truncate text-body-strong text-foreground">
                {mentorLabel(m)}
              </span>
              {[
                m.month.scheduled,
                m.month.completed,
                m.month.no_show,
                m.month.canceled,
                m.month.total,
                m.cohort_total,
              ].map((n, i) => (
                <span key={i} role="cell" className="text-right text-foreground">
                  {n}
                </span>
              ))}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function Balances({ oneOnOne, team }: { oneOnOne: BalanceTotals; team: BalanceTotals }) {
  return (
    <Card title="시간 계좌 사용률" icon={Wallet}>
      <BalanceBar label="1:1" totals={oneOnOne} />
      <BalanceBar label="팀" totals={team} />
      <p className="flex flex-wrap gap-3 text-caption text-muted-foreground">
        <Legend className="bg-primary">사용</Legend>
        <Legend className="bg-warning">차감 예정</Legend>
        <Legend className="bg-muted-foreground/30">남은 시간</Legend>
      </p>
    </Card>
  );
}

function BalanceBar({ label, totals: b }: { label: string; totals: BalanceTotals }) {
  const pct = (n: number) => (b.total_minutes ? (n / b.total_minutes) * 100 : 0);
  const usage = b.total_minutes ? Math.round(((b.used_minutes + b.held_minutes) / b.total_minutes) * 100) : 0;
  return (
    <div role="group" aria-label={`${label} 계좌`} className="flex flex-col gap-1.5">
      <div className="flex items-baseline gap-2">
        <span className="text-body-strong text-foreground">{label}</span>
        <span className="text-caption text-muted-foreground">계좌 {b.account_count}개</span>
        <span className="flex-1" />
        <span className="text-body-strong text-foreground">{usage}%</span>
      </div>
      <div className="flex h-2.5 overflow-hidden rounded-full bg-muted-foreground/30">
        <span className="bg-primary" style={{ width: `${pct(b.used_minutes)}%` }} />
        <span className="bg-warning" style={{ width: `${pct(b.held_minutes)}%` }} />
      </div>
      <span className="text-caption text-muted-foreground">
        사용 {formatMinutes(b.used_minutes)} · 차감 예정 {formatMinutes(b.held_minutes)} · 남은{" "}
        {formatMinutes(b.remaining_minutes)} / 지급 {formatMinutes(b.total_minutes)}
      </span>
    </div>
  );
}

/** 'YYYY-MM'의 마지막 날 'YYYY-MM-DD' */
function monthEnd(month: string): string {
  const [y, m] = month.split("-").map(Number) as [number, number];
  return new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
}

import { useQuery } from "@tanstack/react-query";
import { Link, type LinkProps } from "@tanstack/react-router";
import {
  CalendarClock,
  ChevronRight,
  CircleCheck,
  FileSignature,
  LayoutGrid,
  ReceiptText,
  ShieldQuestion,
  UserCheck,
  type LucideIcon,
} from "lucide-react";
import type { ReactNode } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { SectionCard } from "@/components/section-card";
import { Badge } from "@/components/ui/badge";
import { Spinner } from "@/components/ui/spinner";
import type { Me } from "@/features/auth/api";
import { cn } from "@/lib/utils";

import { staffAccessQuery } from "../api";
import { adminHomeQuery, monthLabel, type AdminHome, type HomeMentoringTodo } from "../home-api";

/** 운영진 홈 = 처리할 일 (F106·F109): 위 요약 3칸(가입 승인·계약·정산) + 아래 멘토링 기수별. 건수만, 누르면 해당 화면 */
export function StaffHome({ me }: { me: Me }) {
  const access = useQuery(staffAccessQuery);
  const noAccess = !!access.data && !access.data.is_super_admin && access.data.permissions.length === 0;
  const home = useQuery({ ...adminHomeQuery, enabled: !!access.data && !noAccess });
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={LayoutGrid}
        title={`안녕하세요, ${me.name}님`}
        description="오늘 처리할 일을 모아 볼 수 있어요."
      />
      {noAccess ? (
        <EmptyState
          icon={ShieldQuestion}
          title="아직 받은 권한이 없어요"
          description="담당 과정·기수가 정해지면 메뉴가 열려요. 운영 관리자에게 문의해 주세요."
        />
      ) : home.isError ? (
        <ErrorState onRetry={() => void home.refetch()} />
      ) : !home.data ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : (
        <Todos home={home.data} />
      )}
    </div>
  );
}

const GRID_COLUMNS = ["", "grid-cols-1", "grid-cols-2", "grid-cols-3"] as const;

function Todos({ home }: { home: AdminHome }) {
  const cards = [
    home.approvals ? <ApprovalsCard key="approvals" approvals={home.approvals} /> : null,
    home.contracts ? <ContractsCard key="contracts" contracts={home.contracts} /> : null,
    home.settlements ? <SettlementsCard key="settlements" settlements={home.settlements} /> : null,
  ].filter(Boolean);
  if (isAllClear(home)) {
    return (
      <EmptyState icon={CircleCheck} title="처리할 일이 없어요" description="새로 처리할 일이 생기면 여기에 모여요." />
    );
  }
  return (
    <>
      {cards.length ? <div className={cn("grid items-start gap-4", GRID_COLUMNS[cards.length])}>{cards}</div> : null}
      {home.mentoring ? <MentoringTable rows={home.mentoring} /> : null}
    </>
  );
}

function isAllClear(home: AdminHome): boolean {
  const a = home.approvals;
  const c = home.contracts;
  return (
    !(a && (a.students || a.mentors || a.staff)) &&
    !(c && (c.draft || c.in_progress || c.ending_soon)) &&
    !home.settlements?.length &&
    !home.mentoring?.length
  );
}

type To = Pick<LinkProps, "to" | "search">;

function CountRow({ label, count, link, sub }: { label: ReactNode; count?: number; link: To; sub?: string }) {
  return (
    <Link
      {...link}
      className="flex items-center gap-3 px-5 py-3 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset md:px-6"
    >
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-body text-foreground">{label}</span>
        {sub ? <span className="text-caption text-muted-foreground">{sub}</span> : null}
      </span>
      {count !== undefined ? <Badge variant="warning">{count}건</Badge> : null}
      <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
    </Link>
  );
}

function TodoCard({ icon, title, children }: { icon: LucideIcon; title: string; children: ReactNode[] }) {
  const rows = children.filter(Boolean);
  return (
    <SectionCard icon={icon} title={title} rows>
      {rows.length ? rows : <p className="px-5 py-4 text-caption text-muted-foreground md:px-6">처리할 일이 없어요</p>}
    </SectionCard>
  );
}

function ApprovalsCard({ approvals }: { approvals: NonNullable<AdminHome["approvals"]> }) {
  const to = "/admin/members/approvals" as const;
  return (
    <TodoCard icon={UserCheck} title="가입 승인 대기">
      {[
        approvals.students ? (
          <CountRow key="s" label="수강생" count={approvals.students} link={{ to, search: {} }} />
        ) : null,
        approvals.mentors ? (
          <CountRow key="m" label="멘토·강사" count={approvals.mentors} link={{ to, search: { tab: "mentor" } }} />
        ) : null,
        approvals.staff ? (
          <CountRow key="st" label="운영진" count={approvals.staff} link={{ to, search: { tab: "staff" } }} />
        ) : null,
      ]}
    </TodoCard>
  );
}

function ContractsCard({ contracts }: { contracts: NonNullable<AdminHome["contracts"]> }) {
  const link = { to: "/admin/administration/contracts", search: {} } as const;
  return (
    <TodoCard icon={FileSignature} title="계약">
      {[
        contracts.draft ? <CountRow key="d" label="작성 중" count={contracts.draft} link={link} /> : null,
        contracts.in_progress ? <CountRow key="p" label="서명 대기" count={contracts.in_progress} link={link} /> : null,
        contracts.ending_soon ? (
          <CountRow key="e" label="30일 안에 끝나는 계약" count={contracts.ending_soon} link={link} />
        ) : null,
      ]}
    </TodoCard>
  );
}

function SettlementsCard({ settlements }: { settlements: NonNullable<AdminHome["settlements"]> }) {
  return (
    <TodoCard icon={ReceiptText} title="정산 마감 대기">
      {settlements.map((s) => (
        <CountRow
          key={`${s.cohort.id}-${s.month}`}
          label={`${s.cohort.bootcamp_name} ${s.cohort.cohort_number}기 · ${monthLabel(s.month)}`}
          sub={[
            s.unsettled_sessions ? `집계 안 된 세션 ${s.unsettled_sessions}` : null,
            s.open_settlements ? `마감 안 한 정산서 ${s.open_settlements}` : null,
          ]
            .filter(Boolean)
            .join(" · ")}
          link={{ to: "/admin/administration/settlements", search: { cohort: s.cohort.id, month: s.month } }}
        />
      ))}
    </TodoCard>
  );
}

const MENTORING_COLUMNS = "grid grid-cols-[minmax(0,2fr)_repeat(6,minmax(0,1fr))] items-center gap-3";

type MentoringKey = Exclude<keyof HomeMentoringTodo, "cohort">;

const MENTORING_ITEMS: { key: MentoringKey; label: string; link: (cohort: string) => To }[] = [
  {
    key: "pending_requests",
    label: "승인 대기 예약",
    link: (cohort) => ({ to: "/admin/mentoring/reservations", search: { cohort, tab: "pending" } }),
  },
  {
    key: "unrecorded",
    label: "기록 미제출",
    link: (cohort) => ({ to: "/admin/mentoring/reservations", search: { cohort, tab: "unrecorded" } }),
  },
  { key: "low_balance", label: "남은 시간 부족", link: dashboard },
  { key: "ungranted", label: "시간 미지급", link: dashboard },
  { key: "unassigned", label: "팀 미배정", link: dashboard },
  { key: "recording_failed", label: "녹화 수집 실패", link: dashboard },
];

function dashboard(cohort: string): To {
  return { to: "/admin/mentoring/dashboard", search: { cohort } };
}

function MentoringTable({ rows }: { rows: HomeMentoringTodo[] }) {
  return (
    <SectionCard icon={CalendarClock} title="멘토링 할 일" description="담당 진행 중 기수">
      {rows.length === 0 ? (
        <p className="text-caption text-muted-foreground">진행 중 기수에 처리할 일이 없어요</p>
      ) : (
        <div role="table" aria-label="멘토링 할 일" className="overflow-hidden rounded-xl border border-border">
          <div
            role="row"
            className={cn(
              MENTORING_COLUMNS,
              "border-b border-border bg-muted px-4 py-2 text-caption text-muted-foreground",
            )}
          >
            <span role="columnheader">기수</span>
            {MENTORING_ITEMS.map((item) => (
              <span key={item.key} role="columnheader" className="text-right">
                {item.label}
              </span>
            ))}
          </div>
          {rows.map((row) => {
            const name = `${row.cohort.bootcamp_name} ${row.cohort.cohort_number}기`;
            return (
              <div
                key={row.cohort.id}
                role="row"
                aria-label={name}
                className={cn(MENTORING_COLUMNS, "border-b border-border px-4 py-2.5 text-body last:border-b-0")}
              >
                <span role="cell" className="truncate">
                  <Link
                    {...dashboard(row.cohort.id)}
                    className="rounded text-body-strong text-foreground outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {name}
                  </Link>
                </span>
                {MENTORING_ITEMS.map((item) => (
                  <span key={item.key} role="cell" className="text-right">
                    {row[item.key] ? (
                      <Link
                        {...item.link(row.cohort.id)}
                        aria-label={`${name} ${item.label} ${row[item.key]}건`}
                        className="rounded px-1 text-body-strong text-foreground outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        {row[item.key]}
                      </Link>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </span>
                ))}
              </div>
            );
          })}
        </div>
      )}
    </SectionCard>
  );
}

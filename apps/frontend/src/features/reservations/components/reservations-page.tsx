import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CalendarCheck } from "lucide-react";
import { useMemo } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { PageHeader } from "@/components/page-header";
import { Spinner } from "@/components/ui/spinner";
import { enrollmentsQuery } from "@/features/member/api";
import { RequestCard } from "@/features/requests/components/request-card";
import { cn } from "@/lib/utils";

import { myReservationsQuery, RESERVATION_TABS, type ReservationTab } from "../api";

const EMPTY: Record<ReservationTab, { title: string; description?: string }> = {
  upcoming: { title: "다가오는 멘토링이 없어요", description: "멘토가 신청을 승인하면 여기에 세션이 생겨요." },
  pending: { title: "승인을 기다리는 예약이 없어요" },
  past: { title: "아직 지난 멘토링이 없어요", description: "멘토링이 끝나면 여기에서 다시 볼 수 있어요." },
  closed: { title: "취소되거나 반려된 예약이 없어요" },
};

/** 수강생 내 예약 (F103): 탭 다가오는·승인 대기·지난 멘토링·취소·반려 + 건수 (A119) */
export function ReservationsPage({ tab }: { tab: ReservationTab }) {
  const list = useInfiniteQuery(myReservationsQuery(tab));
  const enrollments = useQuery(enrollmentsQuery);
  const myStudentIds = useMemo(() => new Set((enrollments.data ?? []).map((e) => e.student_id)), [enrollments.data]);
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const counts = list.data?.pages[0]?.view_counts;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={CalendarCheck}
        title="내 예약"
        description="보낸 멘토링 신청과 세션을 한곳에서 봐요. 끝난 멘토링은 다시 볼 수 있어요."
      />
      <nav aria-label="예약 보기" className="-mx-4 overflow-x-auto px-4 md:mx-0 md:px-0">
        <ul className="flex min-w-max gap-1 border-b border-border">
          {RESERVATION_TABS.map((t) => {
            const active = t.value === tab;
            return (
              <li key={t.value}>
                <Link
                  to="/mentoring/reservations"
                  search={t.value === "upcoming" ? {} : { tab: t.value }}
                  aria-current={active ? "page" : undefined}
                  aria-label={counts ? `${t.label} ${counts[t.value]}` : t.label}
                  className={cn(
                    "-mb-px inline-flex h-10 items-center gap-1.5 border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    active
                      ? "border-primary text-primary-text"
                      : "border-transparent text-muted-foreground hover:text-foreground",
                  )}
                >
                  {t.label}
                  {counts ? <span>{counts[t.value]}</span> : null}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      {list.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : list.isError ? (
        <ErrorState onRetry={() => void list.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState icon={CalendarCheck} title={EMPTY[tab].title} description={EMPTY[tab].description} />
      ) : (
        <ul className="flex flex-col gap-3">
          {items.map((r) => (
            <li key={r.id}>
              <RequestCard request={r} mine={myStudentIds.has(r.requester_id)} />
            </li>
          ))}
        </ul>
      )}
      {list.hasNextPage ? (
        <LoadMore
          loading={list.isFetchingNextPage}
          label="다음 예약을 불러오는 중…"
          onVisible={() => void list.fetchNextPage()}
        />
      ) : null}
    </div>
  );
}

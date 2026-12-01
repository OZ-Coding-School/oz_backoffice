import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { CalendarCheck, Search } from "lucide-react";
import { useEffect, useState } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { hasPermissionIn, staffAccessQuery } from "@/features/staff/api";
import { useDebounced } from "@/lib/use-debounced";
import { cn } from "@/lib/utils";

import { cohortReservationsQuery, type ReservationTab } from "../team-activity-api";
import { cohortMentorsQuery } from "../teams-api";
import { ReservationSheet, ReservationTable } from "./reservations";

export interface ReservationsSearch {
  tab?: Exclude<ReservationTab, "all">;
  q?: string;
  mentor?: string;
  kind?: "one" | "team";
  /** 예약 패널 */
  request?: string;
}

const TABS: { value: ReservationTab; label: string }[] = [
  { value: "all", label: "전체" },
  { value: "pending", label: "승인 대기" },
  { value: "approved", label: "확정" },
  { value: "closed", label: "반려·취소" },
  { value: "unrecorded", label: "기록 미제출" },
];

const ALL_MENTORS = "all";
type Kind = "all" | "one" | "team";

/** 멘토링 › 예약 관리 (F102·F102-2·A118): 탭 + 건수, 멘토·종류·검색 필터, 행 → 예약 패널 */
export function ReservationsPage({ cohortId, search }: { cohortId: string; search: ReservationsSearch }) {
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  const cohort = access.data?.cohorts.find((c) => c.id === cohortId);
  const can = (code: string) => !!access.data && !!cohort && hasPermissionIn(access.data, code, cohort);
  const canMentors = can("mentoring.assignment.read");
  const mentors = useQuery({ ...cohortMentorsQuery(cohortId), enabled: canMentors });
  const tab = search.tab ?? "all";
  const list = useInfiniteQuery(
    cohortReservationsQuery(cohortId, { tab, q: search.q, mentorId: search.mentor, kind: search.kind }),
  );
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const counts = list.data?.pages[0]?.counts;
  const opened = items.find((r) => r.id === search.request);
  const [q, setQ] = useState(search.q ?? "");
  const debounced = useDebounced(q.trim());
  const filtered = !!(search.q || search.mentor || search.kind);

  const go = (next: Partial<ReservationsSearch>, replace = false) =>
    void navigate({
      to: "/admin/mentoring/reservations",
      search: { ...search, cohort: cohortId, request: undefined, ...next },
      replace,
    });

  // 검색어는 입력이 멈추면 주소에 반영한다
  useEffect(() => {
    if ((search.q ?? "") === debounced) return;
    void navigate({
      to: "/admin/mentoring/reservations",
      search: { ...search, cohort: cohortId, request: undefined, q: debounced || undefined },
      replace: true,
    });
  }, [debounced, search, navigate, cohortId]);

  const count = (t: ReservationTab): number | null => {
    if (!counts) return null;
    if (t === "all") return counts.PENDING + counts.APPROVED + counts.REJECTED + counts.CANCELED;
    if (t === "pending") return counts.PENDING;
    if (t === "approved") return counts.APPROVED;
    if (t === "closed") return counts.REJECTED + counts.CANCELED;
    return counts.unrecorded;
  };

  // 끝난 배정도 멘토는 한 번만 (배정마다 한 줄이라 같은 멘토가 겹칠 수 있다)
  const mentorOptions = [...new Map((mentors.data ?? []).map((a) => [a.mentor_id, a])).values()];

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={CalendarCheck}
        title="예약 관리"
        description="이 기수의 1:1·팀 멘토링 예약과 연결된 세션을 한곳에서 봐요."
      />
      <div className="flex flex-wrap items-center gap-3">
        <Segmented<Kind>
          label="종류"
          className="w-60"
          value={search.kind ?? "all"}
          onChange={(v) => go({ kind: v === "all" ? undefined : v })}
          options={[
            { value: "all", label: "전체" },
            { value: "one", label: "1:1" },
            { value: "team", label: "팀" },
          ]}
        />
        {canMentors ? (
          <Select
            value={search.mentor ?? ALL_MENTORS}
            onValueChange={(v) => go({ mentor: v === ALL_MENTORS ? undefined : v })}
          >
            <SelectTrigger aria-label="멘토" className="w-52">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL_MENTORS}>모든 멘토</SelectItem>
              {mentorOptions.map((a) => (
                <SelectItem key={a.mentor_id} value={a.mentor_id}>
                  {a.mentor_display_name !== a.mentor_name
                    ? `${a.mentor_display_name} (${a.mentor_name})`
                    : a.mentor_name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : null}
        <span className="flex-1" />
        <div className="relative w-65">
          <Search aria-hidden className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            aria-label="예약 검색"
            placeholder="신청자·주제 검색"
            value={q}
            maxLength={50}
            onChange={(e) => setQ(e.target.value)}
            className="pl-9"
          />
        </div>
      </div>
      <nav aria-label="예약 상태">
        <ul className="flex gap-1 border-b border-border">
          {TABS.map((t) => {
            const n = count(t.value);
            return (
              <li key={t.value}>
                <Link
                  to="/admin/mentoring/reservations"
                  search={{
                    ...search,
                    cohort: cohortId,
                    request: undefined,
                    tab: t.value === "all" ? undefined : t.value,
                  }}
                  aria-current={t.value === tab ? "page" : undefined}
                  aria-label={n === null ? t.label : `${t.label} ${n}`}
                  className={cn(
                    "-mb-px inline-flex h-10 items-center gap-1.5 border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    t.value === tab
                      ? "border-primary text-primary-text"
                      : "border-transparent text-muted-foreground hover:text-foreground",
                  )}
                >
                  {t.label}
                  {n !== null ? <span>{n}</span> : null}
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
        <EmptyState
          icon={CalendarCheck}
          title={
            filtered
              ? "조건에 맞는 예약이 없어요"
              : tab === "unrecorded"
                ? "기록을 기다리는 세션이 없어요"
                : "이 상태의 예약이 없어요"
          }
        />
      ) : (
        <ReservationTable
          items={items}
          label="예약"
          open={search.request}
          onOpen={(id) => go({ request: id })}
          hasNextPage={!!list.hasNextPage}
          loadingMore={list.isFetchingNextPage}
          onLoadMore={() => void list.fetchNextPage()}
        />
      )}
      {opened ? (
        <ReservationSheet
          cohortId={cohortId}
          request={opened}
          canCancel={can("mentoring.request.cancel")}
          canReadRecord={can("mentoring.record.read")}
          onClose={() => go({}, true)}
        />
      ) : null}
    </div>
  );
}

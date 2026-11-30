import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { Search, UserRound, Wallet } from "lucide-react";
import { useEffect, useState } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { PageHeader } from "@/components/page-header";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Spinner } from "@/components/ui/spinner";
import { cohortSettingsQuery } from "@/features/admin-academy/api";
import { ENROLLMENT } from "@/features/admin-students/labels";
import { hasPermissionIn, staffAccessQuery } from "@/features/staff/api";
import { formatMinutes } from "@/lib/datetime";
import { useDebounced } from "@/lib/use-debounced";
import { cn } from "@/lib/utils";

import { menteesQuery, type EnrollmentStatus, type Mentee } from "../mentees-api";
import { GrantSheet, type GrantTarget } from "./grant-sheet";

export type OneOnOneScope = "enrolled" | "all";

export interface OneOnOneSearch {
  q?: string;
  /** 없으면 수강 중만 */
  scope?: "all";
}

const ENROLLED: readonly EnrollmentStatus[] = ["ENROLLED"];
const COLUMNS =
  "grid grid-cols-[40px_minmax(0,1.4fr)_minmax(0,0.9fr)_minmax(0,1fr)_120px_88px_96px] items-center gap-3";

/** 1:1 멘토링 (F101·A59): 표 · 이름 검색 · 수강 중/전체 · 체크 → 떠오르는 막대 → 1:1 시간 지급 */
export function OneOnOnePage({ cohortId, search }: { cohortId: string; search: OneOnOneSearch }) {
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  const settings = useQuery(cohortSettingsQuery(cohortId));
  const statuses = search.scope === "all" ? [] : ENROLLED;
  const list = useInfiniteQuery(menteesQuery(cohortId, search.q ?? "", statuses));
  // 전체 지급 대상(수강 중 전체) 수: 수강 중 목록의 total
  const enrolled = useInfiniteQuery(menteesQuery(cohortId, "", ENROLLED));
  const cohort = access.data?.cohorts.find((c) => c.id === cohortId);
  const canGrant = !!access.data && !!cohort && hasPermissionIn(access.data, "mentoring.balance.manage", cohort);
  const title = cohort ? `${cohort.bootcamp_name} ${cohort.cohort_number}기` : "";
  const [q, setQ] = useState(search.q ?? "");
  const debounced = useDebounced(q.trim());
  const [picked, setPicked] = useState<Mentee[]>([]);
  const [grant, setGrant] = useState<{ targets: GrantTarget[] | null } | null>(null);
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const allowOne = settings.data?.allow_1_on_1 ?? true;

  // 검색어는 입력이 멈추면 주소에 반영한다
  useEffect(() => {
    if ((search.q ?? "") === debounced) return;
    void navigate({
      to: "/admin/cohorts/$cohortId/mentoring/one-on-one",
      params: { cohortId },
      search: { ...search, q: debounced || undefined },
      replace: true,
    });
  }, [debounced, search, navigate, cohortId]);

  const toggle = (m: Mentee) =>
    setPicked((p) =>
      p.some((x) => x.student_id === m.student_id) ? p.filter((x) => x.student_id !== m.student_id) : [...p, m],
    );

  return (
    <div className={cn("flex flex-col gap-6", picked.length > 0 && "pb-4")}>
      <PageHeader
        icon={UserRound}
        title="1:1 멘토링"
        description="수강생별 1:1 시간 계좌와 예약을 보고 시간을 지급해요."
        actions={
          canGrant && allowOne ? (
            <Button variant="outline" onClick={() => setGrant({ targets: null })}>
              <Wallet aria-hidden />
              전체 지급
            </Button>
          ) : null
        }
      />
      <div className="flex items-center justify-between gap-3">
        <Segmented<OneOnOneScope>
          label="수강 상태"
          className="w-56"
          value={search.scope === "all" ? "all" : "enrolled"}
          onChange={(v) =>
            void navigate({
              to: "/admin/cohorts/$cohortId/mentoring/one-on-one",
              params: { cohortId },
              search: { ...search, scope: v === "all" ? "all" : undefined },
            })
          }
          options={[
            { value: "enrolled", label: "수강 중" },
            { value: "all", label: "전체" },
          ]}
        />
        <div className="relative w-65">
          <Search aria-hidden className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            aria-label="수강생 검색"
            placeholder="이름 검색"
            value={q}
            maxLength={50}
            onChange={(e) => setQ(e.target.value)}
            className="pl-9"
          />
        </div>
      </div>

      {list.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : list.isError ? (
        <ErrorState onRetry={() => void list.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={UserRound}
          title={search.q ? "찾는 수강생이 없어요" : "이 기수에 수강생이 없어요"}
          {...(search.q ? { description: "이름을 다시 확인해 주세요." } : {})}
        />
      ) : (
        <MenteeTable
          cohortId={cohortId}
          mentees={items}
          picked={picked}
          selectable={canGrant && allowOne}
          onToggle={toggle}
          onAll={setPicked}
          hasNextPage={!!list.hasNextPage}
          loadingMore={list.isFetchingNextPage}
          onLoadMore={() => void list.fetchNextPage()}
        />
      )}

      {picked.length > 0 ? (
        <div className="sticky bottom-4 z-10">
          <div className="flex items-center gap-3 rounded-2xl border border-primary/40 bg-card/95 px-5 py-3 shadow-lg backdrop-blur">
            <span aria-hidden className="size-2 rounded-full bg-primary" />
            <span className="flex-1 text-body text-foreground">{picked.length}명 선택</span>
            <Button variant="ghost" onClick={() => setPicked([])}>
              선택 해제
            </Button>
            <Button onClick={() => setGrant({ targets: picked.map((m) => ({ id: m.student_id, label: m.name })) })}>
              <Wallet aria-hidden />
              시간 지급
            </Button>
          </div>
        </div>
      ) : null}

      {grant ? (
        <GrantSheet
          kind="student"
          cohortId={cohortId}
          cohortTitle={title}
          targets={grant.targets}
          allCount={enrolled.data?.pages[0]?.total ?? 0}
          defaultMinutes={settings.data?.default_1on1_minutes ?? 0}
          onClose={(done) => {
            setGrant(null);
            if (done) setPicked([]);
          }}
        />
      ) : null}
    </div>
  );
}

function MenteeTable({
  cohortId,
  mentees,
  picked,
  selectable,
  onToggle,
  onAll,
  hasNextPage,
  loadingMore,
  onLoadMore,
}: {
  cohortId: string;
  mentees: Mentee[];
  picked: Mentee[];
  selectable: boolean;
  onToggle: (m: Mentee) => void;
  onAll: (m: Mentee[]) => void;
  hasNextPage: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
}) {
  const pickedIds = new Set(picked.map((m) => m.student_id));
  const all = mentees.length > 0 && mentees.every((m) => pickedIds.has(m.student_id));
  return (
    <div
      role="table"
      aria-label="1:1 멘토링 수강생"
      className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
    >
      <div
        role="row"
        className={cn(COLUMNS, "border-b border-border bg-muted px-4 py-2.5 text-caption text-muted-foreground")}
      >
        <span role="columnheader">
          {selectable ? (
            <Checkbox
              aria-label="모든 수강생 고르기"
              checked={all ? true : picked.length > 0 ? "indeterminate" : false}
              onCheckedChange={() => onAll(all ? [] : mentees)}
            />
          ) : null}
        </span>
        <span role="columnheader">수강생</span>
        <span role="columnheader">수강 상태</span>
        <span role="columnheader">소속 팀</span>
        <span role="columnheader" className="text-right">
          1:1 잔여
        </span>
        <span role="columnheader" className="text-right">
          대기 예약
        </span>
        <span role="columnheader" className="text-right">
          세션 예정·완료
        </span>
      </div>
      {mentees.map((m) => {
        const on = pickedIds.has(m.student_id);
        return (
          <div
            key={m.student_id}
            role="row"
            aria-label={m.name}
            className={cn(
              COLUMNS,
              "relative border-b border-border px-4 py-3 last:border-b-0 hover:bg-muted/50",
              on && "bg-sidebar-accent/40",
            )}
          >
            <span role="cell" className="relative z-10">
              {selectable ? (
                <Checkbox aria-label={`${m.name} 고르기`} checked={on} onCheckedChange={() => onToggle(m)} />
              ) : null}
            </span>
            <span role="cell" className="flex min-w-0 items-center gap-2">
              <Avatar name={m.name} size="sm" />
              {/* 행 전체를 누르면 상세 (F101): 링크를 행 크기로 늘린다 */}
              <Link
                to="/admin/cohorts/$cohortId/mentoring/one-on-one/$studentId"
                params={{ cohortId, studentId: m.student_id }}
                className="truncate text-body-strong text-foreground outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset"
              >
                {m.name}
              </Link>
              {m.is_signed_up ? null : <Badge variant="outline">미가입</Badge>}
            </span>
            <span role="cell">
              <Badge variant={ENROLLMENT[m.status].badge}>{ENROLLMENT[m.status].label}</Badge>
            </span>
            <span role="cell" className="truncate text-body text-foreground">
              {m.team ? m.team.label : <span className="text-muted-foreground">없음</span>}
            </span>
            <span role="cell" className="text-right">
              {m.account ? (
                <span className="inline-flex items-center gap-1.5">
                  {m.account.is_expired ? <Badge variant="outline">만료</Badge> : null}
                  <span className="text-body-strong text-foreground">{formatMinutes(m.account.remaining_minutes)}</span>
                </span>
              ) : (
                <span className="text-body text-muted-foreground">지급 전</span>
              )}
            </span>
            <span role="cell" className="text-right text-body text-foreground">
              {m.pending_request_count}건
            </span>
            <span role="cell" className="text-right text-body text-foreground">
              {m.upcoming_session_count} · {m.completed_session_count}
            </span>
          </div>
        );
      })}
      {hasNextPage ? <LoadMore loading={loadingMore} label="수강생을 더 불러오는 중…" onVisible={onLoadMore} /> : null}
    </div>
  );
}

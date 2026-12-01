import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import {
  ChevronLeft,
  ChevronRight,
  Clock,
  Download,
  Ellipsis,
  FileStack,
  Receipt,
  RefreshCw,
  Wallet,
} from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { StatTile } from "@/components/stat-tile";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { monthTitle, won } from "@/features/mentor-settlements/labels";
import { ReservationPanel } from "@/features/admin-mentoring/components/reservations";
import { hasPermissionIn, staffAccessQuery, type StaffCohort } from "@/features/staff/api";
import { pickableCohorts, rememberedSettlementCohort } from "@/features/staff/current-cohort";
import { formatKst, formatMinutes } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { cohortSettlementsQuery, useAggregate, type AdminSettlement } from "../api";
import { addMonths, defaultMonth, SKIP_REASONS } from "../labels";
import { CsvDialog } from "./csv-dialog";
import { CloseDialog, ReopenDialog } from "./dialogs";
import { SettlementSheet } from "./settlement-sheet";

export interface SettlementsSearch {
  cohort?: string;
  /** YYYY-MM, 없으면 지난달(KST) */
  month?: string;
  /** 정산서 패널 (F105) */
  settlement?: string;
  /** 정산서 패널의 명세 항목에서 연 예약 패널 (F110). settlement와 함께 */
  request?: string;
}

const COLUMNS = "grid grid-cols-[40px_minmax(0,1.4fr)_88px_112px_140px_minmax(0,1fr)_48px] items-center gap-3";

/** 처음 기수: 이 화면에서 마지막으로 고른 기수 → 진행 중인 첫 기수 → 첫 기수 (F104) */
function initialCohort(cohorts: readonly StaffCohort[]): string | null {
  const list = pickableCohorts(cohorts);
  const remembered = rememberedSettlementCohort();
  if (remembered && list.some((c) => c.id === remembered)) return remembered;
  return (list.find((c) => c.status === "ONGOING") ?? list[0])?.id ?? null;
}

/**
 * 행정 업무 › 멘토링 정산 (F104·A120·A121): 상단 기수, ‹ 월 ›, 요약 3칸, 멘토별 정산서 표.
 * [집계하기]·체크 → [마감]·⋯ 다시 열기는 마감 권한
 */
export function SettlementsPage({ search }: { search: SettlementsSearch }) {
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  const cohorts = access.data?.cohorts ?? [];
  const cohort = cohorts.find((c) => c.id === search.cohort);
  const [fallbackMonth] = useState(() => defaultMonth(Date.now()));
  const month = search.month ?? fallbackMonth;
  const can = (code: string) => !!access.data && !!cohort && hasPermissionIn(access.data, code, cohort);
  const canClose = can("mentoring.settlement.close");
  const list = useQuery({ ...cohortSettlementsQuery(search.cohort ?? "", month), enabled: !!search.cohort });
  const aggregate = useAggregate(search.cohort ?? "");
  const [skipped, setSkipped] = useState<{ key: string; codes: Record<string, number> } | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [closing, setClosing] = useState<string[] | null>(null);
  const [reopening, setReopening] = useState<AdminSettlement | null>(null);
  const key = `${search.cohort ?? ""}:${month}`;
  const items = list.data ?? [];

  // 기수가 없으면 처음 기수로 (F104)
  useEffect(() => {
    if (search.cohort || !access.data) return;
    const first = initialCohort(access.data.cohorts);
    if (first)
      void navigate({ to: "/admin/administration/settlements", search: { ...search, cohort: first }, replace: true });
  }, [search, access.data, navigate]);

  // 기수·월이 바뀌면 고른 정산서를 비운다
  const [pickedKey, setPickedKey] = useState(key);
  if (pickedKey !== key) {
    setPickedKey(key);
    setPicked([]);
  }

  const goMonth = (next: string) =>
    void navigate({
      to: "/admin/administration/settlements",
      search: { ...search, month: next, settlement: undefined },
    });
  const openSettlement = (id: string | undefined) =>
    void navigate({
      to: "/admin/administration/settlements",
      search: { ...search, settlement: id, request: undefined },
      replace: !id,
    });
  const openRequest = (id: string | undefined) =>
    void navigate({ to: "/admin/administration/settlements", search: { ...search, request: id } });
  const [csv, setCsv] = useState(false);

  const runAggregate = async () => {
    try {
      const result = await aggregate.mutateAsync(month);
      const codes: Record<string, number> = {};
      for (const s of result.skipped) codes[s.code] = (codes[s.code] ?? 0) + 1;
      setSkipped(result.skipped.length ? { key, codes } : null);
      toast.success(
        result.settlements.length
          ? `${monthTitle(month)} 정산서 ${result.settlements.length}개를 집계했어요`
          : `${monthTitle(month)}에 새로 집계할 세션이 없어요`,
      );
    } catch {
      toast.error("집계하지 못했어요. 잠시 후 다시 시도해 주세요.");
    }
  };

  const total = items.reduce((n, s) => n + s.total_amount, 0);
  const closedCount = items.filter((s) => s.status === "CLOSED").length;
  const sessions = items.reduce((n, s) => n + s.session_count, 0);
  const minutes = items.reduce((n, s) => n + s.total_minutes, 0);
  const drafts = items.filter((s) => s.status === "DRAFT");
  const toggle = (id: string) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));

  return (
    <div className={cn("flex flex-col gap-6", picked.length > 0 && "pb-4")}>
      <PageHeader
        icon={Receipt}
        title="멘토링 정산"
        description="기수의 멘토별 정산서를 월마다 집계하고 마감해요. 세션은 시작한 달로 정산해요."
        actions={
          search.cohort ? (
            <>
              {items.length > 0 ? (
                <Button variant="outline" onClick={() => setCsv(true)}>
                  <Download aria-hidden />
                  CSV 내보내기
                </Button>
              ) : null}
              {canClose ? (
                <Button disabled={aggregate.isPending} onClick={() => void runAggregate()}>
                  <RefreshCw aria-hidden />
                  집계하기
                </Button>
              ) : null}
            </>
          ) : null
        }
      />
      <div className="flex items-center gap-2">
        <Button variant="outline" aria-label="이전 달" className="px-2.5" onClick={() => goMonth(addMonths(month, -1))}>
          <ChevronLeft />
        </Button>
        <h2 className="min-w-32 text-center text-h3 text-foreground" aria-live="polite">
          {monthTitle(month)}
        </h2>
        <Button variant="outline" aria-label="다음 달" className="px-2.5" onClick={() => goMonth(addMonths(month, 1))}>
          <ChevronRight />
        </Button>
      </div>

      {!search.cohort ? (
        access.isPending ? (
          <div className="flex justify-center py-10">
            <Spinner />
          </div>
        ) : (
          <EmptyState icon={Receipt} title="정산할 기수가 없어요" description="담당 기수가 생기면 여기서 정산해요." />
        )
      ) : list.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : list.isError ? (
        <ErrorState onRetry={() => void list.refetch()} />
      ) : (
        <>
          <div className="grid grid-cols-3 gap-4">
            <StatTile
              icon={Wallet}
              label="정산 합계"
              value={won(total)}
              hint={drafts.length ? "집계 중인 정산서 포함" : undefined}
            />
            <StatTile
              icon={FileStack}
              label="정산서"
              value={`${items.length}개`}
              hint={`마감 ${closedCount} · 집계 중 ${items.length - closedCount}`}
            />
            <StatTile icon={Clock} label="세션" value={`${sessions}회`} hint={`정산 시간 ${formatMinutes(minutes)}`} />
          </div>
          {skipped && skipped.key === key ? (
            <Alert
              variant="warning"
              title={`정산서에 넣지 못한 세션이 ${Object.values(skipped.codes).reduce((a, b) => a + b, 0)}건 있어요`}
              description={
                <ul className="list-disc pl-4">
                  {Object.entries(skipped.codes).map(([code, n]) => (
                    <li key={code}>
                      {SKIP_REASONS[code] ?? code} {n}건
                    </li>
                  ))}
                </ul>
              }
            />
          ) : null}
          {items.length === 0 ? (
            <EmptyState
              icon={Receipt}
              title={`${monthTitle(month)} 정산서가 없어요`}
              {...(canClose ? { description: "[집계하기]로 이 달에 시작해 기록된 세션을 멘토별로 모아요." } : {})}
            />
          ) : (
            <SettlementTable
              items={items}
              picked={picked}
              canClose={canClose}
              onToggle={toggle}
              onAll={(all) => setPicked(all ? drafts.map((s) => s.id) : [])}
              onReopen={setReopening}
              onOpen={openSettlement}
            />
          )}
        </>
      )}

      {picked.length > 0 ? (
        <div className="sticky bottom-4 z-10">
          <div className="flex items-center gap-3 rounded-2xl border border-primary/40 bg-card/95 px-5 py-3 shadow-lg backdrop-blur">
            <span aria-hidden className="size-2 rounded-full bg-primary" />
            <span className="flex-1 text-body text-foreground">정산서 {picked.length}개 선택</span>
            <Button variant="ghost" onClick={() => setPicked([])}>
              선택 해제
            </Button>
            <Button onClick={() => setClosing(picked)}>마감</Button>
          </div>
        </div>
      ) : null}

      {closing && search.cohort ? (
        <CloseDialog
          cohortId={search.cohort}
          ids={closing}
          names={Object.fromEntries(items.map((s) => [s.mentor_id, s.mentor_name]))}
          onClose={(done) => {
            setClosing(null);
            if (done) setPicked([]);
          }}
        />
      ) : null}
      {csv && search.cohort ? (
        <CsvDialog
          cohortId={search.cohort}
          target={{ kind: "month", month }}
          title={`${monthTitle(month)} 전체`}
          filename={`멘토링정산_${month}.csv`}
          onClose={() => setCsv(false)}
        />
      ) : null}
      {search.settlement && search.cohort && search.request ? (
        <ReservationPanel
          cohortId={search.cohort}
          requestId={search.request}
          back={{ label: "정산서", onClick: () => openRequest(undefined) }}
          onClose={() => openSettlement(undefined)}
        />
      ) : search.settlement && search.cohort ? (
        <SettlementSheet
          cohortId={search.cohort}
          settlementId={search.settlement}
          canClose={canClose}
          onOpenRequest={can("mentoring.request.read") ? openRequest : undefined}
          onClose={() => openSettlement(undefined)}
        />
      ) : null}
      {reopening && search.cohort ? (
        <ReopenDialog cohortId={search.cohort} settlement={reopening} onClose={() => setReopening(null)} />
      ) : null}
    </div>
  );
}

function SettlementTable({
  items,
  picked,
  canClose,
  onToggle,
  onAll,
  onReopen,
  onOpen,
}: {
  items: AdminSettlement[];
  picked: string[];
  canClose: boolean;
  onToggle: (id: string) => void;
  onAll: (all: boolean) => void;
  onReopen: (s: AdminSettlement) => void;
  onOpen: (id: string) => void;
}) {
  const drafts = items.filter((s) => s.status === "DRAFT");
  const all = drafts.length > 0 && drafts.every((s) => picked.includes(s.id));
  return (
    <div
      role="table"
      aria-label="정산서"
      className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
    >
      <div
        role="row"
        className={cn(COLUMNS, "border-b border-border bg-muted px-4 py-2.5 text-caption text-muted-foreground")}
      >
        <span role="columnheader">
          {canClose && drafts.length > 0 ? (
            <Checkbox
              aria-label="집계 중인 정산서 모두 고르기"
              checked={all ? true : picked.length > 0 ? "indeterminate" : false}
              onCheckedChange={() => onAll(!all)}
            />
          ) : null}
        </span>
        <span role="columnheader">멘토</span>
        <span role="columnheader" className="text-right">
          세션
        </span>
        <span role="columnheader" className="text-right">
          정산 시간
        </span>
        <span role="columnheader" className="text-right">
          금액
        </span>
        <span role="columnheader" className="pl-6">
          상태
        </span>
        <span role="columnheader" />
      </div>
      {items.map((s) => {
        const on = picked.includes(s.id);
        const closed = s.status === "CLOSED";
        return (
          <div
            key={s.id}
            role="row"
            aria-label={s.mentor_name}
            className={cn(
              COLUMNS,
              "relative border-b border-border px-4 py-3 last:border-b-0 hover:bg-muted/50",
              on && "bg-sidebar-accent/40",
            )}
          >
            <span role="cell" className="relative z-10">
              {canClose && !closed ? (
                <Checkbox aria-label={`${s.mentor_name} 고르기`} checked={on} onCheckedChange={() => onToggle(s.id)} />
              ) : null}
            </span>
            <span role="cell" className="min-w-0">
              {/* 행 전체를 누르면 정산서 패널 (F105): 버튼을 행 크기로 늘린다 */}
              <button
                type="button"
                onClick={() => onOpen(s.id)}
                className="block max-w-full truncate text-left text-body-strong text-foreground outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset"
              >
                {s.mentor_name}
              </button>
            </span>
            <span role="cell" className="text-right text-body text-foreground">
              {s.session_count}회
            </span>
            <span role="cell" className="text-right text-body text-foreground">
              {formatMinutes(s.total_minutes)}
            </span>
            <span role="cell" className="text-right text-body-strong text-foreground">
              {won(s.total_amount)}
            </span>
            <span role="cell" className="flex items-center gap-2 pl-6">
              <Badge variant={closed ? "success" : "secondary"}>{closed ? "마감" : "집계 중"}</Badge>
              {closed && s.closed_at ? (
                <span className="text-caption text-muted-foreground">{formatKst(s.closed_at, "MM/dd")}</span>
              ) : null}
            </span>
            <span role="cell" className="relative z-10 flex justify-end">
              {canClose && closed ? (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button variant="ghost" aria-label={`${s.mentor_name} 더보기`} className="px-2">
                      <Ellipsis />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="min-w-36">
                    <DropdownMenuItem onSelect={() => onReopen(s)}>다시 열기</DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              ) : null}
            </span>
          </div>
        );
      })}
    </div>
  );
}

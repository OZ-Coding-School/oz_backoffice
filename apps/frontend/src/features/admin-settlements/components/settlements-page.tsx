import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { ChevronLeft, ChevronRight, Clock, Ellipsis, FileStack, Receipt, RefreshCw, Wallet } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { StatTile } from "@/components/stat-tile";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { monthTitle, won } from "@/features/mentor-settlements/labels";
import { hasPermissionIn, staffAccessQuery, type StaffCohort } from "@/features/staff/api";
import { pickableCohorts, rememberedSettlementCohort } from "@/features/staff/current-cohort";
import { formatKst, formatKstDayTime, formatMinutes } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import {
  cohortSettlementsQuery,
  useAggregate,
  useCloseMany,
  useReopen,
  type AdminSettlement,
  type UnrecordedSession,
} from "../api";
import { addMonths, defaultMonth, SKIP_REASONS } from "../labels";

export interface SettlementsSearch {
  cohort?: string;
  /** YYYY-MM, 없으면 지난달(KST) */
  month?: string;
}

const REOPEN_REASON_MAX = 300;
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
    void navigate({ to: "/admin/administration/settlements", search: { ...search, month: next } });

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
          canClose && search.cohort ? (
            <Button disabled={aggregate.isPending} onClick={() => void runAggregate()}>
              <RefreshCw aria-hidden />
              집계하기
            </Button>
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
}: {
  items: AdminSettlement[];
  picked: string[];
  canClose: boolean;
  onToggle: (id: string) => void;
  onAll: (all: boolean) => void;
  onReopen: (s: AdminSettlement) => void;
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
              "border-b border-border px-4 py-3 last:border-b-0 hover:bg-muted/50",
              on && "bg-sidebar-accent/40",
            )}
          >
            <span role="cell">
              {canClose && !closed ? (
                <Checkbox aria-label={`${s.mentor_name} 고르기`} checked={on} onCheckedChange={() => onToggle(s.id)} />
              ) : null}
            </span>
            <span role="cell" className="truncate text-body-strong text-foreground">
              {s.mentor_name}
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
            <span role="cell" className="flex justify-end">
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

/** 일괄 마감 (A121): 먼저 확인 → 미제출이 있으면 같은 창에 목록 → [그래도 마감] */
function CloseDialog({
  cohortId,
  ids,
  names,
  onClose,
}: {
  cohortId: string;
  ids: string[];
  names: Record<string, string>;
  onClose: (done: boolean) => void;
}) {
  const close = useCloseMany(cohortId);
  const [unrecorded, setUnrecorded] = useState<UnrecordedSession[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (confirm: boolean) => {
    setError(null);
    try {
      const result = await close.mutateAsync({ ids, confirm });
      if (!result.applied) {
        setUnrecorded(result.unrecorded);
        return;
      }
      const count = ids.length - result.already_closed.length;
      toast.success(count > 0 ? `정산서 ${count}개를 마감했어요` : "이미 모두 마감된 정산서예요");
      onClose(true);
    } catch (e) {
      const code = e instanceof ApiError ? e.code : undefined;
      setError(code === "settlement_not_found" ? "정산서를 찾을 수 없어요. 새로고침해 주세요." : "마감하지 못했어요.");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose(false))}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">
          {unrecorded ? "기록 미제출 세션이 있어요" : `정산서 ${ids.length}개를 마감할까요?`}
        </DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {unrecorded
            ? "아직 기록을 내지 않은 세션은 이 정산에 들어가지 않아요. 나중에 기록되면 정산서를 다시 열어 넣을 수 있어요."
            : "마감하면 멘토가 정산서를 볼 수 있어요. 마감한 뒤에도 다시 열 수 있어요."}
        </DialogDescription>
        {unrecorded ? (
          <ul aria-label="기록 미제출 세션" className="flex max-h-60 flex-col gap-1 overflow-y-auto">
            {unrecorded.map((u) => (
              <li key={u.session_id} className="flex gap-2 rounded-lg bg-muted px-3 py-2 text-body">
                <span className="shrink-0 text-body-strong text-foreground">{names[u.mentor_id] ?? "멘토"}</span>
                <span className="min-w-0 flex-1 truncate text-foreground">{u.title}</span>
                <span className="shrink-0 text-muted-foreground">{formatKstDayTime(u.starts_at)}</span>
              </li>
            ))}
          </ul>
        ) : null}
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onClose(false)}>
            돌아가기
          </Button>
          <Button disabled={close.isPending} onClick={() => void run(!!unrecorded)}>
            {unrecorded ? "그래도 마감" : "마감"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** 다시 열기 (A121): 사유 필수(300자), 감사 로그에 남는다 */
function ReopenDialog({
  cohortId,
  settlement: s,
  onClose,
}: {
  cohortId: string;
  settlement: AdminSettlement;
  onClose: () => void;
}) {
  const id = useId();
  const reopen = useReopen(cohortId);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const run = async () => {
    setError(null);
    if (!reason.trim()) {
      setError("다시 여는 사유를 적어 주세요.");
      return;
    }
    try {
      await reopen.mutateAsync({ id: s.id, reason: reason.trim() });
      toast.success(`${s.mentor_name} 정산서를 다시 열었어요`);
      onClose();
    } catch {
      setError("다시 열지 못했어요. 잠시 후 다시 시도해 주세요.");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">정산서를 다시 열까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {s.mentor_name} · {monthTitle(s.month)} 정산서가 집계 중으로 돌아가요. 다시 마감할 때까지 멘토에게 보이지
          않아요.
        </DialogDescription>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-reason`} className="text-label text-foreground">
            다시 여는 사유
          </label>
          <Textarea
            id={`${id}-reason`}
            maxLength={REOPEN_REASON_MAX}
            rows={3}
            placeholder="예: 마감 뒤 늦게 기록된 세션 반영"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <span className="self-end text-caption text-muted-foreground">
            {reason.length}/{REOPEN_REASON_MAX}
          </span>
        </div>
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            돌아가기
          </Button>
          <Button disabled={reopen.isPending} onClick={() => void run()}>
            다시 열기
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

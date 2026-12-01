import { useQuery } from "@tanstack/react-query";
import { ChevronRight, Download, ListChecks, Wallet } from "lucide-react";
import { useState } from "react";

import { ErrorState } from "@/components/error-state";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import {
  cohortLabel,
  counterpartLabel,
  itemTypeLabel,
  monthTitle,
  unitPrice,
  won,
} from "@/features/mentor-settlements/labels";
import { formatKst, formatKstDayTime, formatMinutes } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { settlementDetailQuery, type AdminSettlementDetail, type AdminSettlementItem } from "../api";
import { CsvDialog } from "./csv-dialog";
import { CloseDialog, ReopenDialog } from "./dialogs";

const POLICY: Record<AdminSettlementItem["settlement_policy"], string> = {
  ACTUAL_DURATION: "실제 진행 시간",
  STUDENT_REQUEST: "신청 시간",
};

/** 정산서 패널 (F105): 머리 [CSV]·[마감]/[다시 열기], 정산 요약, 세션별 명세 */
export function SettlementSheet({
  cohortId,
  settlementId,
  canClose,
  onOpenRequest,
  onClose,
}: {
  cohortId: string;
  settlementId: string;
  canClose: boolean;
  /** 명세 항목 → 같은 자리의 예약 패널 (F110). 예약 조회 권한이 없으면 없음 */
  onOpenRequest?: (requestId: string) => void;
  onClose: () => void;
}) {
  const detail = useQuery(settlementDetailQuery(cohortId, settlementId));
  const [dialog, setDialog] = useState<"csv" | "close" | "reopen" | null>(null);
  const s = detail.data;
  const closed = s?.status === "CLOSED";
  return (
    <Sheet open onOpenChange={(o) => (o ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-150">
        {detail.isPending ? (
          <div className="flex flex-1 items-center justify-center">
            <Spinner />
          </div>
        ) : detail.isError || !s ? (
          <div className="flex flex-1 items-center justify-center p-6">
            <ErrorState onRetry={() => void detail.refetch()} />
          </div>
        ) : (
          <>
            <PanelHead
              title={`${s.mentor_name} 정산서`}
              description={[cohortLabel(s), monthTitle(s.month)].filter(Boolean).join(" · ")}
              badges={<Badge variant={closed ? "success" : "secondary"}>{closed ? "마감" : "집계 중"}</Badge>}
              actions={
                <div className="flex gap-2">
                  <Button variant="outline" size="sm" onClick={() => setDialog("csv")}>
                    <Download aria-hidden />
                    CSV
                  </Button>
                  {canClose ? (
                    <Button
                      variant={closed ? "outline" : "primary"}
                      size="sm"
                      onClick={() => setDialog(closed ? "reopen" : "close")}
                    >
                      {closed ? "다시 열기" : "마감"}
                    </Button>
                  ) : null}
                </div>
              }
              onClose={onClose}
            />
            <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
              <Summary settlement={s} />
              <PanelSection title="명세" icon={ListChecks}>
                {s.items.length === 0 ? (
                  <p className="text-body text-muted-foreground">정산서에 들어간 세션이 없어요.</p>
                ) : (
                  <ul aria-label="명세" className="flex flex-col gap-2">
                    {s.items.map((item) => {
                      const requestId = item.request_id;
                      return (
                        <ItemRow
                          key={item.session_id}
                          item={item}
                          onOpen={onOpenRequest && requestId ? () => onOpenRequest(requestId) : undefined}
                        />
                      );
                    })}
                  </ul>
                )}
              </PanelSection>
            </div>
          </>
        )}
      </SheetContent>
      {s && dialog === "csv" ? (
        <CsvDialog
          cohortId={cohortId}
          target={{ kind: "one", settlementId: s.id }}
          title={`${s.mentor_name} 정산서`}
          filename={`멘토링정산_${s.month}_${s.mentor_name}.csv`}
          onClose={() => setDialog(null)}
        />
      ) : null}
      {s && dialog === "close" ? (
        <CloseDialog
          cohortId={cohortId}
          ids={[s.id]}
          names={{ [s.mentor_id]: s.mentor_name }}
          onClose={() => setDialog(null)}
        />
      ) : null}
      {s && dialog === "reopen" ? (
        <ReopenDialog cohortId={cohortId} settlement={s} onClose={() => setDialog(null)} />
      ) : null}
    </Sheet>
  );
}

function Summary({ settlement: s }: { settlement: AdminSettlementDetail }) {
  const noShows = s.items.filter((i) => i.item_type === "NO_SHOW").length;
  const uncharged = s.items.reduce((n, i) => n + (i.uncharged_overtime_minutes ?? 0), 0);
  return (
    <PanelSection title="정산 요약" icon={Wallet}>
      <PanelRow label="금액">
        <span className="text-body-strong text-foreground">{won(s.total_amount)}</span>
      </PanelRow>
      <PanelRow label="세션">
        {s.session_count - noShows}회{noShows ? ` · 노쇼 ${noShows}회` : ""}
      </PanelRow>
      <PanelRow label="정산 시간">{formatMinutes(s.total_minutes)}</PanelRow>
      {uncharged ? (
        <PanelRow
          label="미차감 초과"
          help="신청자 잔여가 모자라 차감하지 못한 초과 진행 시간이에요. 금액은 실제 진행 시간대로 정산해요."
        >
          {formatMinutes(uncharged)}
        </PanelRow>
      ) : null}
      <PanelRow label="상태">{s.closed_at ? `${formatKst(s.closed_at, "yyyy.MM.dd HH:mm")} 마감` : "집계 중"}</PanelRow>
    </PanelSection>
  );
}

function ItemRow({ item, onOpen }: { item: AdminSettlementItem; onOpen?: () => void }) {
  const type = itemTypeLabel(item);
  const noShow = item.item_type === "NO_SHOW";
  const body = (
    <>
      <div className="flex items-center gap-2">
        <span className="text-body-strong text-foreground">
          {item.session_starts_at ? formatKstDayTime(item.session_starts_at) : "—"}
        </span>
        <Badge variant={type.badge}>{type.label}</Badge>
        <span className="flex-1" />
        <span className="text-body-strong text-foreground">{won(item.amount)}</span>
      </div>
      <span className="truncate text-body text-foreground">
        {counterpartLabel(item)}
        {item.session_topic ? ` · ${item.session_topic}` : ""}
      </span>
      <span className="text-caption text-muted-foreground">
        {noShow
          ? `노쇼 1건 ${won(item.amount)}`
          : `${POLICY[item.settlement_policy]} ${formatMinutes(item.billable_minutes)} · ${unitPrice(item)}`}
      </span>
      {item.uncharged_overtime_minutes ? (
        <Badge variant="warning" className="self-start">
          미차감 초과 {formatMinutes(item.uncharged_overtime_minutes)}
        </Badge>
      ) : null}
    </>
  );
  const box = "flex flex-col gap-1 rounded-lg border border-border px-3.5 py-2.5";
  return (
    <li>
      {onOpen ? (
        <button
          type="button"
          onClick={onOpen}
          aria-label={`${item.session_starts_at ? formatKstDayTime(item.session_starts_at) : ""} ${counterpartLabel(item)} 예약 보기`}
          className={cn(
            box,
            "group relative w-full cursor-pointer pr-9 text-left outline-none transition-colors hover:border-primary/50 hover:bg-accent hover:shadow-sm focus-visible:ring-2 focus-visible:ring-ring",
          )}
        >
          {body}
          <ChevronRight
            aria-hidden
            className="absolute top-1/2 right-3 size-4 -translate-y-1/2 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:text-primary-text"
          />
        </button>
      ) : (
        <div className={box}>{body}</div>
      )}
    </li>
  );
}

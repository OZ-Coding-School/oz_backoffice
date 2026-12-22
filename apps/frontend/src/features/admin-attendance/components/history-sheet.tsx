import { useQuery } from "@tanstack/react-query";

import { ErrorState } from "@/components/error-state";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";

import { hhmm } from "../live";
import { BREAK_END_REASON, HISTORY_TYPE, WARNING_DECISION, historyBadge } from "../student";
import { historyQuery, type History, type StudentDay } from "../student-api";

/** 히스토리 보기 패널. 확인 처리는 없앴다 (T82, 1회 초과 처리는 R-3에서 Slack 버튼으로) */
export function HistorySheet({
  cohortId,
  studentName,
  historyId,
  day,
  onClose,
}: {
  cohortId: string;
  studentName: string;
  historyId: string | undefined;
  day: StudentDay | undefined;
  onClose: () => void;
}) {
  return (
    <Sheet open={!!historyId} onOpenChange={(next) => !next && onClose()}>
      <SheetContent aria-describedby={undefined} className="w-130">
        {historyId ? (
          <HistoryBody
            key={historyId}
            cohortId={cohortId}
            studentName={studentName}
            historyId={historyId}
            day={day}
            onClose={onClose}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  );
}

function HistoryBody({
  cohortId,
  studentName,
  historyId,
  day,
  onClose,
}: {
  cohortId: string;
  studentName: string;
  historyId: string;
  day: StudentDay | undefined;
  onClose: () => void;
}) {
  const query = useQuery(historyQuery(cohortId, historyId));
  if (query.isPending)
    return (
      <>
        <PanelHead title="히스토리" description={studentName} onClose={onClose} />
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      </>
    );
  if (query.isError)
    return (
      <>
        <PanelHead title="히스토리" description={studentName} onClose={onClose} />
        <ErrorState onRetry={() => void query.refetch()} />
      </>
    );
  const h = query.data;
  const badge = historyBadge(h);
  return (
    <>
      <PanelHead
        title={HISTORY_TYPE[h.type]}
        badges={<Badge variant={badge.variant}>{badge.label}</Badge>}
        description={`${formatKst(h.occurred_at, "M월 d일 · HH:mm")} · ${h.student_name}`}
        onClose={onClose}
      />
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto bg-muted/40 p-5">
        <PanelSection title="히스토리">
          <HistoryRows h={h} day={day} />
        </PanelSection>
      </div>
    </>
  );
}

function intervalLabel(h: History): string | null {
  const i = h.interval;
  if (!i) return null;
  return i.kind === "ZEP_EXIT" ? "휴식 (ZEP 퇴장)" : "휴식 (카메라 OFF)";
}

function HistoryRows({ h, day }: { h: History; day: StudentDay | undefined }) {
  const i = h.interval;
  const label = intervalLabel(h);
  return (
    <>
      <PanelRow label="유형">{HISTORY_TYPE[h.type]}</PanelRow>
      <PanelRow label="시각">{formatKst(h.occurred_at, "yyyy.M.d HH:mm")}</PanelRow>
      {i && label ? (
        <PanelRow label={label}>
          <span className="tabular-nums">
            {hhmm(i.started_at)}~{i.ended_at ? hhmm(i.ended_at) : "진행 중"} · {i.minutes}분
          </span>
          {i.warning_decision ? (
            <Badge variant={i.warning_decision === "WARNED" ? "warning" : "secondary"} className="ml-2">
              {WARNING_DECISION[i.warning_decision]}
            </Badge>
          ) : null}
        </PanelRow>
      ) : null}
      {i?.end_reason ? <PanelRow label="끝난 이유">{BREAK_END_REASON[i.end_reason]}</PanelRow> : null}
      {i && i.overflow_minutes > 0 ? (
        <PanelRow label="훈련 불참" help="1일 휴식 제한을 넘은 휴식은 훈련 불참 시간으로 봐요.">
          <span className="tabular-nums">{i.overflow_minutes}분</span>
        </PanelRow>
      ) : null}
      {day ? (
        <PanelRow label="오늘 휴식" help="그날 수업 시간 안 휴식 합계예요.">
          <span className="tabular-nums">
            {day.break_minutes}분 / {day.break_limit_minutes}분 · {day.break_count}회
          </span>
        </PanelRow>
      ) : null}
      {h.message_text ? (
        <PanelRow label="내용" top="text">
          <span className="text-body-sm font-normal whitespace-pre-line">{h.message_text}</span>
        </PanelRow>
      ) : null}
    </>
  );
}

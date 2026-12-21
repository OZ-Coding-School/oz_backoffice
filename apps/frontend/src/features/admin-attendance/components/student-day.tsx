import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ChevronLeft, ChevronRight, Inbox } from "lucide-react";
import { useState, type ReactNode } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { HelpTip } from "@/components/ui/help-tip";
import { Segmented } from "@/components/ui/segmented";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { NO_CLASS_REASON, hhmm, minuteLabel } from "../live";
import {
  CORRECTION_STATUS,
  HISTORY_TYPE,
  barStyle,
  checkBadge,
  codeLabel,
  historyLines,
  hrdVariant,
  markStyle,
  scheduleBars,
  segmentBars,
  shiftDay,
  timelineRange,
  toMinuteOrNull,
} from "../student";
import {
  dayCorrectionsQuery,
  dayHistoriesQuery,
  studentDayQuery,
  type Correction,
  type DayBreak,
  type History,
  type StudentDay,
  type StudentMonth,
} from "../student-api";
import { CorrectionSheet } from "./correction-sheet";
import { HistorySheet } from "./history-sheet";
import type { DayTab, StudentSearch } from "./student-page";

const PATH = "/admin/attendance/students/$studentId";
const WEEKDAY = ["일", "월", "화", "수", "목", "금", "토"];

/** 고른 날 카드: 기준 시각 · HRD/ZEP/휴식 · 하루 흐름 · 히스토리/휴식 기록/출결 정정 탭 */
export function StudentDayCard({
  cohortId,
  studentId,
  studentName,
  day,
  search,
  viewer,
}: {
  cohortId: string;
  studentId: string;
  studentName: string;
  day: string;
  search: StudentSearch;
  viewer: StudentMonth["viewer"];
}) {
  const navigate = useNavigate();
  const detail = useQuery(studentDayQuery(cohortId, studentId, day));
  const histories = useQuery(dayHistoriesQuery(cohortId, studentId, day));
  const corrections = useQuery(dayCorrectionsQuery(cohortId, studentId, day));
  const go = (next: Partial<StudentSearch>) =>
    void navigate({ to: PATH, params: { studentId }, search: { ...search, ...next }, replace: true });
  const tab: DayTab = search.tab ?? "histories";
  const move = (n: number) => {
    const next = shiftDay(day, n);
    return { ...search, date: next, month: next.slice(0, 7), history: undefined, correction: undefined };
  };
  const wd = WEEKDAY[new Date(`${day}T00:00:00Z`).getUTCDay()];

  return (
    <section
      aria-label="고른 날"
      className="flex flex-col gap-5 rounded-2xl border border-border bg-card p-6 shadow-sm"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="outline" size="sm" className="px-2" aria-label="전날" asChild>
          <Link to={PATH} params={{ studentId }} search={move(-1)}>
            <ChevronLeft />
          </Link>
        </Button>
        <h2 className="text-h3 text-foreground">
          {Number(day.slice(5, 7))}월 {Number(day.slice(8))}일 ({wd})
        </h2>
        <Button variant="outline" size="sm" className="px-2" aria-label="다음 날" asChild>
          <Link to={PATH} params={{ studentId }} search={move(1)}>
            <ChevronRight />
          </Link>
        </Button>
        {detail.data ? <ScheduleLine day={detail.data} /> : null}
      </div>
      {detail.isPending ? (
        <div className="flex justify-center py-8">
          <Spinner />
        </div>
      ) : detail.isError ? (
        <ErrorState onRetry={() => void detail.refetch()} />
      ) : (
        <>
          <DayStats day={detail.data} />
          <DayTimeline day={detail.data} />
        </>
      )}
      <div className="flex flex-col gap-3">
        <div className="flex items-center gap-3">
          <div role="tablist" aria-label="그날 기록" className="flex gap-1 border-b border-border">
            <TabButton active={tab === "histories"} onClick={() => go({ tab: undefined })}>
              히스토리 {histories.data?.length ?? ""}
            </TabButton>
            <TabButton active={tab === "breaks"} onClick={() => go({ tab: "breaks", check: undefined })}>
              휴식 기록 {detail.data?.breaks.length ?? ""}
            </TabButton>
            <TabButton active={tab === "corrections"} onClick={() => go({ tab: "corrections", check: undefined })}>
              출결 정정 {corrections.data?.length ?? ""}
            </TabButton>
          </div>
          <span className="flex-1" />
          {tab === "histories" ? (
            <Segmented
              label="확인 상태"
              className="w-56"
              value={search.check ?? "all"}
              onChange={(v) => go({ check: v === "pending" ? "pending" : undefined })}
              options={[
                { value: "all", label: "전체" },
                { value: "pending", label: "확인 필요" },
              ]}
            />
          ) : null}
        </div>
        {tab === "histories" ? (
          <Loaded query={histories}>
            {(items) => (
              <HistoryTable
                items={search.check === "pending" ? items.filter((h) => h.check_status === "PENDING") : items}
                onOpen={(id) => go({ history: id, correction: undefined })}
              />
            )}
          </Loaded>
        ) : tab === "breaks" ? (
          <Loaded query={detail}>
            {(d) => <BreakTable breaks={d.breaks} onOpen={(id) => go({ history: id, correction: undefined })} />}
          </Loaded>
        ) : (
          <Loaded query={corrections}>
            {(items) => <CorrectionTable items={items} onOpen={(id) => go({ correction: id, history: undefined })} />}
          </Loaded>
        )}
      </div>
      <HistorySheet
        cohortId={cohortId}
        studentId={studentId}
        studentName={studentName}
        historyId={search.history}
        day={detail.data}
        viewer={viewer}
        onClose={() => go({ history: undefined })}
      />
      <CorrectionSheet
        cohortId={cohortId}
        studentId={studentId}
        studentName={studentName}
        correctionId={search.correction}
        canEdit={viewer.can_correct}
        onClose={() => go({ correction: undefined })}
      />
    </section>
  );
}

function Loaded<T>({
  query,
  children,
}: {
  query: { isPending: boolean; isError: boolean; data: T | undefined; refetch: () => unknown };
  children: (data: T) => ReactNode;
}) {
  if (query.isPending)
    return (
      <div className="flex justify-center py-8">
        <Spinner />
      </div>
    );
  if (query.isError || query.data === undefined) return <ErrorState onRetry={() => void query.refetch()} />;
  return <>{children(query.data)}</>;
}

function TabButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cn(
        "-mb-px border-b-2 px-3 pb-2 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
        active ? "border-primary text-body-strong text-foreground" : "border-transparent text-muted-foreground",
      )}
    >
      {children}
    </button>
  );
}

function ScheduleLine({ day }: { day: StudentDay }) {
  const s = day.schedule;
  return (
    <span className="ml-2 text-body-sm text-muted-foreground">
      {day.class_day
        ? `수업 ${s.start}~${s.end} · 점심 ${s.lunch_start}~${s.lunch_end} · 감시 ${s.watch_start}~${s.checkout_deadline}`
        : [NO_CLASS_REASON[day.no_class_reason ?? ""] ?? "수업이 없는 날", day.holiday_name]
            .filter(Boolean)
            .join(" · ")}
    </span>
  );
}

function Stat({ label, help, children }: { label: string; help: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-border p-4">
      <span className="flex items-center gap-1 text-caption-strong text-muted-foreground">
        {label}
        <HelpTip label={label}>{help}</HelpTip>
      </span>
      {children}
    </div>
  );
}

function DayStats({ day }: { day: StudentDay }) {
  const ratio = day.break_limit_minutes ? Math.min(1, day.break_minutes / day.break_limit_minutes) : 0;
  const over = day.break_minutes > day.break_limit_minutes;
  return (
    <div className="grid grid-cols-3 gap-4">
      <Stat label="HRD-Net" help="HRD-Net에 기록된 출결이에요. 당일 값은 퇴실 전까지 바뀔 수 있어요.">
        <div className="flex items-center gap-2">
          {day.hrd?.status_name ? (
            <Badge variant={hrdVariant(day.hrd.status_name)}>{day.hrd.status_name}</Badge>
          ) : (
            <Badge variant="secondary">기록 없음</Badge>
          )}
          <span className="text-body-sm text-foreground tabular-nums">
            입실 {day.hrd?.entry_time ?? "—"} · 퇴실 {day.hrd?.exit_time ?? "—"}
          </span>
        </div>
        <span className="text-caption text-muted-foreground">
          {day.hrd_fetched_at ? `${formatKst(day.hrd_fetched_at, "M/d HH:mm")} 조회` : "아직 조회하지 않았어요"}
        </span>
      </Stat>
      <Stat label="ZEP" help="ZEP 입실 + 카메라 ON을 처음 한 시각이 수강 준비 완료예요.">
        <span className="text-body-sm text-foreground tabular-nums">
          입실 {day.zep_entered_at ? hhmm(day.zep_entered_at) : "—"}
        </span>
        <span className="text-body-sm text-foreground tabular-nums">
          수강 준비 완료 {day.ready_at ? hhmm(day.ready_at) : "—"}
        </span>
      </Stat>
      <Stat label="휴식" help="수업 시간 안 카메라 OFF와 휴식으로 처리한 ZEP 퇴실이에요. 점심은 빼요.">
        <span className="text-body-strong text-foreground">
          {day.break_minutes}
          <span className="font-normal text-muted-foreground">
            {" "}
            / {day.break_limit_minutes}분 · {day.break_count}회
          </span>
        </span>
        <span className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
          <span
            className={cn("block h-full rounded-full", over ? "bg-destructive-text" : "bg-primary")}
            style={{ width: `${ratio * 100}%` }}
          />
        </span>
      </Stat>
    </div>
  );
}

function DayTimeline({ day }: { day: StudentDay }) {
  const range = timelineRange(day);
  // 끝나지 않은 구간은 지금까지 그린다 (화면을 연 시각 기준)
  const [now] = useState(() => new Date().toISOString());
  const zep = segmentBars(day.segments, ["ZEP_ONLINE", "ZEP_EXIT"], day, now);
  // ZEP 퇴실 중에는 카메라도 꺼진 것이라 카메라 줄에는 OFF로 함께 그린다
  const camera = segmentBars(day.segments, ["CAMERA_ON", "CAMERA_OFF", "ZEP_EXIT"], day, now);
  const entry = toMinuteOrNull(day.hrd?.entry_time);
  const exit = toMinuteOrNull(day.hrd?.exit_time);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-1">
        <h3 className="text-body-strong text-foreground">하루 흐름</h3>
        <HelpTip label="하루 흐름">ZEP 접속·카메라는 받은 로그로 그려요. HRD-Net은 입실·퇴실 시각이에요.</HelpTip>
        <span className="flex-1" />
        <Legend />
      </div>
      <div className="grid grid-cols-[88px_minmax(0,1fr)] items-center gap-x-3 gap-y-1.5">
        <TrackLabel>일정</TrackLabel>
        <Track>
          {scheduleBars(day).map((b, i) => (
            <span
              key={i}
              className={cn(
                "absolute inset-y-0 flex items-center truncate border-r border-card px-1 text-caption",
                b.kind === "class" && "bg-primary/15 text-primary-text",
                (b.kind === "before" || b.kind === "lunch") && "bg-muted text-muted-foreground",
                b.kind === "checkout" && "bg-warning/15 text-warning-text",
              )}
              style={barStyle(b, range)}
            >
              {b.label}
            </span>
          ))}
        </Track>
        <TrackLabel>ZEP</TrackLabel>
        <Track
          label={`ZEP 접속 ${zep.filter((b) => b.kind === "ZEP_ONLINE").length}구간 · ZEP 퇴실 ${zep.filter((b) => b.kind === "ZEP_EXIT").length}구간`}
        >
          {zep.map((b, i) => (
            <span
              key={i}
              className={cn("absolute inset-y-1 rounded-sm", b.kind === "ZEP_EXIT" ? "bg-destructive" : "bg-success")}
              style={barStyle(b, range)}
            />
          ))}
        </Track>
        <TrackLabel>카메라</TrackLabel>
        <Track label={`카메라 ${camera.length}구간`}>
          {camera.map((b, i) => (
            <span
              key={i}
              className={cn(
                "absolute inset-y-1 rounded-sm",
                b.kind === "CAMERA_ON" && "bg-primary",
                (b.kind === "CAMERA_OFF" || b.kind === "ZEP_EXIT") && "bg-warning",
              )}
              style={barStyle(b, range)}
            />
          ))}
        </Track>
        <TrackLabel>HRD-Net</TrackLabel>
        <Track label={`HRD-Net 입실 ${day.hrd?.entry_time ?? "없음"} 퇴실 ${day.hrd?.exit_time ?? "없음"}`}>
          {entry !== null ? (
            <span
              className="absolute inset-y-1 rounded-sm bg-info/40"
              style={barStyle({ from: entry, to: exit ?? entry + 1 }, range)}
            />
          ) : null}
          {[entry, exit].map((m, i) =>
            m === null ? null : (
              <span
                key={i}
                className="absolute inset-y-0 w-0.5 -translate-x-1/2 bg-info-text"
                style={markStyle(m, range)}
              />
            ),
          )}
        </Track>
        <span />
        <div aria-hidden className="relative h-5">
          {range.hours.map((m) => (
            <span
              key={m}
              className="absolute top-0 -translate-x-1/2 text-caption text-muted-foreground tabular-nums"
              style={markStyle(m, range)}
            >
              {minuteLabel(m).slice(0, 2)}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

function Legend() {
  const items = [
    { label: "접속", className: "bg-success" },
    { label: "ZEP 퇴실", className: "bg-destructive" },
    { label: "카메라 ON", className: "bg-primary" },
    { label: "카메라 OFF", className: "bg-warning" },
    { label: "HRD 입실~퇴실", className: "bg-info/40" },
  ];
  return (
    <ul aria-label="범례" className="flex flex-wrap gap-3">
      {items.map((i) => (
        <li key={i.label} className="flex items-center gap-1 text-caption text-muted-foreground">
          <span aria-hidden className={cn("size-2.5 rounded-sm", i.className)} />
          {i.label}
        </li>
      ))}
    </ul>
  );
}

function TrackLabel({ children }: { children: ReactNode }) {
  return <span className="text-caption text-muted-foreground">{children}</span>;
}

function Track({ children, label }: { children: ReactNode; label?: string }) {
  return (
    <div
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className="relative h-6 overflow-hidden rounded-md border border-border bg-muted/30"
    >
      {children}
    </div>
  );
}

const TH = "px-3 py-2 text-left text-caption-strong text-muted-foreground";
const TD = "px-3 py-2.5 align-middle";

function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="overflow-hidden rounded-xl border border-border">
      <table className="w-full table-fixed border-collapse">
        <thead className="bg-muted/50">
          <tr>
            {head.map((h, i) => (
              <th key={i} scope="col" className={TH}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">{children}</tbody>
      </table>
    </div>
  );
}

function Empty({ title }: { title: string }) {
  return <EmptyState icon={Inbox} title={title} className="py-8" />;
}

/** 행 전체를 누르면 패널 (행 크기로 늘린 버튼, 1:1 멘토링 목록과 같은 방식) */
function RowOpen({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className="text-left outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset"
    >
      {children}
    </button>
  );
}

function HistoryTable({ items, onOpen }: { items: History[]; onOpen: (id: string) => void }) {
  if (!items.length) return <Empty title="히스토리가 없어요" />;
  return (
    <Table head={["시각", "유형", "내용", "확인 상태"]}>
      {items.map((h) => {
        const lines = historyLines(h);
        const badge = checkBadge(h);
        return (
          <tr key={h.id} className="relative transition-colors hover:bg-sidebar-accent dark:hover:bg-muted/50">
            <td className={cn(TD, "w-20 text-body-sm text-foreground tabular-nums")}>{hhmm(h.occurred_at)}</td>
            <td className={cn(TD, "w-44 text-body-strong text-foreground")}>
              <RowOpen label={`${HISTORY_TYPE[h.type]} ${hhmm(h.occurred_at)} 열기`} onClick={() => onOpen(h.id)}>
                {HISTORY_TYPE[h.type]}
              </RowOpen>
            </td>
            <td className={TD}>
              <span className="flex flex-col gap-0.5">
                <span className="truncate text-body-sm text-foreground">{lines.main}</span>
                {lines.sub ? <span className="truncate text-caption text-muted-foreground">{lines.sub}</span> : null}
              </span>
            </td>
            <td className={cn(TD, "w-36")}>
              {badge ? (
                <Badge variant={badge.variant}>{badge.label}</Badge>
              ) : (
                <span className="text-caption text-muted-foreground">참고</span>
              )}
            </td>
          </tr>
        );
      })}
    </Table>
  );
}

const BREAK_KIND: Record<DayBreak["kind"], string> = { CAMERA_OFF: "카메라 OFF", ZEP_EXIT: "ZEP 퇴실" };

function breakNote(b: DayBreak): string {
  const notes: string[] = [];
  if (b.kind === "ZEP_EXIT") notes.push(b.counted ? "휴식으로 처리" : "휴식에 넣지 않음");
  if (b.over_minutes > 0) notes.push(`1회 제한 ${b.over_minutes}분 초과`);
  if (b.warning_seq)
    notes.push(b.warning_canceled ? `경고 ${b.warning_seq}번째 (취소)` : `이달 경고 ${b.warning_seq}번째`);
  return notes.join(" · ") || "—";
}

function BreakTable({ breaks, onOpen }: { breaks: DayBreak[]; onOpen: (historyId: string) => void }) {
  if (!breaks.length) return <Empty title="휴식 기록이 없어요" />;
  return (
    <Table head={["시작~끝", "종류", "길이", "특이사항", "관련 히스토리"]}>
      {breaks.map((b) => (
        <tr key={b.id}>
          <td className={cn(TD, "w-32 text-body-sm text-foreground tabular-nums")}>
            {hhmm(b.started_at)}~{b.ended_at ? hhmm(b.ended_at) : "진행 중"}
          </td>
          <td className={cn(TD, "w-28")}>
            <Badge variant={b.kind === "ZEP_EXIT" ? "destructive" : "warning"}>{BREAK_KIND[b.kind]}</Badge>
          </td>
          <td className={cn(TD, "w-20 text-body-sm text-foreground tabular-nums")}>{b.minutes}분</td>
          <td className={cn(TD, "text-body-sm text-foreground")}>{breakNote(b)}</td>
          <td className={cn(TD, "w-56")}>
            <span className="flex flex-wrap gap-1">
              {b.histories.length ? (
                b.histories.map((h) => (
                  <button
                    key={h.id}
                    type="button"
                    onClick={() => onOpen(h.id)}
                    className="rounded text-caption text-primary-text outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {HISTORY_TYPE[h.type]} {hhmm(h.occurred_at)}
                  </button>
                ))
              ) : (
                <span className="text-caption text-muted-foreground">—</span>
              )}
            </span>
          </td>
        </tr>
      ))}
    </Table>
  );
}

function requestedTime(c: Correction): string {
  const parts = [
    c.requested_entry_minute !== null ? `입실 ${minuteLabel(c.requested_entry_minute)}` : null,
    c.requested_exit_minute !== null ? `퇴실 ${minuteLabel(c.requested_exit_minute)}` : null,
  ].filter(Boolean);
  return parts.join(" · ") || "—";
}

function CorrectionTable({ items, onOpen }: { items: Correction[]; onOpen: (id: string) => void }) {
  if (!items.length) return <Empty title="출결 정정 기록이 없어요" />;
  return (
    <Table head={["요청 출결", "요청 시각", "근거 히스토리", "상태", "남긴 사람"]}>
      {items.map((c) => {
        const status = CORRECTION_STATUS[c.status];
        return (
          <tr key={c.id} className="relative transition-colors hover:bg-sidebar-accent dark:hover:bg-muted/50">
            <td className={cn(TD, "w-28")}>
              <RowOpen label={`${codeLabel(c.requested_code)} 정정 열기`} onClick={() => onOpen(c.id)}>
                <Badge variant={hrdVariant(codeLabel(c.requested_code))}>{codeLabel(c.requested_code)}</Badge>
              </RowOpen>
            </td>
            <td className={cn(TD, "w-40 text-body-sm text-foreground tabular-nums")}>{requestedTime(c)}</td>
            <td className={cn(TD, "text-body-sm text-foreground")}>{c.history_ids.length}건</td>
            <td className={cn(TD, "w-28")}>
              <Badge variant={status.variant}>{status.label}</Badge>
            </td>
            <td className={cn(TD, "w-44 text-body-sm text-foreground")}>
              {c.requested_by_name ?? "—"}
              <span className="ml-1 text-caption text-muted-foreground">{formatKst(c.requested_at, "M/d HH:mm")}</span>
            </td>
          </tr>
        );
      })}
    </Table>
  );
}

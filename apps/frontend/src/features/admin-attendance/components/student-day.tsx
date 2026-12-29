import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { CalendarCheck, ChevronLeft, ChevronRight, Inbox } from "lucide-react";
import type { ReactNode } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { HelpTip } from "@/components/ui/help-tip";
import { Segmented } from "@/components/ui/segmented";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { NO_CLASS_REASON, hhmm } from "../live";
import {
  HISTORY_TYPE,
  breakNote,
  deliveryChip,
  historyBadge,
  historyCheck,
  historyContent,
  hrdVariant,
  shiftDay,
  vacationRange,
} from "../student";
import {
  dayHistoriesQuery,
  studentDayQuery,
  type DayBreak,
  type DayVacation,
  type History,
  type StudentDay,
} from "../student-api";
import { DayNotes } from "./day-notes";
import { DayTimeline } from "./day-timeline";
import { HistorySheet } from "./history-sheet";
import { WarningSheet } from "./warning-sheet";
import type { DayTab, StudentSearch } from "./student-page";
import { UnderlineTab } from "@/components/underline-tabs";

const PATH = "/admin/attendance/students/$studentId";
const WEEKDAY = ["일", "월", "화", "수", "목", "금", "토"];

/** 고른 날 카드: 기준 시각 · HRD/ZEP/휴식 · 하루 흐름 · 히스토리/휴식 기록/메모 탭 (T93) */
export function StudentDayCard({
  cohortId,
  studentId,
  studentName,
  day,
  today,
  monthWarnings,
  canManage,
  search,
}: {
  cohortId: string;
  studentId: string;
  studentName: string;
  day: string;
  today: string;
  monthWarnings: number;
  /** 경고 결정·메모 쓰기 (`attendance.monitor.manage`) */
  canManage: boolean;
  search: StudentSearch;
}) {
  const navigate = useNavigate();
  const detail = useQuery(studentDayQuery(cohortId, studentId, day));
  const histories = useQuery(dayHistoriesQuery(cohortId, studentId, day));
  const go = (next: Partial<StudentSearch>) =>
    void navigate({ to: PATH, params: { studentId }, search: { ...search, ...next }, replace: true });
  const tab: DayTab = search.tab ?? "histories";
  const move = (n: number) => {
    const next = shiftDay(day, n);
    return { ...search, date: next, month: next.slice(0, 7), history: undefined, break: undefined };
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
          {detail.data.vacation ? <VacationBanner vacation={detail.data.vacation} /> : null}
          <DayStats day={detail.data} />
          <DayTimeline day={detail.data} />
        </>
      )}
      <div className="-mx-6 flex flex-col gap-3 border-t border-border px-6 pt-4">
        <div className="flex items-end gap-3 border-b border-border">
          <div role="tablist" aria-label="그날 기록" className="flex gap-1">
            <TabButton active={tab === "histories"} onClick={() => go({ tab: undefined, break: undefined })}>
              히스토리 <Count>{histories.data?.length}</Count>
            </TabButton>
            <TabButton active={tab === "breaks"} onClick={() => go({ tab: "breaks", check: undefined })}>
              휴식 기록 <Count>{detail.data?.breaks.length}</Count>
            </TabButton>
            <TabButton
              active={tab === "notes"}
              onClick={() => go({ tab: "notes", check: undefined, break: undefined })}
            >
              메모 <Count>{detail.data?.notes.length}</Count>
            </TabButton>
          </div>
          <span className="flex-1" />
          {tab === "histories" ? (
            <Segmented
              label="히스토리 구분"
              className="mb-1.5 w-56"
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
                items={search.check === "pending" ? items.filter((h) => h.check !== null) : items}
                day={detail.data}
                monthWarnings={monthWarnings}
                onOpen={(h) =>
                  h.type === "BREAK_OVER_LIMIT" && h.interval ? go({ break: h.interval.id }) : go({ history: h.id })
                }
              />
            )}
          </Loaded>
        ) : tab === "breaks" ? (
          <Loaded query={detail}>{(d) => <BreakTable day={d} onOpen={(id) => go({ break: id })} />}</Loaded>
        ) : (
          <Loaded query={detail}>
            {(d) => (
              <DayNotes
                key={d.date}
                cohortId={cohortId}
                studentId={studentId}
                day={d.date}
                notes={d.notes}
                canWrite={canManage}
              />
            )}
          </Loaded>
        )}
      </div>
      <HistorySheet
        cohortId={cohortId}
        studentName={studentName}
        historyId={search.history}
        day={detail.data}
        onClose={() => go({ history: undefined })}
      />
      <WarningSheet
        cohortId={cohortId}
        studentId={studentId}
        studentName={studentName}
        brk={detail.data?.breaks.find((b) => b.id === search.break)}
        today={today}
        monthWarnings={monthWarnings}
        canDecide={canManage}
        onClose={() => go({ break: undefined })}
      />
    </section>
  );
}

function Count({ children }: { children: number | undefined }) {
  return <span className="ml-1 tabular-nums opacity-70">{children ?? ""}</span>;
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
    <UnderlineTab active={active} onClick={onClick}>
      {children}
    </UnderlineTab>
  );
}

function ScheduleLine({ day }: { day: StudentDay }) {
  const s = day.schedule;
  return (
    <span className="ml-2 text-body-sm text-muted-foreground">
      {day.class_day
        ? `수업 ${s.start}~${s.end} · 점심 ${s.lunch_start}~${s.lunch_end}`
        : [NO_CLASS_REASON[day.no_class_reason ?? ""] ?? "수업이 없는 날", day.holiday_name]
            .filter(Boolean)
            .join(" · ")}
    </span>
  );
}

/** 승인된 휴가 날 안내 (V18 ④): 라벨 | 값 줄 — 기간 · 사유 · 승인 */
function VacationBanner({ vacation: v }: { vacation: DayVacation }) {
  const decided = [v.decided_at ? formatKst(v.decided_at, "M/d(EEE) HH:mm") : null, v.decided_by_name]
    .filter(Boolean)
    .join(" · ");
  return (
    <section aria-label="승인된 휴가" className="flex gap-3 rounded-xl border border-info/40 bg-info-subtle px-5 py-4">
      <CalendarCheck className="mt-0.5 size-5 shrink-0 text-info-text" aria-hidden />
      <div className="flex flex-col gap-2">
        <div className="flex items-center gap-2">
          <h3 className="text-body-strong text-foreground">승인된 휴가</h3>
          <Badge variant="secondary">감시 제외</Badge>
        </div>
        <dl className="grid grid-cols-[3rem_1fr] gap-x-3 gap-y-1 text-body-sm">
          <dt className="text-muted-foreground">기간</dt>
          <dd className="text-foreground">{vacationRange(v)}</dd>
          <dt className="text-muted-foreground">사유</dt>
          <dd className="text-foreground">{v.reason ?? "—"}</dd>
          <dt className="text-muted-foreground">승인</dt>
          <dd className="text-foreground">{decided || "—"}</dd>
        </dl>
      </div>
    </section>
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
  const overflow = day.breaks.reduce((sum, b) => sum + b.overflow_minutes, 0);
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
        {day.vacation ? (
          <span className="flex items-baseline gap-2">
            <span className="text-body-strong text-foreground">감시 제외</span>
            <span className="text-caption text-muted-foreground">휴가 · ZEP 기록을 판정하지 않음</span>
          </span>
        ) : (
          <>
            <span className="text-body-sm text-foreground tabular-nums">
              입실 {day.zep_entered_at ? hhmm(day.zep_entered_at) : "—"}
            </span>
            <span className="text-body-sm text-foreground tabular-nums">
              수강 준비 완료 {day.ready_at ? hhmm(day.ready_at) : "—"}
            </span>
          </>
        )}
      </Stat>
      <Stat
        label="휴식"
        help="수업 시간 안 ZEP 퇴장·카메라 OFF 시간이에요. 점심은 빼요. 1일 제한을 넘은 휴식은 훈련 불참이에요."
      >
        {day.vacation ? (
          <span className="text-body-sm text-muted-foreground">— 감시 제외라 계산하지 않음</span>
        ) : (
          <>
            <span className="text-body-strong text-foreground tabular-nums">
              {day.break_minutes}
              <span className="font-normal text-muted-foreground">
                {" "}
                / {day.break_limit_minutes}분 · {day.break_count}회 · 불참 {overflow}분
              </span>
            </span>
            <span className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
              <span
                className={cn("block h-full rounded-full", over ? "bg-destructive-text" : "bg-primary")}
                style={{ width: `${ratio * 100}%` }}
              />
            </span>
          </>
        )}
      </Stat>
    </div>
  );
}

const TH = "px-3 py-2 text-left text-caption-strong text-muted-foreground";
const TD = "px-3 py-2.5 align-middle";

/** `widths`: 칸 너비 (마지막 칸은 남은 폭). table-fixed는 첫 줄로 너비를 정하므로 colgroup에 둔다 */
function Table({ head, widths, children }: { head: string[]; widths: string[]; children: ReactNode }) {
  return (
    <div className="overflow-hidden rounded-xl border border-border">
      <table className="w-full table-fixed border-collapse">
        <colgroup>
          {head.map((h, i) => (
            <col key={h} className={widths[i]} />
          ))}
        </colgroup>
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

/**
 * 히스토리 표 (F172): 시각 · 유형(색 배지) · 내용 · 알림 · 확인 필요, 그날 이른 시각 먼저.
 * 행을 누르면 1회 휴식 제한 초과는 경고 결정 패널, 그 밖은 히스토리 패널.
 */
function HistoryTable({
  items,
  day,
  monthWarnings,
  onOpen,
}: {
  items: History[];
  day: StudentDay | undefined;
  monthWarnings: number;
  onOpen: (h: History) => void;
}) {
  if (!items.length)
    return <Empty title={day?.vacation ? "이날은 휴가로 감시 제외라 히스토리가 없어요." : "히스토리가 없어요"} />;
  return (
    <div className="flex flex-col gap-2">
      <Table head={["시각", "유형", "내용", "알림", "확인 필요"]} widths={["w-20", "w-48", "", "w-40", "w-36"]}>
        {items.map((h) => {
          const badge = historyBadge(h);
          const content = historyContent(h, {
            brk: day?.breaks.find((b) => b.id === h.interval?.id),
            limit: day?.break_limit_minutes,
            monthWarnings,
          });
          const check = historyCheck(h);
          return (
            <tr
              key={h.id}
              className={cn(
                "relative transition-colors hover:bg-sidebar-accent dark:hover:bg-muted/50",
                check?.pending && "bg-warning-subtle",
              )}
            >
              <td className={cn(TD, "text-body-sm text-foreground tabular-nums")}>{hhmm(h.occurred_at)}</td>
              <td className={TD}>
                <RowOpen label={`${HISTORY_TYPE[h.type]} ${hhmm(h.occurred_at)} 열기`} onClick={() => onOpen(h)}>
                  <Badge variant={badge.variant}>{badge.label}</Badge>
                </RowOpen>
              </td>
              <td className={cn(TD, "truncate text-body-sm text-foreground")}>
                <span className="font-semibold">{content.main}</span>
                {content.rest ? <span className="text-muted-foreground"> · {content.rest}</span> : null}
              </td>
              <td className={TD}>
                {h.deliveries.length ? (
                  <span className="flex flex-wrap gap-1">
                    {h.deliveries.map((d, i) => {
                      const chip = deliveryChip(d);
                      return (
                        <span
                          key={i}
                          className={cn(
                            "rounded-md border px-1.5 text-caption-strong whitespace-nowrap",
                            chip.tone === "failed"
                              ? "border-destructive/40 bg-destructive-subtle text-destructive-text"
                              : chip.tone === "warning"
                                ? "border-warning/50 bg-warning/15 text-warning-text"
                                : chip.tone === "ok"
                                  ? "border-border bg-card text-foreground"
                                  : "border-border bg-muted text-muted-foreground",
                          )}
                        >
                          {chip.label}
                        </span>
                      );
                    })}
                  </span>
                ) : (
                  <span className="text-body-sm text-muted-foreground">—</span>
                )}
              </td>
              <td className={TD}>
                {check ? (
                  <Badge variant={check.pending ? "warning" : "secondary"}>{check.label}</Badge>
                ) : (
                  <span className="text-body-sm text-muted-foreground">—</span>
                )}
              </td>
            </tr>
          );
        })}
      </Table>
      <p className="px-1 text-caption text-muted-foreground">
        행을 누르면 오른쪽 패널에 근거·알림 문구가 열려요. 1회 휴식 제한 초과는 경고 결정 패널로 열려요.
      </p>
    </div>
  );
}

const BREAK_KIND: Record<DayBreak["kind"], string> = { CAMERA_OFF: "카메라 OFF", ZEP_EXIT: "ZEP 퇴장" };

/** 휴식 기록 (T93): 시작 ~ 끝 · 판별 근거 · 휴식 소요 시간 · 특이사항(글). 1회 초과 행은 경고 결정 패널 */
function BreakTable({ day, onOpen }: { day: StudentDay; onOpen: (breakId: string) => void }) {
  if (!day.breaks.length) return <Empty title="휴식 기록이 없어요" />;
  const overflow = day.breaks.reduce((sum, b) => sum + b.overflow_minutes, 0);
  return (
    <div className="flex flex-col gap-2">
      <Table head={["시작 ~ 끝", "판별 근거", "휴식 소요 시간", "특이사항"]} widths={["w-36", "w-32", "w-32", ""]}>
        {day.breaks.map((b) => {
          const range = `${hhmm(b.started_at)} ~ ${b.ended_at ? hhmm(b.ended_at) : "진행 중"}`;
          return (
            <tr
              key={b.id}
              className={cn(
                "relative",
                b.warning_decision && "transition-colors hover:bg-sidebar-accent dark:hover:bg-muted/50",
              )}
            >
              <td className={cn(TD, "text-body-sm text-foreground tabular-nums")}>
                {b.warning_decision ? (
                  <RowOpen label={`${range} 휴식 경고 결정 열기`} onClick={() => onOpen(b.id)}>
                    {range}
                  </RowOpen>
                ) : (
                  range
                )}
              </td>
              <td className={cn(TD, "text-body-sm text-foreground")}>{BREAK_KIND[b.kind]}</td>
              <td className={cn(TD, "text-body-sm text-foreground tabular-nums")}>{b.minutes}분</td>
              <td className={cn(TD, "text-body-sm text-foreground")}>{breakNote(b)}</td>
            </tr>
          );
        })}
      </Table>
      <p className="flex items-center gap-1 px-1 text-caption text-muted-foreground">
        하루 휴식
        <span className="text-caption-strong text-foreground tabular-nums">
          {day.break_minutes} / {day.break_limit_minutes}분
        </span>
        · {day.break_count}회 · 불참 {overflow}분 · 점심·수업 외 시간은 빼요
      </p>
    </div>
  );
}

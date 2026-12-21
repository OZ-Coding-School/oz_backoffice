import { Badge } from "@/components/ui/badge";
import { formatMinutes } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import type { AttendanceLive } from "../api";
import { NO_CLASS_REASON, PHASE, hhmm, minuteLabel, toMinute } from "../live";

const DAY = 1440;
const pct = (minute: number) => `${(Math.min(Math.max(minute, 0), DAY) / DAY) * 100}%`;

/** 오늘 일정 (F170 ①): 구간 배지·지금·종료까지, 24시간 막대 + 기준 시각 표지 */
export function TodayCard({ today }: { today: AttendanceLive["today"] }) {
  const s = today.schedule;
  const now = toMinute(hhmm(today.now));
  const m = {
    watch: toMinute(s.watch_start),
    start: toMinute(s.start),
    zep: toMinute(s.zep_late_from),
    late: toMinute(s.late_entry_from),
    lunchStart: toMinute(s.lunch_start),
    lunchEnd: toMinute(s.lunch_end),
    end: toMinute(s.end),
    checkout: toMinute(s.normal_checkout_from),
    deadline: toMinute(s.checkout_deadline),
  };
  const phase = PHASE[today.phase];
  const toEnd = m.end - now;
  const segments = [
    { from: 0, to: m.watch, label: "일정 외 시간", tone: "off" },
    { from: m.watch, to: m.start, label: "수업 전", tone: "before" },
    { from: m.start, to: m.lunchStart, label: "수업", tone: "class" },
    { from: m.lunchStart, to: m.lunchEnd, label: "점심", tone: "lunch" },
    // 퇴실 QR은 종료 10분 전부터 정상이라 퇴실 구간은 그때부터 (수업은 종료까지)
    { from: m.lunchEnd, to: m.checkout, label: "수업", tone: "class" },
    { from: m.checkout, to: m.deadline, label: "퇴실", tone: "checkout" },
    { from: m.deadline, to: DAY, label: "일정 외 시간", tone: "off" },
  ].filter((g) => g.to > g.from);
  // 입실 마감은 '마감'이라 지각·지연이 시작되는 분의 1분 전까지 (10:11부터 지각이면 10:10:59까지 → 10:10)
  // ZEP 미입실 유예는 HRD 입실 마감에서 세므로(T73) 유예가 0분이면 두 마감이 같아 하나로 합친다
  const zepDeadline = m.zep - 1;
  const hrdDeadline = m.late - 1;
  const entryMarkers =
    zepDeadline === hrdDeadline
      ? [
          {
            at: hrdDeadline,
            label: `HRD·ZEP 입실 마감 ${minuteLabel(hrdDeadline)}`,
            tone: "destructive",
            align: "center",
          },
        ]
      : [
          { at: hrdDeadline, label: `HRD 입실 마감 ${minuteLabel(hrdDeadline)}`, tone: "destructive", align: "end" },
          { at: zepDeadline, label: `ZEP 입실 마감 ${minuteLabel(zepDeadline)}`, tone: "destructive", align: "start" },
        ];
  const markers = [
    ...entryMarkers,
    ...(today.monitoring_day ? [{ at: now, label: `지금 ${hhmm(today.now)}`, tone: "now", align: "center" }] : []),
    { at: m.checkout, label: `퇴실 시작 ${s.normal_checkout_from}`, tone: "warning", align: "end" },
    { at: m.deadline, label: `퇴실 마감 ${s.checkout_deadline}`, tone: "warning", align: "center" },
  ];

  const placed = placePills(markers);
  const rows = Math.max(1, ...placed.map((k) => k.row + 1));

  return (
    <section
      aria-label="오늘 일정"
      className="flex flex-col gap-4 rounded-2xl border border-border bg-card p-5 shadow-sm"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 className="text-h3 text-foreground">오늘 일정</h2>
        <Badge variant={phase.variant}>{phase.label}</Badge>
        <span className="text-body-sm text-muted-foreground">
          {today.monitoring_day
            ? [hhmm(today.now), ...(toEnd > 0 && now >= m.watch ? [`종료까지 ${formatMinutes(toEnd)}`] : [])].join(
                " · ",
              )
            : (NO_CLASS_REASON[today.no_class_reason ?? ""] ?? "오늘은 출결을 기록하지 않아요")}
        </span>
        <span className="flex-1" />
        <span className="text-caption text-muted-foreground">
          감시 {s.watch_start}~{s.checkout_deadline} · 수업 {s.start}~{s.end} · 점심 {s.lunch_start}~{s.lunch_end}
        </span>
      </div>
      <div
        className={cn("relative pb-9", !today.monitoring_day && "opacity-50")}
        style={{ paddingTop: rows * PILL_ROW + 4 }}
      >
        {markers.map((k) => (
          <span
            key={k.label}
            className="absolute bottom-9 w-0.5 -translate-x-1/2"
            style={{ left: pct(k.at), top: rows * PILL_ROW + 4 }}
          >
            <span
              className={cn(
                "absolute inset-0",
                k.tone === "now" ? "bg-primary" : k.tone === "warning" ? "bg-warning-text" : "bg-destructive-text",
              )}
            />
          </span>
        ))}
        <MarkerPills markers={placed} rows={rows} />
        <div aria-hidden className="flex h-7 overflow-hidden rounded-md border border-border">
          {segments.map((g, i) => (
            <span
              key={i}
              className={cn(
                "flex items-center truncate border-r border-border px-1.5 text-caption last:border-r-0",
                g.tone === "off" && "border-dashed bg-muted/40 text-muted-foreground",
                g.tone === "before" && "bg-muted text-muted-foreground",
                g.tone === "class" && "bg-primary/15 text-primary-text",
                g.tone === "lunch" && "bg-muted text-muted-foreground",
                g.tone === "checkout" && "bg-warning/15 text-warning-text",
                today.monitoring_day && g.from >= now && "opacity-50",
              )}
              style={{ width: pct(g.to - g.from) }}
            >
              {g.label}
            </span>
          ))}
        </div>
        <ul aria-label="오늘 기준 시각" className="sr-only">
          {markers.map((k) => (
            <li key={k.label}>{k.label}</li>
          ))}
        </ul>
        <TimeTicks
          ticks={[
            { at: 0, text: "00:00" },
            { at: m.watch, text: `${s.watch_start} 감시 시작`, low: true },
            { at: m.start, text: `${s.start} 시작` },
            { at: m.lunchStart, text: s.lunch_start, low: true },
            { at: m.lunchEnd, text: s.lunch_end },
            { at: m.end, text: `${s.end} 종료` },
            { at: DAY, text: "24:00" },
          ]}
        />
      </div>
    </section>
  );
}

const PILL_ROW = 24;
// 막대 폭 약 960px = 1440분 → 1px ≈ 1.5분. 표지 폭은 글자 수로 어림한다
const MIN_PER_PX = 1.5;

interface Marker {
  at: number;
  label: string;
  tone: string;
  align: string;
}

/** 표지가 겹치면 위 줄로 올린다 (지금 시각이 ZEP 입실 마감·HRD 지각 근처일 때) */
function placePills(markers: Marker[]): (Marker & { row: number })[] {
  const taken: [number, number][][] = [];
  return markers.map((k) => {
    const width = (k.label.length * 8 + 16) * MIN_PER_PX;
    const from = k.align === "end" ? k.at - width : k.align === "start" ? k.at : k.at - width / 2;
    const span: [number, number] = [from, from + width];
    let row = 0;
    while (taken[row]?.some(([a, b]) => span[0] < b && a < span[1])) row += 1;
    (taken[row] ??= []).push(span);
    return { ...k, row };
  });
}

function MarkerPills({ markers, rows }: { markers: (Marker & { row: number })[]; rows: number }) {
  return (
    <>
      {markers.map((k) => (
        <span
          key={k.label}
          aria-hidden
          className={cn(
            "absolute rounded px-1.5 py-0.5 text-caption-strong whitespace-nowrap text-primary-foreground",
            k.tone === "now" ? "bg-primary" : k.tone === "warning" ? "bg-warning-text" : "bg-destructive-text",
            k.align === "end" ? "-translate-x-full" : k.align === "start" ? "" : "-translate-x-1/2",
          )}
          style={{ left: pct(k.at), top: (rows - 1 - k.row) * PILL_ROW }}
        >
          {k.label}
        </span>
      ))}
    </>
  );
}

function TimeTicks({ ticks }: { ticks: { at: number; text: string; low?: boolean }[] }) {
  return (
    <div aria-hidden className="absolute inset-x-0 bottom-0 h-9">
      {ticks.map((t) => (
        <span
          key={t.text}
          className={cn(
            "absolute text-caption whitespace-nowrap text-muted-foreground",
            t.low ? "top-5" : "top-1",
            t.at === 0 ? "" : t.at === DAY ? "-translate-x-full" : "-translate-x-1/2",
          )}
          style={{ left: pct(t.at) }}
        >
          {t.text}
        </span>
      ))}
    </div>
  );
}

import { useState, type ReactNode } from "react";

import { HelpTip } from "@/components/ui/help-tip";
import { cn } from "@/lib/utils";

import { minuteLabel } from "../live";
import { barStyle, breakBars, markStyle, scheduleBars, segmentBars, timelineRange, toMinuteOrNull } from "../student";
import type { DayBreak, StudentDay } from "../student-api";

type Range = ReturnType<typeof timelineRange>;

const BREAK_KIND: Record<DayBreak["kind"], string> = { CAMERA_OFF: "카메라 OFF", ZEP_EXIT: "ZEP 퇴장" };

function span(from: number, to: number): string {
  return `${minuteLabel(from)} ~ ${minuteLabel(to)} · ${to - from}분`;
}

/**
 * 하루 흐름 (T93): 한 카드 안에 위 시간축, 묶음(훈련 일정 · 온라인 참여 기록 · 공식 출결 기록)을 구분선으로 나눈다.
 * 막대에 올리면 종류·시각·길이 툴팁. 휴식 막대 끝의 빨간 부분은 1일 제한을 넘은 훈련 불참이다.
 */
export function DayTimeline({ day }: { day: StudentDay }) {
  const range = timelineRange(day);
  // 끝나지 않은 구간은 지금까지 그린다 (화면을 연 시각 기준)
  const [now] = useState(() => new Date().toISOString());
  const zep = segmentBars(day.segments, ["ZEP_ONLINE"], day, now);
  const camera = segmentBars(day.segments, ["CAMERA_ON"], day, now);
  const breaks = breakBars(day.breaks, day, now);
  const overflow = day.breaks.reduce((sum, b) => sum + b.overflow_minutes, 0);
  const entry = toMinuteOrNull(day.hrd?.entry_time);
  const exit = toMinuteOrNull(day.hrd?.exit_time);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-1">
        <h3 className="text-body-strong text-foreground">하루 흐름</h3>
        <HelpTip label="하루 흐름">
          ZEP 접속·카메라는 받은 로그로 그려요. 휴식은 퇴장·카메라 OFF 하나라도 있는 시간이고, 1일 제한을 넘은 부분은
          훈련 불참이에요. HRD-Net은 입실·퇴실 시각이에요.
        </HelpTip>
        <span className="flex-1" />
        <Legend />
      </div>
      <div className="relative overflow-visible rounded-xl border border-border bg-card px-4 pt-2 pb-3">
        <Grid range={range} />
        <Row label="">
          <div aria-hidden className="relative h-5">
            {range.hours.map((m) => (
              <span
                key={m}
                className="absolute top-0.5 -translate-x-1/2 text-caption text-muted-foreground tabular-nums"
                style={markStyle(m, range)}
              >
                {minuteLabel(m)}
              </span>
            ))}
          </div>
        </Row>
        <Group title="훈련 일정" divided={false}>
          <Row label="일정">
            <Track label="일정">
              {scheduleBars(day).map((b, i) => (
                <span
                  key={i}
                  className={cn(
                    "absolute inset-y-0.5 flex items-center truncate rounded-sm px-1.5 text-caption",
                    b.kind === "class" ? "bg-primary/25 text-primary-text" : "bg-muted text-muted-foreground",
                  )}
                  style={barStyle(b, range)}
                >
                  {b.label}
                </span>
              ))}
            </Track>
          </Row>
        </Group>
        <div className="relative">
          <HrdLines entry={entry} exit={exit} range={range} />
          <Group
            title="온라인 참여 기록"
            aside={`휴식 ${day.break_minutes}분 / 하루 제한 ${day.break_limit_minutes}분 · 훈련 불참 ${overflow}분`}
          >
            <Row label="ZEP 접속">
              <Track label={`ZEP 접속 ${zep.length}구간`}>
                {zep.map((b, i) => (
                  <Bar key={i} bar={b} range={range} tip={["ZEP 접속", span(b.from, b.to)]} className="bg-success/25">
                    <span className="px-1.5 text-caption text-success-text">접속</span>
                  </Bar>
                ))}
              </Track>
            </Row>
            <Row label="카메라">
              <Track label={`카메라 ON ${camera.length}구간`}>
                {camera.map((b, i) => (
                  <Bar key={i} bar={b} range={range} tip={["카메라 ON", span(b.from, b.to)]} className="bg-success">
                    <span className="px-1.5 text-caption text-white">ON</span>
                  </Bar>
                ))}
              </Track>
            </Row>
            <Row label="휴식 · 불참">
              <Track label={`휴식 ${breaks.length}회 · 훈련 불참 ${overflow}분`}>
                {breaks.map((b) => {
                  const cut =
                    b.overflowFrom !== null && b.overflowFrom < b.to ? Math.max(b.overflowFrom, b.from) : null;
                  const tip = [`휴식 · ${BREAK_KIND[b.kind]}`, span(b.from, b.to)];
                  if (cut !== null) tip.push(`훈련 불참 ${span(cut, b.to)}`);
                  return (
                    <Bar key={b.id} bar={b} range={range} tip={tip} className="bg-warning">
                      {cut !== null ? (
                        <span
                          aria-hidden
                          className="absolute inset-y-0 right-0 bg-destructive"
                          style={{ width: `${((b.to - cut) / (b.to - b.from)) * 100}%` }}
                        />
                      ) : null}
                    </Bar>
                  );
                })}
              </Track>
            </Row>
          </Group>
          <Group title="공식 출결 기록">
            <Row label="HRD-Net">
              <Track label={`HRD-Net 입실 ${day.hrd?.entry_time ?? "없음"} 퇴실 ${day.hrd?.exit_time ?? "없음"}`}>
                {entry !== null ? <HrdMark minute={entry} label={`입실 ${day.hrd?.entry_time}`} range={range} /> : null}
                {exit !== null ? <HrdMark minute={exit} label={`퇴실 ${day.hrd?.exit_time}`} range={range} /> : null}
              </Track>
            </Row>
          </Group>
        </div>
      </div>
    </div>
  );
}

const LABEL_COL = "grid grid-cols-[80px_minmax(0,1fr)] items-center gap-3";

/** 1시간·30분 세로 눈금 (라벨 칸을 뺀 자리) */
function Grid({ range }: { range: Range }) {
  return (
    <div aria-hidden className={cn(LABEL_COL, "pointer-events-none absolute inset-x-4 top-7 bottom-3")}>
      <span />
      <div className="relative h-full">
        {range.halves.map((m) => (
          <span key={m} className="absolute inset-y-0 w-px bg-border/50" style={markStyle(m, range)} />
        ))}
        {range.hours.map((m) => (
          <span key={m} className="absolute inset-y-0 w-px bg-border" style={markStyle(m, range)} />
        ))}
      </div>
    </div>
  );
}

/** HRD 입실·퇴실 시각의 옅은 파란 세로선 (ZEP 줄부터 HRD 줄까지) */
function HrdLines({ entry, exit, range }: { entry: number | null; exit: number | null; range: Range }) {
  return (
    <div aria-hidden className={cn(LABEL_COL, "pointer-events-none absolute inset-x-0 top-8 bottom-3")}>
      <span />
      <div className="relative h-full">
        {[entry, exit].map((m, i) =>
          m === null ? null : (
            <span key={i} className="absolute inset-y-0 w-px bg-info/40" style={markStyle(m, range)} />
          ),
        )}
      </div>
    </div>
  );
}

function Group({
  title,
  aside,
  divided = true,
  children,
}: {
  title: string;
  aside?: string;
  divided?: boolean;
  children: ReactNode;
}) {
  return (
    <div className={cn("flex flex-col gap-1.5 pt-2 pb-2 last:pb-0", divided && "border-t border-border")}>
      <div className="relative flex items-center justify-between gap-3">
        <span className="text-caption-strong text-muted-foreground">{title}</span>
        {aside ? <span className="text-caption text-muted-foreground tabular-nums">{aside}</span> : null}
      </div>
      {children}
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={LABEL_COL}>
      <span className="text-caption text-foreground">{label}</span>
      {children}
    </div>
  );
}

function Track({ children, label }: { children: ReactNode; label: string }) {
  return (
    <div role="img" aria-label={label} className="relative h-6">
      {children}
    </div>
  );
}

/** 막대 + 올리거나 포커스하면 툴팁 */
function Bar({
  bar,
  range,
  tip,
  className,
  children,
}: {
  bar: { from: number; to: number };
  range: Range;
  tip: string[];
  className: string;
  children?: ReactNode;
}) {
  return (
    <span
      tabIndex={0}
      aria-label={tip.join(", ")}
      className={cn(
        "group absolute inset-y-0.5 flex items-center rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring",
        className,
      )}
      style={barStyle(bar, range)}
    >
      <span className="relative flex h-full w-full items-center overflow-hidden rounded-sm">{children}</span>
      <span
        role="tooltip"
        className="pointer-events-none absolute bottom-full left-0 z-20 mb-1 hidden w-max flex-col gap-0.5 rounded-md bg-foreground px-2.5 py-1.5 text-caption text-background shadow-md group-hover:flex group-focus-visible:flex"
      >
        <span className="text-caption-strong">{tip[0]}</span>
        {tip.slice(1).map((t, i) => (
          <span key={i} className={cn("tabular-nums", i === 1 && "text-destructive")}>
            {t}
          </span>
        ))}
      </span>
    </span>
  );
}

function HrdMark({ minute, label, range }: { minute: number; label: string; range: Range }) {
  return (
    <span className="absolute inset-y-0 flex items-center gap-1" style={markStyle(minute, range)}>
      <span aria-hidden className="size-2 -translate-x-1/2 rotate-45 bg-info" />
      <span className="rounded-full bg-info px-2 py-0.5 text-caption whitespace-nowrap text-white tabular-nums">
        {label}
      </span>
    </span>
  );
}

function Legend() {
  const items = [
    { label: "수업", className: "bg-primary/25" },
    { label: "ZEP 접속", className: "bg-success/25" },
    { label: "카메라 ON", className: "bg-success" },
    { label: "휴식", className: "bg-warning" },
    { label: "훈련 불참", className: "bg-destructive" },
    { label: "HRD-Net 입실·퇴실", className: "mx-0.5 size-2 rotate-45 rounded-none bg-info" },
  ];
  return (
    <ul aria-label="범례" className="flex flex-wrap gap-3">
      {items.map((i) => (
        <li key={i.label} className="flex items-center gap-1.5 text-caption text-muted-foreground">
          <span aria-hidden className={cn("size-2.5 rounded-sm", i.className)} />
          {i.label}
        </li>
      ))}
    </ul>
  );
}

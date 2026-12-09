import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { barPercent } from "../dashboard";

/** 대시보드 카드: 아이콘 칩 · 제목 · 오른쪽 동작 (멘토링 대시보드 FE-23과 같은 모양) */
export function DashCard({
  title,
  icon: Icon,
  actions,
  children,
  className,
}: {
  title: string;
  icon: LucideIcon;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      aria-label={title}
      className={cn("flex min-w-0 flex-col gap-4 rounded-2xl border border-border bg-card p-5 shadow-sm", className)}
    >
      <div className="flex items-center gap-2">
        <span className="inline-flex size-7 items-center justify-center rounded-lg bg-sidebar-accent text-sidebar-accent-foreground">
          <Icon aria-hidden className="size-4" />
        </span>
        <h3 className="flex-1 text-body-strong text-foreground">{title}</h3>
        {actions}
      </div>
      {children}
    </section>
  );
}

export interface BarSegment {
  label: string;
  value: number;
  className: string;
}

export interface BarDay {
  date: string;
  segments: BarSegment[];
}

/**
 * 날짜별 쌓은 막대 (차트 라이브러리 없이, F164). 막대마다 aria-label에 날짜와 값을 적고,
 * 날짜 글자는 7일 이하면 모두, 그보다 많으면 일정한 간격으로 보인다.
 */
export function DailyBars({ label, days, legend }: { label: string; days: BarDay[]; legend: BarSegment[] }) {
  const totals = days.map((d) => d.segments.reduce((sum, s) => sum + s.value, 0));
  const max = Math.max(0, ...totals);
  const step = days.length <= 7 ? 1 : days.length <= 14 ? 2 : 5;
  return (
    <div className="flex flex-col gap-2">
      <div role="list" aria-label={label} className="flex h-36 items-end gap-1 border-b border-border">
        {days.map((d, i) => (
          <div
            key={d.date}
            role="listitem"
            aria-label={`${formatKst(d.date, "M월 d일")} ${d.segments.map((s) => `${s.label} ${s.value}`).join(" · ")}`}
            title={`${formatKst(d.date, "M.d")} · ${d.segments.map((s) => `${s.label} ${s.value}`).join(" · ")}`}
            className="flex h-full min-w-0 flex-1 flex-col justify-end"
          >
            <div
              className="flex flex-col-reverse overflow-hidden rounded-t-sm"
              style={{ height: `${barPercent(totals[i] ?? 0, max)}%` }}
            >
              {d.segments.map((s) =>
                s.value > 0 ? (
                  <span key={s.label} className={s.className} style={{ flexGrow: s.value, minHeight: 2 }} />
                ) : null,
              )}
            </div>
          </div>
        ))}
      </div>
      <div aria-hidden className="flex gap-1">
        {days.map((d, i) => (
          <span key={d.date} className="min-w-0 flex-1 text-center text-caption text-muted-foreground">
            {(days.length - 1 - i) % step === 0 ? formatKst(d.date, "M.d") : ""}
          </span>
        ))}
      </div>
      <p className="flex flex-wrap gap-3 text-caption text-muted-foreground">
        {legend.map((s) => (
          <span key={s.label} className="inline-flex items-center gap-1.5">
            <span aria-hidden className={cn("size-2.5 rounded-sm", s.className)} />
            {s.label} {s.value}
          </span>
        ))}
      </p>
    </div>
  );
}

/** 표 칸 머리 */
export function HeadRow({ columns, labels, right = [] }: { columns: string; labels: string[]; right?: number[] }) {
  return (
    <div
      role="row"
      className={cn(columns, "border-b border-border bg-muted px-4 py-2 text-caption text-muted-foreground")}
    >
      {labels.map((h, i) => (
        <span key={h} role="columnheader" className={cn(right.includes(i) && "text-right")}>
          {h}
        </span>
      ))}
    </div>
  );
}

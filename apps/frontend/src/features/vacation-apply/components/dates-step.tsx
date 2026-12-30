import { TZDate } from "@date-fns/tz";
import { useState } from "react";
import type { DayButtonProps } from "react-day-picker";

import { Calendar } from "@/components/ui/calendar";
import { TIME_ZONE } from "@/lib/datetime";
import { useMediaQuery } from "@/lib/use-media-query";
import { cn } from "@/lib/utils";

import { kstDateKey } from "@/features/apply/slots";

import type { VacationSummary } from "../api";
import { pickDay } from "../dates";

function monthOf(key: string): Date {
  const [y, m] = key.split("-").map(Number);
  return new TZDate(y ?? 1970, (m ?? 1) - 1, 1, TIME_ZONE);
}

/** 이미 휴가가 있는 날은 숫자 아래에 '휴가'를 적는다 (V19 ④) */
function DayButton({ day: _day, modifiers, className, children, ...props }: DayButtonProps) {
  return (
    <button {...props} className={cn(className, modifiers.occupied && "flex-col gap-0.5 leading-none")}>
      {children}
      {modifiers.occupied ? <span className="text-caption leading-none">휴가</span> : null}
    </button>
  );
}

/**
 * ② 날짜 선택 (Figma `신청하기 ② 날짜`, V19 ④). 휴가 시작일과 종료일을 차례로 누른다.
 * 고를 수 있는 날은 현황의 `selectable_days`(어제 ~ 기수 종료일 훈련일) 중 AVAILABLE. 데스크톱은 두 달.
 */
export function DatesStep({
  summary,
  start,
  end,
  onChange,
  error,
}: {
  summary: VacationSummary;
  start: string | null;
  end: string | null;
  onChange: (range: { start: string; end: string | null }) => void;
  error?: React.ReactNode;
}) {
  const wide = useMediaQuery("(min-width: 1024px)");
  const days = summary.selectable_days;
  const states = new Map(days.map((d) => [d.date, d.state]));
  const first = days[0]?.date;
  const last = days.at(-1)?.date;
  const [month, setMonth] = useState<Date | undefined>(() => monthOf(start ?? first ?? kstDateKey(new Date())));
  const rangeEnd = end ?? start;
  const inRange = (date: Date) => {
    const key = kstDateKey(date);
    return !!start && !!rangeEnd && key >= start && key <= rangeEnd;
  };

  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-border bg-card p-4 shadow-sm md:p-6">
      <div className="flex flex-col gap-1">
        <h2 className="text-h3 text-foreground">휴가 날짜를 골라 주세요</h2>
        <p className="text-body text-muted-foreground">휴가 시작일과 휴가 종료일을 순서대로 누르세요.</p>
      </div>
      {error}
      <Calendar
        className="border-0 bg-transparent p-0"
        showOutsideDays={false}
        numberOfMonths={wide ? 2 : 1}
        month={month}
        onMonthChange={setMonth}
        {...(first ? { startMonth: monthOf(first) } : {})}
        {...(last ? { endMonth: monthOf(last) } : {})}
        classNames={{
          months: "relative flex flex-col gap-6 lg:flex-row lg:gap-10",
          month: "flex flex-1 flex-col gap-3",
          month_caption: "flex h-8 items-center px-1",
          nav: "absolute top-0 right-0 flex h-8 items-center gap-1",
          day_button: cn(
            "mx-auto inline-flex size-10 items-center justify-center rounded-md border border-transparent text-body text-foreground outline-none",
            "hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none",
          ),
          today: "[&>button]:border-primary",
        }}
        disabled={(date) => states.get(kstDateKey(date)) !== "AVAILABLE"}
        modifiers={{
          occupied: (date) => states.get(kstDateKey(date)) === "OCCUPIED",
          picked: inRange,
        }}
        modifiersClassNames={{
          occupied:
            "[&>button]:border-info [&>button]:bg-info-subtle [&>button]:text-info-text [&>button]:opacity-100!",
          picked: "[&>button]:bg-primary! [&>button]:text-primary-foreground! [&>button]:opacity-100!",
        }}
        components={{ DayButton }}
        onDayClick={(date, modifiers) => {
          if (modifiers.disabled) return;
          onChange(pickDay({ start, end }, kstDateKey(date)));
        }}
      />
    </section>
  );
}

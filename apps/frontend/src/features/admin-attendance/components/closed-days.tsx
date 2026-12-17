import { TZDate } from "@date-fns/tz";
import { useQuery } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { Popover as PopoverPrimitive } from "radix-ui";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Calendar } from "@/components/ui/calendar";
import { kstDateKey } from "@/features/apply/slots";
import { holidaysQuery } from "@/features/mentor-schedule/api";
import { TIME_ZONE, formatKst } from "@/lib/datetime";

const dateOf = (key: string) => new TZDate(`${key}T12:00:00+09:00`, TIME_ZONE);
function monthEnd(key: string): string {
  const last = new Date(Date.UTC(Number(key.slice(0, 4)), Number(key.slice(5, 7)), 0)).getUTCDate();
  return `${key}-${String(last).padStart(2, "0")}`;
}
const label = (key: string) => formatKst(dateOf(key), "M월 d일 (E)");

/** [추가]: 버튼 아래 달력 팝오버에서 여러 날을 켜고 끈다 (F169). 저장은 아래 저장 막대 */
export function ClosedDaysAdd({
  value,
  onChange,
  disabled,
}: {
  value: string[];
  onChange: (next: string[]) => void;
  disabled?: boolean;
}) {
  const [month, setMonth] = useState<Date>(() => dateOf(value[0] ?? kstDateKey(new Date())));
  const key = kstDateKey(month).slice(0, 7);
  const holidays = useQuery(holidaysQuery(`${key}-01`, monthEnd(key)));
  return (
    <PopoverPrimitive.Root>
      <PopoverPrimitive.Trigger asChild disabled={disabled}>
        <Button variant="outline" size="sm" disabled={disabled}>
          <Plus aria-hidden />
          추가
        </Button>
      </PopoverPrimitive.Trigger>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content align="end" sideOffset={6} className="z-50" aria-label="휴강일 고르기">
          <Calendar
            mode="multiple"
            month={month}
            onMonthChange={setMonth}
            selected={value.map(dateOf)}
            onSelect={(days) => onChange((days ?? []).map((d) => kstDateKey(d)).sort())}
            holidays={(holidays.data?.items ?? []).map((h) => dateOf(h.holiday_date))}
            className="shadow-lg"
          />
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  );
}

/** 휴강일 칩 (× 빼기) */
export function ClosedDayChips({
  value,
  onChange,
  disabled,
}: {
  value: string[];
  onChange: (next: string[]) => void;
  disabled?: boolean;
}) {
  if (!value.length)
    return <p className="text-body-sm text-muted-foreground">휴강일이 없어요. 법정공휴일은 따로 넣지 않아도 돼요.</p>;
  return (
    <ul aria-label="휴강일" className="flex flex-wrap gap-2">
      {value.map((key) => (
        <li
          key={key}
          className="inline-flex items-center gap-1 rounded-full bg-muted py-1 pr-1.5 pl-3 text-body-sm text-foreground"
        >
          {label(key)}
          {disabled ? null : (
            <button
              type="button"
              aria-label={`${label(key)} 빼기`}
              onClick={() => onChange(value.filter((d) => d !== key))}
              className="inline-flex size-5 items-center justify-center rounded-full text-muted-foreground outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring"
            >
              <X aria-hidden className="size-3.5" />
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

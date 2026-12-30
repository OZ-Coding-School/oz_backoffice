import { rangeLabel } from "../dates";
import { Row } from "./balance-rows";

/** '선택한 날짜' 카드 (V19 ④): 휴가 기간 · 휴가일수 · 차감 예정 휴가. 데스크톱은 오른쪽, 태블릿·휴대폰은 아래 */
export function SelectedCard({
  start,
  end,
  calendarDays,
  charged,
}: {
  start: string | null;
  end: string | null;
  calendarDays: number | null;
  charged: number | null;
}) {
  return (
    <section
      aria-label="선택한 날짜"
      className="flex flex-col gap-4 rounded-2xl border border-border bg-card p-4 shadow-sm md:p-6"
    >
      <h2 className="text-h3 text-foreground">선택한 날짜</h2>
      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] items-center gap-x-6 gap-y-2.5">
        <Row label="휴가 기간" value={start ? rangeLabel(start, end ?? start) : "-"} />
        <Row label="휴가일수" value={calendarDays ? `${calendarDays}일` : "-"} />
        <Row
          label="차감 예정 휴가"
          help="훈련일에 해당하는 날짜만 잔여 휴가가 차감되어요."
          value={charged !== null ? `${charged}개` : "-"}
        />
      </dl>
    </section>
  );
}

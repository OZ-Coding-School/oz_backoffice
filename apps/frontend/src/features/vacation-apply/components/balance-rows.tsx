import { HelpTip } from "@/components/ui/help-tip";

import type { VacationSummary } from "../api";
import { dayLabel } from "../dates";

/** 휴가 현황 네 줄 (V19 ③·V20 ②): 승인 대기 · 사용 · 미사용 · 다음 휴가 지급일 */
export function BalanceRows({ summary }: { summary: VacationSummary }) {
  return (
    <dl className="grid grid-cols-[max-content_minmax(0,1fr)] items-center gap-x-6 gap-y-2.5">
      <Row label="승인 대기" value={`${summary.pending_count}개`} />
      <Row label="사용" value={`${summary.approved_count}개`} />
      <Row label="미사용" value={`${summary.unused_count}개`} />
      <Row
        label="다음 휴가 지급일"
        help="개강일부터 한 달(단위기간)이 끝날 때마다 휴가가 1개씩 지급돼요."
        value={summary.next_earn_date ? dayLabel(summary.next_earn_date) : "없음"}
      />
    </dl>
  );
}

export function Row({ label, value, help }: { label: string; value: string; help?: string }) {
  return (
    <div className="contents">
      <dt className="flex items-center gap-1 text-body whitespace-nowrap text-muted-foreground">
        {label}
        {help ? <HelpTip label={label}>{help}</HelpTip> : null}
      </dt>
      <dd className="text-body-strong text-foreground">{value}</dd>
    </div>
  );
}

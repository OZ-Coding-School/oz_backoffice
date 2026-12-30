import { ChevronDown, TreePalm } from "lucide-react";

import { cn } from "@/lib/utils";

import type { VacationSummary } from "../api";
import { BalanceRows } from "./balance-rows";

/**
 * ① 종류 선택 (Figma `신청하기 ① 종류`, V19 ③). 지금은 휴가 신청 카드 하나.
 * 데스크톱은 오른쪽 '휴가 현황' 카드(페이지가 그린다), 태블릿·휴대폰은 카드를 고르면 펼쳐져 같은 네 줄을 보여 준다.
 */
export function KindStep({
  summary,
  selected,
  onSelect,
}: {
  summary: VacationSummary;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-border bg-card p-4 shadow-sm md:p-6">
      <h2 className="text-h3 text-foreground">무엇을 신청할까요?</h2>
      <div
        role="radiogroup"
        aria-label="신청 종류"
        className={cn(
          "flex flex-col rounded-xl border transition-colors",
          selected ? "border-primary bg-accent" : "border-border bg-card",
        )}
      >
        <button
          type="button"
          role="radio"
          aria-checked={selected}
          onClick={onSelect}
          className="flex items-center gap-3 rounded-xl p-4 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <span
            aria-hidden
            className="inline-flex size-10 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary-text"
          >
            <TreePalm className="size-5" />
          </span>
          <span className="flex-1 text-body-strong text-foreground">휴가 신청</span>
          <ChevronDown
            aria-hidden
            className={cn("size-4 text-muted-foreground transition-transform lg:hidden", selected && "rotate-180")}
          />
        </button>
        {selected ? (
          <div className="border-t border-border px-4 pt-3 pb-4 lg:hidden">
            <BalanceRows summary={summary} />
          </div>
        ) : null}
      </div>
    </section>
  );
}

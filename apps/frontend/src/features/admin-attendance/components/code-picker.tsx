import { cn } from "@/lib/utils";

import { CORRECTION_CODES, toggleCode } from "../student";
import type { CorrectionCode } from "../student-api";

/**
 * 요청 출결 고르기 (T71): 세그먼트 버튼 모양이지만 켜고 끄는 버튼 묶음이다.
 * 출석·결석은 그것 하나만, 지각·외출·조퇴는 여러 개를 함께 고를 수 있다.
 */
export function CodePicker({
  value,
  onChange,
}: {
  value: readonly CorrectionCode[];
  onChange: (value: CorrectionCode[]) => void;
}) {
  return (
    <div role="group" aria-label="요청 출결" className="flex w-full gap-0.5 rounded-md bg-muted p-0.5">
      {CORRECTION_CODES.map((o) => {
        const on = value.includes(o.value);
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(toggleCode(value, o.value))}
            className={cn(
              "flex h-8 flex-1 items-center justify-center rounded-sm border border-transparent px-3 text-body text-muted-foreground outline-none transition-colors",
              "hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring",
              on && "border-primary/50 bg-sidebar-accent text-body-strong text-sidebar-accent-foreground",
            )}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

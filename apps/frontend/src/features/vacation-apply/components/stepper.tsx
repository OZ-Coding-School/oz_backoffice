import { Check } from "lucide-react";

import { cn } from "@/lib/utils";

import { STEPS, type FormStep } from "../steps";

/**
 * 단계 표시 (Figma FV-1 `Step bar`, V19 ②). 데스크톱·태블릿은 단계 이름을 모두,
 * 휴대폰은 지금 단계의 이름만 보인다(나머지는 번호·체크).
 */
export function Stepper({ current }: { current: FormStep }) {
  const index = STEPS.findIndex((s) => s.value === current);
  return (
    <ol aria-label="신청 단계" className="flex items-center gap-1.5 md:gap-2">
      {STEPS.map((step, i) => {
        const done = i < index;
        const active = i === index;
        return (
          <li
            key={step.value}
            className="flex items-center gap-1.5 md:gap-2"
            aria-current={active ? "step" : undefined}
          >
            {i > 0 ? <span aria-hidden className="h-px w-3.5 bg-border md:w-8" /> : null}
            <span
              aria-hidden
              className={cn(
                "inline-flex size-5.5 items-center justify-center rounded-full text-caption-strong",
                done || active ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground",
              )}
            >
              {done ? <Check className="size-3" /> : i + 1}
            </span>
            <span
              className={cn(
                "whitespace-nowrap",
                active
                  ? "text-label text-foreground md:text-body-strong"
                  : "sr-only text-body-sm text-muted-foreground md:not-sr-only",
              )}
            >
              {step.label}
              {done ? <span className="sr-only"> (완료)</span> : null}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

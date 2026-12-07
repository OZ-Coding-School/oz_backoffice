import { Check } from "lucide-react";

import { cn } from "@/lib/utils";

/** 넓은 패널 위저드의 단계 표시 (봇 작업 F127 · 서버 템플릿 적용 F135) */
export function StepBar({ labels, index }: { labels: string[]; index: number }) {
  return (
    <ol
      aria-label="단계"
      className="grid border-b border-border bg-card px-4 pt-4 pb-3.5"
      style={{ gridTemplateColumns: `repeat(${labels.length}, minmax(0, 1fr))` }}
    >
      {labels.map((label, i) => {
        const done = i < index;
        const here = i === index;
        return (
          <li
            key={label}
            aria-current={here ? "step" : undefined}
            className="relative flex flex-col items-center gap-1.5 text-center"
          >
            {i > 0 ? (
              <span
                aria-hidden
                className={cn(
                  "absolute top-3.5 right-1/2 h-0.5 w-full -translate-y-1/2 rounded-full",
                  i <= index ? "bg-primary" : "bg-border",
                )}
              />
            ) : null}
            <span
              className={cn(
                "relative z-10 flex size-7 items-center justify-center rounded-full border-2 text-caption-strong transition-colors",
                done
                  ? "border-primary bg-primary text-primary-foreground"
                  : here
                    ? "border-primary bg-card text-primary-text ring-4 ring-primary/15"
                    : "border-border bg-card text-muted-foreground",
              )}
            >
              {done ? <Check aria-hidden className="size-3.5" /> : i + 1}
            </span>
            <span
              className={cn(
                "text-caption whitespace-nowrap",
                here ? "text-caption-strong text-primary-text" : done ? "text-foreground" : "text-muted-foreground",
              )}
            >
              {label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

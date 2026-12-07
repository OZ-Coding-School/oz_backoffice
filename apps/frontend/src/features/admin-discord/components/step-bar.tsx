import { Check } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * 넓은 패널 위저드의 단계 표시 (봇 작업 F127 · 서버 템플릿 적용 F135).
 * `onSelect`가 있으면 단계를 눌러 바로 간다 (서버 템플릿 수정 F137).
 */
export function StepBar({
  labels,
  index,
  onSelect,
}: {
  labels: string[];
  index: number;
  onSelect?: (index: number) => void;
}) {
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
            {onSelect ? (
              <button
                type="button"
                aria-label={`${label} 단계로`}
                onClick={() => onSelect(i)}
                className="relative z-10 flex flex-col items-center gap-1.5 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <Mark done={done} here={here} n={i + 1} />
                <Label done={done} here={here} label={label} />
              </button>
            ) : (
              <>
                <Mark done={done} here={here} n={i + 1} />
                <Label done={done} here={here} label={label} />
              </>
            )}
          </li>
        );
      })}
    </ol>
  );
}

function Mark({ done, here, n }: { done: boolean; here: boolean; n: number }) {
  return (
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
      {done ? <Check aria-hidden className="size-3.5" /> : n}
    </span>
  );
}

function Label({ done, here, label }: { done: boolean; here: boolean; label: string }) {
  return (
    <span
      className={cn(
        "text-caption whitespace-nowrap",
        here ? "text-caption-strong text-primary-text" : done ? "text-foreground" : "text-muted-foreground",
      )}
    >
      {label}
    </span>
  );
}

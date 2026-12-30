import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Check } from "lucide-react";

import { ErrorState } from "@/components/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { HelpTip } from "@/components/ui/help-tip";
import { Spinner } from "@/components/ui/spinner";
import { formatKst, formatKstDay } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { vacationRequestQuery } from "../api";
import { calendarDays, rangeLabel } from "../dates";

/**
 * 신청 완료 (Figma `신청 완료`, V19 ⑦). 가운데 한 줄: 완료 표시 · 요약 카드 · 앞으로의 진행 3단계 · [홈으로].
 */
export function DoneStep({ requestId }: { requestId: string }) {
  const request = useQuery(vacationRequestQuery(requestId));
  if (request.isPending) {
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    );
  }
  if (request.isError) return <ErrorState onRetry={() => void request.refetch()} />;
  const r = request.data;
  const steps = [
    {
      label: "신청 완료",
      caption: r.created_at ? `${formatKstDay(r.created_at)} ${formatKst(r.created_at, "HH:mm")}` : "",
    },
    { label: "운영진 확인", caption: "승인 또는 반려" },
    { label: "휴가 확정", caption: "차감 예정 → 사용" },
  ];

  return (
    <section className="mx-auto flex w-full max-w-100 flex-col items-center gap-6 py-6 text-center md:py-10">
      <span aria-hidden className="inline-flex size-18 items-center justify-center rounded-full bg-primary/10">
        <span className="inline-flex size-14 items-center justify-center rounded-full bg-primary/15">
          <span className="inline-flex size-10 items-center justify-center rounded-full bg-primary text-primary-foreground">
            <Check className="size-5" strokeWidth={3} />
          </span>
        </span>
      </span>
      <div className="flex flex-col gap-2">
        <h1 className="text-h1 text-foreground">휴가를 신청했어요</h1>
        <p className="text-body text-muted-foreground">운영진이 확인하고 승인하면 휴가가 확정돼요.</p>
      </div>

      <div className="flex w-full flex-col gap-3 rounded-2xl border border-border bg-card p-4 text-left shadow-sm">
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-col gap-1">
            <span className="text-caption text-muted-foreground">휴가 기간</span>
            <span className="flex flex-wrap items-center gap-2">
              <strong className="text-h3 text-foreground">{rangeLabel(r.start_date, r.end_date)}</strong>
              <span className="rounded-md bg-accent px-1.5 py-0.5 text-caption text-accent-foreground">
                {calendarDays(r.start_date, r.end_date)}일
              </span>
            </span>
          </div>
          <Badge variant="warning" className="shrink-0 gap-1.5">
            <span aria-hidden className="size-1.5 rounded-full bg-current" />
            승인 대기
          </Badge>
        </div>
        <div className="flex items-center justify-between border-t border-border pt-3">
          <span className="flex items-center gap-1 text-body-sm text-muted-foreground">
            차감 예정 휴가
            <HelpTip label="차감 예정 휴가">훈련일에 해당하는 날짜만 잔여 휴가가 차감되어요.</HelpTip>
          </span>
          <span className="text-body-strong text-foreground">{r.day_count}개</span>
        </div>
      </div>

      <div className="flex w-full flex-col gap-4 rounded-2xl bg-muted p-4 text-left">
        <h2 className="text-body-strong text-foreground">앞으로 이렇게 진행돼요</h2>
        <ol className="grid grid-cols-3">
          {steps.map((step, i) => (
            <li
              key={step.label}
              aria-current={i === 1 ? "step" : undefined}
              className="relative flex flex-col items-center gap-1.5 text-center"
            >
              {i > 0 ? (
                <span
                  aria-hidden
                  className={cn(
                    "absolute top-2.5 right-1/2 h-0.5 w-full -translate-y-1/2",
                    i === 1 ? "bg-primary" : "bg-border",
                  )}
                />
              ) : null}
              <span
                aria-hidden
                className={cn(
                  "relative inline-flex size-5 items-center justify-center rounded-full text-caption",
                  i === 0 && "bg-primary text-primary-foreground",
                  i === 1 && "border-2 border-primary bg-card",
                  i === 2 && "border border-border bg-card text-muted-foreground",
                )}
              >
                {i === 0 ? <Check className="size-3" strokeWidth={3} /> : null}
                {i === 1 ? <span className="size-1.5 rounded-full bg-primary" /> : null}
                {i === 2 ? "3" : null}
              </span>
              <span className={cn("text-label", i === 2 ? "text-muted-foreground" : "text-foreground")}>
                {step.label}
              </span>
              <span className="text-caption text-muted-foreground">{step.caption}</span>
            </li>
          ))}
        </ol>
      </div>

      <Button asChild className="w-full md:w-50">
        <Link to="/">홈으로</Link>
      </Button>
    </section>
  );
}

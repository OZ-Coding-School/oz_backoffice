import { useQuery } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, CircleMinus, History, RefreshCw } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { setupCheckQuery, type DayGuide } from "../api";
import { hoursLabel } from "../form";

/** 준비 상태 (T29): 저장된 설정 기준 점검 5가지. 열 때 한 번, [다시 점검] */
export function ReadinessCard({ cohortId }: { cohortId: string }) {
  const check = useQuery(setupCheckQuery(cohortId));
  const errors = check.data?.checks.filter((c) => c.state === "error").length ?? 0;
  return (
    <section
      aria-label="준비 상태"
      className="flex flex-col gap-3 rounded-2xl border border-border bg-card p-5 shadow-sm"
    >
      <div className="flex items-center gap-2">
        <h2 className="flex-1 text-h3 text-foreground">준비 상태</h2>
        {check.data ? (
          errors ? (
            <Badge variant="warning">{errors}건 확인 필요</Badge>
          ) : (
            <Badge variant="success">준비됨</Badge>
          )
        ) : null}
      </div>
      {check.isPending ? (
        <div className="flex justify-center py-4">
          <Spinner />
        </div>
      ) : check.isError ? (
        <p className="text-body-sm text-muted-foreground">점검하지 못했어요. 잠시 후 다시 점검해 주세요.</p>
      ) : (
        <ul className="flex flex-col gap-2.5">
          {check.data.checks.map((c) => {
            const Icon = c.state === "ok" ? CircleCheck : c.state === "error" ? CircleAlert : CircleMinus;
            return (
              <li key={c.key} className="flex items-start gap-2">
                <Icon
                  aria-hidden
                  className={cn(
                    "mt-0.5 size-4 shrink-0",
                    c.state === "ok"
                      ? "text-success-text"
                      : c.state === "error"
                        ? "text-destructive-text"
                        : "text-muted-foreground",
                  )}
                />
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="text-body-strong text-foreground">
                    {c.label}
                    <span className="sr-only">
                      {" "}
                      {c.state === "ok" ? "정상" : c.state === "error" ? "확인 필요" : "확인 안 함"}
                    </span>
                  </span>
                  <span className="text-caption text-muted-foreground">{c.detail}</span>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <div className="flex items-center gap-2 border-t border-border pt-3">
        <span className="flex-1 text-caption text-muted-foreground">
          {check.dataUpdatedAt ? `점검 ${formatKst(check.dataUpdatedAt, "M월 d일 HH:mm")}` : ""}
        </span>
        <Button variant="ghost" size="sm" onClick={() => void check.refetch()} disabled={check.isFetching}>
          <RefreshCw aria-hidden className={cn(check.isFetching && "animate-spin")} />
          다시 점검
        </Button>
      </div>
    </section>
  );
}

type Tone = "watch" | "class" | "ok" | "edge" | "rest";
const DOT: Record<Tone, string> = {
  watch: "bg-muted-foreground/60",
  class: "bg-primary",
  ok: "bg-success",
  edge: "bg-warning",
  rest: "bg-muted-foreground/60",
};

/** 하루 흐름 (T65): 이 설정으로 계산한 기준 시각을 시간 순서로. 고치는 중이면 미리 계산 값 */
export function DayFlowCard({
  guide,
  classDays,
  entry,
  exit,
  lunchStart,
  lunchEnd,
  breakLimit,
  stale,
}: {
  guide: DayGuide | undefined;
  classDays: string;
  entry: string;
  exit: string;
  lunchStart: string;
  lunchEnd: string;
  breakLimit: number;
  /** 미리 계산이 실패했거나 기다리는 중 */
  stale: boolean;
}) {
  // 시간 순서 (T81·T89·T91 ⑥): 전날 미퇴실 공유는 그날 맨 위
  const steps: [string, string, string, Tone][] = guide
    ? [
        [guide.no_checkout_share_time, "전날 미퇴실 공유", "Slack 공유 · 미퇴실 자동 결석 DM", "watch"],
        [entry, "수업 시작", "", "class"],
        [guide.qr_check_time, "QR 점검", "HRD 입실 QR이 없으면 DM", "watch"],
        [guide.entry_deadline_time, "정상 입실 마감", `${guide.late_entry_from_time}부터 지각 · 휴식 계산 시작`, "ok"],
        [guide.zep_check_time, "ZEP 점검", "ZEP 미입실·카메라 OFF면 DM", "watch"],
        [lunchStart, "점심", `~ ${lunchEnd} · 계산에서 빠짐`, "rest"],
        [guide.late_cutoff_time, "지각 처리 마감", "이후 입실은 결석", "edge"],
        [guide.normal_checkout_from_time, "정상 퇴실 시작", "종료 10분 전", "ok"],
        [exit, "수업 종료", "휴식 계산 끝 · 그날 안 퇴실 QR은 정상", "class"],
        [guide.end_summary_time, "종료 요약", "Slack 출결 특이사항 정리", "watch"],
      ]
    : [];
  return (
    <section
      aria-label="하루 흐름"
      className="flex flex-col gap-3 rounded-2xl border border-primary/20 bg-linear-to-br from-sidebar-accent to-card p-5 shadow-sm"
    >
      <div className="flex flex-col gap-0.5">
        <h2 className="text-h3 text-foreground">하루 흐름</h2>
        <p className="text-caption text-muted-foreground">{classDays} · 이 설정으로 계산한 기준 시각</p>
      </div>
      {guide ? (
        <ol aria-label="기준 시각" className={cn("flex flex-col transition-opacity", stale && "opacity-50")}>
          {steps.map(([time, label, note, tone], i) => (
            <li key={label} className="flex gap-2.5">
              <span className="w-11 shrink-0 text-body-strong text-foreground tabular-nums">{time}</span>
              <span aria-hidden className="flex w-3 flex-col items-center pt-1.5">
                <span className={cn("size-2.5 shrink-0 rounded-full", DOT[tone])} />
                {i < steps.length - 1 ? <span className="mt-1 w-0.5 flex-1 bg-border" /> : null}
              </span>
              <span className="flex min-w-0 flex-1 flex-col pb-2.5">
                <span className="text-body-sm text-foreground">{label}</span>
                {note ? <span className="text-caption text-muted-foreground">{note}</span> : null}
              </span>
            </li>
          ))}
        </ol>
      ) : (
        <div className="flex justify-center py-4">
          <Spinner />
        </div>
      )}
      <dl className="grid grid-cols-3 gap-2 rounded-xl border border-border bg-card px-3 py-2.5">
        {[
          ["1회 휴식", `${breakLimit}분`],
          ["1일 휴식", guide ? `${guide.daily_break_limit_minutes}분` : "-"],
          ["소정 훈련", guide ? hoursLabel(guide.training_minutes) : "-"],
        ].map(([k, v]) => (
          <div key={k} className="flex flex-col">
            <dt className="text-caption text-muted-foreground">{k}</dt>
            <dd className="text-body-strong text-foreground">{v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** 변경 이력 카드: 마지막 변경 + [보기] → 패널 */
export function ChangesCard({ updatedAt, onOpen }: { updatedAt: string | null | undefined; onOpen: () => void }) {
  return (
    <section
      aria-label="변경 이력"
      className="flex items-center gap-3 rounded-2xl border border-border bg-card px-5 py-3.5 shadow-sm"
    >
      <History aria-hidden className="size-4 text-muted-foreground" />
      <div className="flex min-w-0 flex-1 flex-col">
        <h2 className="text-body-strong text-foreground">변경 이력</h2>
        <span className="text-caption text-muted-foreground">
          {updatedAt ? `마지막 변경 ${formatKst(updatedAt, "M월 d일 HH:mm")}` : "아직 저장하지 않았어요"}
        </span>
      </div>
      <Button variant="ghost" size="sm" onClick={onOpen}>
        보기
      </Button>
    </section>
  );
}

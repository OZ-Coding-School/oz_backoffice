import { Textarea } from "@/components/ui/textarea";

import { REASON_MAX } from "../steps";

/** ③ 사유 입력 (Figma `신청하기 ③ 사유`, V19 ⑤). 비우면 서버가 '개인 사정으로 인한 휴가'로 적는다 */
export function ReasonStep({ reason, onChange }: { reason: string; onChange: (reason: string) => void }) {
  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-border bg-card p-4 shadow-sm md:p-6">
      <div className="flex flex-col gap-1">
        <h2 className="text-h3 text-foreground">
          <label htmlFor="vacation-reason">휴가 사유 (선택)</label>
        </h2>
        <p className="text-body text-muted-foreground md:hidden">
          휴가 사유를 적어 주세요. 비워 두어도 신청할 수 있어요.
        </p>
      </div>
      <Textarea
        id="vacation-reason"
        value={reason}
        maxLength={REASON_MAX}
        rows={5}
        aria-describedby="vacation-reason-help"
        onChange={(e) => onChange(e.target.value)}
      />
      <div className="flex items-start justify-between gap-3 text-caption text-muted-foreground">
        <p id="vacation-reason-help">
          <span className="hidden md:inline">비우면 휴가신청서에 &apos;개인 사정으로 인한 휴가&apos;로 적혀요.</span>
          <span className="md:hidden">비우면 &apos;개인 사정으로 인한 휴가&apos;로 적혀요.</span>
        </p>
        <span aria-live="polite" className="shrink-0 tabular-nums">
          {reason.length} / {REASON_MAX}
        </span>
      </div>
    </section>
  );
}

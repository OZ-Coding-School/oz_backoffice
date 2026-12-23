import { useId, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { hhmm } from "../live";
import { errorMessage } from "../labels";
import { useDecideWarning, type DayBreak, type WarningBody } from "../student-api";

const REASON_MAX = 1000;
/** 그달 경고가 이 수가 되면 외출 처리 대상 (T82·T88) */
const OUTING_WARNINGS = 2;
const KIND: Record<DayBreak["kind"], string> = { CAMERA_OFF: "카메라 OFF", ZEP_EXIT: "ZEP 퇴장" };

type Decision = NonNullable<DayBreak["warning_decision"]>;

const STATUS: Record<Decision, { label: string; variant: "violet" | "warning" | "secondary" }> = {
  PENDING: { label: "경고 결정 대기", variant: "violet" },
  WARNED: { label: "경고 처리", variant: "warning" },
  NO_SANCTION: { label: "제재 없음", variant: "secondary" },
};

/**
 * 1회 휴식 제한 초과 경고 결정 패널 (T93, R-3b T88): 제재 없음(사유 필수) · 경고 처리(사유 자동).
 * 그날 안에 한 번만 고를 수 있고, 결정했거나 지난 날·권한이 없으면 보기만 한다.
 */
export function WarningSheet({
  cohortId,
  studentId,
  studentName,
  brk,
  today,
  monthWarnings,
  canDecide,
  onClose,
}: {
  cohortId: string;
  studentId: string;
  studentName: string;
  brk: DayBreak | undefined;
  today: string;
  /** 오늘 기준 이번 달 경고 수 (결정 대기는 그날만 있으므로 이 달이다) */
  monthWarnings: number;
  canDecide: boolean;
  onClose: () => void;
}) {
  return (
    <Sheet open={!!brk?.warning_decision} onOpenChange={(next) => !next && onClose()}>
      <SheetContent aria-describedby={undefined} className="w-130">
        {brk?.warning_decision ? (
          <WarningBody
            key={brk.id}
            cohortId={cohortId}
            studentId={studentId}
            studentName={studentName}
            brk={brk}
            decision={brk.warning_decision}
            editable={
              canDecide && brk.warning_decision === "PENDING" && formatKst(brk.started_at, "yyyy-MM-dd") === today
            }
            monthWarnings={monthWarnings}
            onClose={onClose}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  );
}

function WarningBody({
  cohortId,
  studentId,
  studentName,
  brk,
  decision,
  editable,
  monthWarnings,
  onClose,
}: {
  cohortId: string;
  studentId: string;
  studentName: string;
  brk: DayBreak;
  decision: Decision;
  editable: boolean;
  monthWarnings: number;
  onClose: () => void;
}) {
  const status = STATUS[decision];
  const info = <InfoSection brk={brk} decision={decision} monthWarnings={monthWarnings} />;
  return (
    <>
      <PanelHead
        title="1회 휴식 제한 초과"
        badges={<Badge variant={status.variant}>{status.label}</Badge>}
        description={`${formatKst(brk.started_at, "M월 d일 (E) HH:mm")} · ${studentName}`}
        onClose={onClose}
      />
      {editable ? (
        <DecisionForm cohortId={cohortId} studentId={studentId} brk={brk} info={info} onDone={onClose} />
      ) : (
        <Scroll>
          {info}
          <PanelSection title="경고 결정">
            <PanelRow label="결정">{decision === "PENDING" ? "아직 고르지 않았어요" : status.label}</PanelRow>
            {brk.warning_reason ? (
              <PanelRow label="사유" top="text">
                <span className="font-normal whitespace-pre-line">{brk.warning_reason}</span>
              </PanelRow>
            ) : null}
            {brk.decided_at ? (
              <PanelRow label="결정한 사람">
                <span className="tabular-nums">
                  {brk.decided_by_name ?? "자동"} · {formatKst(brk.decided_at, "M/d HH:mm")}
                </span>
              </PanelRow>
            ) : null}
            <p className="text-caption text-muted-foreground">
              {decision === "PENDING"
                ? "그날 안에만 고를 수 있어요 · 고르지 않으면 자정에 자동으로 제재 없음이 돼요"
                : "한 번 고른 결정은 바꿀 수 없어요"}
            </p>
          </PanelSection>
        </Scroll>
      )}
    </>
  );
}

function Scroll({ children }: { children: ReactNode }) {
  return <div className="flex flex-1 flex-col gap-4 overflow-y-auto bg-muted/40 p-5">{children}</div>;
}

function InfoSection({ brk, decision, monthWarnings }: { brk: DayBreak; decision: Decision; monthWarnings: number }) {
  return (
    <PanelSection title="휴식">
      <PanelRow label="구분">{KIND[brk.kind]}</PanelRow>
      <PanelRow label="휴식 구간" help="휴식이 시작해서 끝난 시각과 길이예요. 점심·수업 외 시간은 빼요.">
        <span className="tabular-nums">
          {hhmm(brk.started_at)} ~ {brk.ended_at ? hhmm(brk.ended_at) : "진행 중"} · {brk.minutes}분
        </span>
      </PanelRow>
      <PanelRow label="1회 제한">
        <span className="tabular-nums">
          {brk.minutes - brk.over_minutes}분 · {brk.over_minutes}분 초과
        </span>
      </PanelRow>
      <PanelRow label="이번 달 경고" help="경고 처리한 1회 휴식 초과 수예요. 그달 2회부터 외출 처리 대상이에요.">
        <MonthWarnings decision={decision} brk={brk} monthWarnings={monthWarnings} />
      </PanelRow>
      <PanelRow label="수강생 DM">
        {brk.dm_sent_at ? `${formatKst(brk.dm_sent_at, "M/d HH:mm")} 1회 휴식 초과 보냄` : "보내지 않음"}
      </PanelRow>
    </PanelSection>
  );
}

function MonthWarnings({ decision, brk, monthWarnings }: { decision: Decision; brk: DayBreak; monthWarnings: number }) {
  if (decision === "WARNED")
    return (
      <span className="tabular-nums">
        {brk.monthly_warning_count ?? monthWarnings}회째 경고
        {(brk.monthly_warning_count ?? 0) >= OUTING_WARNINGS ? (
          <span className="ml-2 text-caption font-normal text-muted-foreground">외출 처리 대상</span>
        ) : null}
      </span>
    );
  const next = monthWarnings + 1;
  return (
    <span className="tabular-nums">
      {monthWarnings}회
      {decision === "PENDING" ? (
        <span className="ml-2 text-caption font-normal text-muted-foreground">
          경고 처리하면 {next}회{next >= OUTING_WARNINGS ? " → 외출 처리 대상" : ""}
        </span>
      ) : null}
    </span>
  );
}

function DecisionForm({
  cohortId,
  studentId,
  brk,
  info,
  onDone,
}: {
  cohortId: string;
  studentId: string;
  brk: DayBreak;
  info: ReactNode;
  onDone: () => void;
}) {
  const decide = useDecideWarning(cohortId, studentId);
  const [choice, setChoice] = useState<WarningBody["decision"] | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const reasonId = useId();
  const trimmed = reason.trim();
  const ready = choice === "WARNED" || (choice === "NO_SANCTION" && trimmed.length > 0);
  const submit = () => {
    if (!choice) return;
    if (choice === "NO_SANCTION" && !trimmed) {
      setError("제재 없음의 사유를 적어 주세요.");
      return;
    }
    decide.mutate(
      {
        breakId: brk.id,
        body: choice === "WARNED" ? { decision: "WARNED" } : { decision: "NO_SANCTION", reason: trimmed },
      },
      {
        onSuccess: (r) => {
          toast.success(
            r.decision === "WARNED"
              ? `경고 처리했어요 · 이번 달 ${r.monthly_warnings}회${r.outing_target ? " · 외출 처리 대상" : ""}`
              : "제재 없음으로 처리했어요",
          );
          onDone();
        },
        onError: (e) => setError(errorMessage(e instanceof ApiError ? e.code : undefined, "결정하지 못했어요.")),
      },
    );
  };
  return (
    <>
      <Scroll>
        {info}
        <PanelSection title="경고 결정">
          <div role="radiogroup" aria-label="경고 결정" className="flex flex-col gap-2">
            <Choice
              checked={choice === "NO_SANCTION"}
              onSelect={() => setChoice("NO_SANCTION")}
              title="제재 없음"
              description="경고 없이 끝내요"
            />
            {choice === "NO_SANCTION" ? (
              <div className="flex flex-col gap-1.5">
                <label htmlFor={reasonId} className="text-caption-strong text-muted-foreground">
                  사유 (필수)
                </label>
                <Textarea
                  id={reasonId}
                  value={reason}
                  maxLength={REASON_MAX}
                  aria-invalid={!!error && !trimmed}
                  placeholder="예: 화장실 다녀온 뒤 카메라를 늦게 켰다고 확인 (DM 답장)"
                  onChange={(e) => {
                    setReason(e.target.value);
                    setError(null);
                  }}
                  className="min-h-20"
                />
              </div>
            ) : null}
            <Choice
              checked={choice === "WARNED"}
              onSelect={() => setChoice("WARNED")}
              title="경고 처리"
              description="이번 달 경고 1회를 붙이고 수강생에게 DM을 보내요 · 사유는 자동으로 남겨요"
            />
          </div>
          <p className="text-caption text-muted-foreground">
            오늘 자정까지 한 번만 고를 수 있어요 · 고르지 않으면 자동으로 제재 없음
          </p>
          {error ? (
            <p role="alert" className="text-caption text-destructive-text">
              {error}
            </p>
          ) : null}
        </PanelSection>
      </Scroll>
      <div className="flex items-center gap-2 border-t border-border bg-card px-6 py-3">
        <span className="flex-1 text-caption text-muted-foreground">
          Slack 알림의 [제재 없음]·[경고 처리]도 함께 처리돼요
        </span>
        <Button variant="outline" onClick={onDone}>
          취소
        </Button>
        <Button disabled={!ready || decide.isPending} onClick={submit}>
          결정
        </Button>
      </div>
    </>
  );
}

function Choice({
  checked,
  onSelect,
  title,
  description,
}: {
  checked: boolean;
  onSelect: () => void;
  title: string;
  description: string;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={checked}
      onClick={onSelect}
      className={cn(
        "flex items-start gap-3 rounded-lg border px-4 py-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring",
        checked ? "border-primary bg-primary/8" : "border-border hover:bg-accent/50",
      )}
    >
      <span
        aria-hidden
        className={cn(
          "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border",
          checked ? "border-primary" : "border-input",
        )}
      >
        {checked ? <span className="size-2 rounded-full bg-primary" /> : null}
      </span>
      <span className="flex flex-col gap-0.5">
        <span className="text-body-strong text-foreground">{title}</span>
        <span className="text-caption text-muted-foreground">{description}</span>
      </span>
    </button>
  );
}

import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { errorMessage } from "../labels";
import { hhmm } from "../live";
import {
  CHECK_RESULT,
  CORRECTION_CODES,
  HISTORY_TYPE,
  checkActions,
  checkBadge,
  checkable,
  codeLabel,
} from "../student";
import {
  correctionQuery,
  dayHistoriesQuery,
  historyQuery,
  useCheckHistory,
  useCreateCorrection,
  type CheckAction,
  type CorrectionCode,
  type HistoryDetail,
  type StudentDay,
  type StudentMonth,
} from "../student-api";

type Choice = CheckAction | "CORRECTION";

/** 처리 이력 카드: 요청 출결(정정이면) · 처리 상태 | 일시, 사유·담당자 */
function ProcessCard({ p, code }: { p: HistoryDetail["process"][number]; code: string | null }) {
  return (
    <li className="flex flex-col gap-2.5 rounded-lg border border-border bg-card px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-body-strong text-foreground">{processLabel(p, code)}</span>
        {p.warning ? <Badge variant="warning">경고 1회</Badge> : null}
        <span className="ml-auto text-caption text-muted-foreground tabular-nums">
          {formatKst(p.at, "yyyy.M.d HH:mm")}
        </span>
      </div>
      <dl className="grid grid-cols-[48px_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-body-sm">
        <dt className="text-muted-foreground">사유</dt>
        <dd className="whitespace-pre-line text-foreground">{p.memo ?? "—"}</dd>
        <dt className="text-muted-foreground">담당자</dt>
        <dd className="text-foreground">{p.actor_name ?? "알 수 없음"}</dd>
      </dl>
    </li>
  );
}

/** 처리 이력 한 줄의 이름: 처리 결과, 출결 정정 완료·수정 */
function processLabel(p: HistoryDetail["process"][number], code: string | null): string {
  // 출결 정정은 요청 출결과 함께 한 구문으로: '결석 처리 완료' · '결석 처리 수정'
  if (p.kind === "CORRECTION_CREATE") return code ? `${codeLabel(code)} 처리 완료` : "출결 정정 완료";
  if (p.kind === "CORRECTION_UPDATE") return code ? `${codeLabel(code)} 처리 수정` : "출결 정정 수정";
  return p.result ? CHECK_RESULT[p.result] : "처리";
}

/** 히스토리 처리 패널 (T70): 조치 없음 · 휴식으로 처리(+ 경고 1회) · 경고 취소 · 출결 정정 완료 */
export function HistorySheet({
  cohortId,
  studentId,
  studentName,
  historyId,
  day,
  viewer,
  onClose,
}: {
  cohortId: string;
  studentId: string;
  studentName: string;
  historyId: string | undefined;
  day: StudentDay | undefined;
  viewer: StudentMonth["viewer"];
  onClose: () => void;
}) {
  return (
    <Sheet open={!!historyId} onOpenChange={(next) => !next && onClose()}>
      <SheetContent aria-describedby={undefined} className="w-130">
        {historyId ? (
          <HistoryBody
            key={historyId}
            cohortId={cohortId}
            studentId={studentId}
            studentName={studentName}
            historyId={historyId}
            day={day}
            viewer={viewer}
            onClose={onClose}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  );
}

function HistoryBody({
  cohortId,
  studentId,
  studentName,
  historyId,
  day,
  viewer,
  onClose,
}: {
  cohortId: string;
  studentId: string;
  studentName: string;
  historyId: string;
  day: StudentDay | undefined;
  viewer: StudentMonth["viewer"];
  onClose: () => void;
}) {
  const query = useQuery(historyQuery(cohortId, historyId));
  if (query.isPending)
    return (
      <>
        <PanelHead title="히스토리" description={studentName} onClose={onClose} />
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      </>
    );
  if (query.isError)
    return (
      <>
        <PanelHead title="히스토리" description={studentName} onClose={onClose} />
        <ErrorState onRetry={() => void query.refetch()} />
      </>
    );
  return (
    <HistoryForm cohortId={cohortId} studentId={studentId} h={query.data} day={day} viewer={viewer} onClose={onClose} />
  );
}

function initialChoice(h: HistoryDetail, options: Choice[]): Choice | null {
  const fromResult: Partial<Record<NonNullable<HistoryDetail["check_result"]>, Choice>> = {
    NO_CORRECTION: "NO_ACTION",
    BREAK_TREATED: "BREAK",
    WARNING_CANCELED: "CANCEL_WARNING",
  };
  const current = h.check_result ? fromResult[h.check_result] : undefined;
  return current && options.includes(current) ? current : null;
}

function HistoryForm({
  cohortId,
  studentId,
  h,
  day,
  viewer,
  onClose,
}: {
  cohortId: string;
  studentId: string;
  h: HistoryDetail;
  day: StudentDay | undefined;
  viewer: StudentMonth["viewer"];
  onClose: () => void;
}) {
  const canProcess = checkable(h) && (viewer.can_check || viewer.can_correct);
  const options: Choice[] = [
    ...(viewer.can_check ? checkActions(h) : []),
    ...(viewer.can_correct ? (["CORRECTION"] as const) : []),
  ];
  const [choice, setChoice] = useState<Choice | null>(() => initialChoice(h, options));
  const [warning, setWarning] = useState(h.check_result === "BREAK_TREATED" && (h.interval?.over_limit_seq ?? 0) > 0);
  const [memo, setMemo] = useState("");
  const [code, setCode] = useState<CorrectionCode>("01");
  const [entry, setEntry] = useState("");
  const [exit, setExit] = useState("");
  const [evidence, setEvidence] = useState<string[]>([h.id]);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const check = useCheckHistory(cohortId, studentId);
  const correct = useCreateCorrection(cohortId, studentId);
  const pending = check.isPending || correct.isPending;
  const badge = checkBadge(h);
  // 출결 정정 이력에는 요청 출결(지각·외출·조퇴·결석 …)을 함께 보여 준다
  const correction = useQuery({
    ...correctionQuery(cohortId, h.correction_id ?? ""),
    enabled: !!h.correction_id,
  });

  const timeOk = (v: string) => v === "" || /^([01]\d|2[0-3]):[0-5]\d$/.test(v);
  const minute = (v: string) => (v ? Number(v.slice(0, 2)) * 60 + Number(v.slice(3)) : null);

  const submit = () => {
    setError(null);
    if (!choice) return setError("처리를 골라 주세요.");
    if (!memo.trim()) return setError("사유를 적어 주세요.");
    const onError = (e: unknown) =>
      setError(
        errorMessage(e instanceof ApiError ? e.code : undefined, "처리하지 못했어요. 잠시 후 다시 시도해 주세요."),
      );
    if (choice === "CORRECTION") {
      if (!timeOk(entry) || !timeOk(exit)) return setError("요청 시각은 HH:MM으로 적어 주세요.");
      correct.mutate(
        {
          history_ids: evidence,
          requested_code: code,
          requested_entry_minute: minute(entry),
          requested_exit_minute: minute(exit),
          reason: memo.trim(),
          memo: note.trim() || null,
        },
        {
          onSuccess: () => {
            toast.success("출결 정정 기록을 남겼어요");
            onClose();
          },
          onError,
        },
      );
      return;
    }
    check.mutate(
      { historyId: h.id, action: choice, warning: choice === "BREAK" && warning, memo: memo.trim() },
      {
        onSuccess: () => {
          toast.success("처리했어요");
          onClose();
        },
        onError,
      },
    );
  };

  return (
    <>
      <PanelHead
        title={HISTORY_TYPE[h.type]}
        badges={badge ? <Badge variant={badge.variant}>{badge.label}</Badge> : null}
        description={`${formatKst(h.occurred_at, "M월 d일 · HH:mm")} · ${h.student_name}`}
        onClose={onClose}
      />
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto bg-muted/40 p-5">
        <PanelSection title="히스토리">
          <HistoryRows h={h} day={day} choice={choice} />
        </PanelSection>
        {canProcess && options.length ? (
          <PanelSection title="처리">
            <div role="radiogroup" aria-label="처리" className="flex flex-col gap-2">
              {options.map((o) => (
                <OptionCard key={o} value={o} h={h} selected={choice === o} onSelect={() => setChoice(o)}>
                  {choice === o && o !== "CORRECTION" ? (
                    <div className="flex flex-col gap-3 rounded-md bg-muted/60 p-3">
                      {o === "BREAK" ? (
                        <PanelRow label="경고 1회" help="이번 달 휴식 경고에 한 번 더해요.">
                          <Switch checked={warning} onCheckedChange={setWarning} aria-label="경고 1회" />
                        </PanelRow>
                      ) : null}
                      <ReasonField value={memo} onChange={setMemo} />
                    </div>
                  ) : null}
                  {o === "CORRECTION" && choice === "CORRECTION" ? (
                    <CorrectionFields
                      cohortId={cohortId}
                      studentId={studentId}
                      h={h}
                      code={code}
                      setCode={setCode}
                      entry={entry}
                      setEntry={setEntry}
                      exit={exit}
                      setExit={setExit}
                      evidence={evidence}
                      setEvidence={setEvidence}
                      note={note}
                      setNote={setNote}
                      reason={<ReasonField value={memo} onChange={setMemo} />}
                    />
                  ) : null}
                </OptionCard>
              ))}
            </div>
            {error ? (
              <p role="alert" className="text-caption text-destructive-text">
                {error}
              </p>
            ) : null}
          </PanelSection>
        ) : null}
        <PanelSection title="처리 이력">
          {h.process.length ? (
            <ol aria-label="처리 이력" className="flex flex-col gap-2">
              {h.process.map((p, i) => (
                <ProcessCard key={i} p={p} code={correction.data?.requested_code ?? null} />
              ))}
            </ol>
          ) : (
            <p className="text-body-sm text-muted-foreground">아직 처리하지 않았어요.</p>
          )}
        </PanelSection>
      </div>
      {canProcess && options.length ? (
        <div className="flex items-center gap-2 border-t border-border bg-card px-5 py-3">
          <span className="flex-1 text-caption text-muted-foreground">
            {choice === "CORRECTION" ? "수강생에게 출결 정정 DM이 가요" : ""}
          </span>
          <Button variant="outline" onClick={onClose} disabled={pending}>
            취소
          </Button>
          <Button onClick={submit} disabled={pending}>
            {choice === "CORRECTION" ? "출결 정정 남기기" : "처리하기"}
          </Button>
        </div>
      ) : null}
    </>
  );
}

function intervalLabel(h: HistoryDetail): string | null {
  const i = h.interval;
  if (!i) return null;
  return i.kind === "ZEP_EXIT" ? "ZEP 퇴실 구간" : "카메라 OFF";
}

function HistoryRows({ h, day, choice }: { h: HistoryDetail; day: StudentDay | undefined; choice: Choice | null }) {
  const i = h.interval;
  const label = intervalLabel(h);
  const addBreak = choice === "BREAK" && i && !i.counted_as_break ? i.minutes : 0;
  const after = day ? day.break_minutes + addBreak : null;
  return (
    <>
      <PanelRow label="유형">{HISTORY_TYPE[h.type]}</PanelRow>
      <PanelRow label="시각">{formatKst(h.occurred_at, "yyyy.M.d HH:mm")}</PanelRow>
      {i && label ? (
        <PanelRow label={label}>
          <span className="tabular-nums">
            {hhmm(i.started_at)}~{i.ended_at ? hhmm(i.ended_at) : "진행 중"} · {i.minutes}분
          </span>
          {i.over_limit_seq ? (
            <Badge variant="warning" className="ml-2">
              이달 {i.over_limit_seq}번째 초과
            </Badge>
          ) : null}
          {i.warning_canceled ? (
            <Badge variant="secondary" className="ml-1">
              경고 취소
            </Badge>
          ) : null}
        </PanelRow>
      ) : null}
      {day ? (
        <PanelRow label="오늘 휴식" help="그날 수업 시간 안 휴식 합계예요." top="text">
          <span className="flex flex-col gap-0.5">
            <span className="tabular-nums">
              {day.break_minutes}분 / {day.break_limit_minutes}분 · {day.break_count}회
            </span>
            {addBreak && after !== null ? (
              <span
                className={cn(
                  "text-caption font-normal",
                  after > day.break_limit_minutes ? "text-destructive-text" : "text-muted-foreground",
                )}
              >
                휴식으로 처리하면 {after}분{after > day.break_limit_minutes ? " → 하루 휴식 초과" : ""}
              </span>
            ) : null}
          </span>
        </PanelRow>
      ) : null}
      {h.message_text ? (
        <PanelRow label="내용" top="text">
          <span className="text-body-sm font-normal whitespace-pre-line">{h.message_text}</span>
        </PanelRow>
      ) : null}
    </>
  );
}

const OPTION_TEXT: Record<Choice, { title: string; description: (h: HistoryDetail) => string }> = {
  NO_ACTION: {
    title: "조치 없음",
    description: (h) => (h.type === "BREAK_OVER_LIMIT" ? "경고는 그대로 둬요" : "확인만 하고 끝내요"),
  },
  BREAK: { title: "휴식으로 처리", description: () => "ZEP 퇴실 구간을 휴식에 넣고 하루 휴식 총량을 다시 봐요" },
  CANCEL_WARNING: { title: "경고 취소", description: () => "이 건으로 받은 휴식 경고 1회를 없애요" },
  CORRECTION: { title: "출결 정정 완료", description: () => "출결 정정 기록을 남겨요 · 과정 운영매니저만" },
};

function OptionCard({
  value,
  h,
  selected,
  onSelect,
  children,
}: {
  value: Choice;
  h: HistoryDetail;
  selected: boolean;
  onSelect: () => void;
  children?: ReactNode;
}) {
  const text = OPTION_TEXT[value];
  return (
    <div
      className={cn(
        "flex flex-col gap-3 rounded-lg border p-3 transition-colors",
        selected ? "border-primary bg-sidebar-accent/60" : "border-border",
      )}
    >
      <button
        type="button"
        role="radio"
        aria-checked={selected}
        onClick={onSelect}
        className="flex items-start gap-3 rounded text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <span
          aria-hidden
          className={cn(
            "mt-0.5 inline-flex size-4 shrink-0 items-center justify-center rounded-full border",
            selected ? "border-primary" : "border-input",
          )}
        >
          {selected ? <span className="size-2 rounded-full bg-primary" /> : null}
        </span>
        <span className="flex flex-col gap-0.5">
          <span className="text-body-strong text-foreground">{text.title}</span>
          <span className="text-caption text-muted-foreground">{text.description(h)}</span>
        </span>
      </button>
      {children}
    </div>
  );
}

function CorrectionFields({
  cohortId,
  studentId,
  h,
  code,
  setCode,
  entry,
  setEntry,
  exit,
  setExit,
  evidence,
  setEvidence,
  note,
  setNote,
  reason,
}: {
  cohortId: string;
  studentId: string;
  h: HistoryDetail;
  code: CorrectionCode;
  setCode: (v: CorrectionCode) => void;
  entry: string;
  setEntry: (v: string) => void;
  exit: string;
  setExit: (v: string) => void;
  evidence: string[];
  setEvidence: (v: string[]) => void;
  note: string;
  setNote: (v: string) => void;
  /** 사유 입력 (수강생 DM에 들어감) */
  reason: ReactNode;
}) {
  const day = useQuery(dayHistoriesQuery(cohortId, studentId, h.attend_date));
  // 근거로 더할 수 있는 히스토리: 같은 날 확인 대기 (정정 근거·조기 퇴실로 이어진 것은 빼요)
  const candidates = (day.data ?? []).filter((x) => x.id === h.id || (x.check_status === "PENDING" && x.needs_check));
  const toggle = (id: string) =>
    setEvidence(evidence.includes(id) ? evidence.filter((x) => x !== id) : [...evidence, id]);
  return (
    <div className="flex flex-col gap-3 rounded-md bg-muted/60 p-3">
      <PanelRow label="요청 출결">
        <Segmented label="요청 출결" value={code} onChange={setCode} options={CORRECTION_CODES} />
      </PanelRow>
      <PanelRow label="요청 시각" help="HRD-Net에 고칠 입실·퇴실 시각이에요. 비우면 시각은 그대로 둬요.">
        <span className="flex items-center gap-2">
          <Input
            aria-label="요청 입실 시각"
            placeholder="입실 HH:MM"
            inputMode="numeric"
            maxLength={5}
            value={entry}
            onChange={(e) => setEntry(e.target.value)}
            className="w-28 text-center tabular-nums"
          />
          <span className="text-muted-foreground">~</span>
          <Input
            aria-label="요청 퇴실 시각"
            placeholder="퇴실 HH:MM"
            inputMode="numeric"
            maxLength={5}
            value={exit}
            onChange={(e) => setExit(e.target.value)}
            className="w-28 text-center tabular-nums"
          />
        </span>
      </PanelRow>
      <PanelRow label="근거 히스토리" help="같은 날 확인을 기다리는 히스토리를 함께 근거로 고를 수 있어요." top="text">
        <span role="group" aria-label="근거 히스토리" className="flex flex-wrap gap-1.5">
          {candidates.map((x) => {
            const on = evidence.includes(x.id);
            return (
              <button
                key={x.id}
                type="button"
                aria-pressed={on}
                disabled={x.id === h.id}
                onClick={() => toggle(x.id)}
                className={cn(
                  "rounded-full border px-2.5 py-0.5 text-caption outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-default",
                  on ? "border-primary bg-primary/15 text-primary-text" : "border-border text-muted-foreground",
                )}
              >
                {HISTORY_TYPE[x.type]} {hhmm(x.occurred_at)}
              </button>
            );
          })}
        </span>
      </PanelRow>
      {reason}
      <PanelRow label="메모 (선택)" help="운영진만 보는 메모예요. 수강생 DM에는 들어가지 않아요." top>
        <Textarea
          aria-label="운영진 메모"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          maxLength={1000}
          rows={2}
          placeholder="운영진끼리 남길 말"
        />
      </PanelRow>
    </div>
  );
}

/** 처리 사유: 고른 처리 카드 안에 둔다. 수강생 DM의 '검토 사유'·'정정 사유' 등으로 들어간다 */
function ReasonField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <PanelRow label="사유 (필수)" help="수강생에게 가는 DM에 이 사유가 그대로 들어가요." top>
      <Textarea
        aria-label="사유"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        maxLength={1000}
        rows={3}
        placeholder="이렇게 처리하는 이유를 적어 주세요"
      />
    </PanelRow>
  );
}

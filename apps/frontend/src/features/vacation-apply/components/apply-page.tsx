import { useQuery } from "@tanstack/react-query";
import { Navigate, useNavigate } from "@tanstack/react-router";
import { TreePalm } from "lucide-react";
import { useEffect, useState } from "react";

import { ApiError } from "@/api/errors";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { activeCohort, enrollmentsQuery } from "@/features/member/api";

import { useCheckVacation, useSubmitVacation, vacationSummaryQuery } from "../api";
import { calendarDays, chargedDays } from "../dates";
import { dataUrlToBlob } from "../signature";
import { useVacationDraft } from "../draft";
import { vacationErrorMessage, VACATION_FALLBACK_MESSAGE } from "../messages";
import { STEPS, type FormStep, type VacationStep } from "../steps";
import { BalanceRows } from "./balance-rows";
import { ConfirmStep } from "./confirm-step";
import { DatesStep } from "./dates-step";
import { DoneStep } from "./done-step";
import { KindStep } from "./kind-step";
import { ReasonStep } from "./reason-step";
import { SelectedCard } from "./selected-card";
import { Stepper } from "./stepper";

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? vacationErrorMessage(error.code, error.message) : VACATION_FALLBACK_MESSAGE;
}

/**
 * 출결 › 신청하기 (Figma `FV-1 수강생 휴가 신청`, V19). 주소 `/attendance/apply?step=`, 완료는 `step=done&id=`.
 * 종류 선택 → 날짜 선택 → 사유 입력 → 확인 및 서명. 수강 중인 기수에서만 신청한다.
 */
export function VacationApplyPage({
  userId,
  step,
  requestId,
}: {
  userId: string;
  step: VacationStep;
  requestId?: string;
}) {
  if (step === "done") {
    return requestId ? <DoneStep requestId={requestId} /> : <Navigate to="/attendance/apply" replace />;
  }
  return <ApplyForm userId={userId} step={step} />;
}

function ApplyForm({ userId, step }: { userId: string; step: FormStep }) {
  const navigate = useNavigate();
  const enrollments = useQuery(enrollmentsQuery);
  const cohort = enrollments.data ? activeCohort(enrollments.data) : null;
  const enrolled = !!cohort && !cohort.readOnly;
  const cohortId = enrolled ? cohort.enrollment.cohort_id : "";
  const summary = useQuery({ ...vacationSummaryQuery(cohortId), enabled: !!cohortId });
  const draft = useVacationDraft();
  const ensureOwner = useVacationDraft((s) => s.ensureOwner);
  const update = useVacationDraft((s) => s.update);
  const sign = useVacationDraft((s) => s.sign);
  const reset = useVacationDraft((s) => s.reset);
  const check = useCheckVacation();
  const submit = useSubmitVacation();
  const [failure, setFailure] = useState<{ step: FormStep; message: string } | null>(null);
  // 오류는 그 단계에서만 보인다
  const error = failure?.step === step ? failure.message : null;
  const setError = (message: string | null) => setFailure(message ? { step, message } : null);

  // 다른 사용자·기수의 임시 값은 버린다
  useEffect(() => {
    if (cohortId) ensureOwner(`${userId}:${cohortId}`);
  }, [cohortId, userId, ensureOwner]);

  const go = (to: FormStep) => void navigate({ to: "/attendance/apply", search: to === "kind" ? {} : { step: to } });

  if (enrollments.isPending || (enrolled && summary.isPending)) {
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    );
  }
  if (enrollments.isError) return <ErrorState onRetry={() => void enrollments.refetch()} />;
  if (!enrolled) {
    return (
      <EmptyState
        icon={TreePalm}
        title="휴가를 신청할 수 없어요"
        description="수강 중인 기수에서만 휴가를 신청할 수 있어요."
      />
    );
  }
  if (summary.isError || !summary.data) return <ErrorState onRetry={() => void summary.refetch()} />;
  const data = summary.data;

  // 앞 단계 값이 없으면 그 단계로 돌려보낸다
  const missing: FormStep | null =
    step !== "kind" && !draft.kind ? "kind" : (step === "reason" || step === "confirm") && !draft.end ? "dates" : null;
  if (missing) return <Navigate to="/attendance/apply" search={missing === "kind" ? {} : { step: missing }} replace />;

  const start = draft.start;
  const end = draft.end;
  const index = STEPS.findIndex((s) => s.value === step);
  const prev = STEPS[index - 1]?.value;
  const nextStep = STEPS[index + 1]?.value;
  const charged = start && end ? chargedDays(data, start, end) : null;
  const days = start && end ? calendarDays(start, end) : null;

  const next = async () => {
    setError(null);
    if (step === "dates") {
      if (!start || !end) return;
      try {
        await check.mutateAsync({ cohortId, start, end });
      } catch (e) {
        setError(errorMessage(e));
        return;
      }
    }
    if (nextStep) go(nextStep);
  };

  const apply = async () => {
    if (!start || !end || !draft.signature) return;
    setError(null);
    try {
      const created = await submit.mutateAsync({
        cohortId,
        start,
        end,
        reason: draft.reason.trim(),
        signature: dataUrlToBlob(draft.signature),
      });
      // 완료 화면으로 먼저 옮긴 뒤 임시 값을 지운다 (먼저 지우면 '앞 단계 값 없음'으로 첫 단계로 돌아간다)
      await navigate({ to: "/attendance/apply", search: { step: "done", id: created.id }, replace: true });
      reset();
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const alert = error ? <Alert variant="error" title={error} /> : null;
  const selected = <SelectedCard start={start} end={end} calendarDays={days} charged={charged} />;
  const side =
    step === "kind" ? (
      <section className="hidden flex-col gap-4 rounded-2xl border border-border bg-card p-6 shadow-sm lg:flex">
        <h2 className="text-h3 text-foreground">휴가 현황</h2>
        <BalanceRows summary={data} />
      </section>
    ) : (
      selected
    );

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-h1 text-foreground">신청하기</h1>
        <p className="text-body text-muted-foreground">휴가 신청</p>
      </div>
      <Stepper current={step} />
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_20rem] lg:gap-6">
        <div className="flex min-w-0 flex-col gap-4">
          {step === "kind" ? (
            <KindStep
              summary={data}
              selected={draft.kind === "VACATION"}
              onSelect={() => update({ kind: "VACATION" })}
            />
          ) : step === "dates" ? (
            <DatesStep
              summary={data}
              start={start}
              end={end}
              onChange={(range) => {
                setError(null);
                update(range);
              }}
              error={alert}
            />
          ) : step === "reason" ? (
            <ReasonStep reason={draft.reason} onChange={(reason) => update({ reason })} />
          ) : start && end ? (
            <ConfirmStep
              cohortId={cohortId}
              start={start}
              end={end}
              dayCount={charged ?? 0}
              reason={draft.reason}
              signature={draft.signature}
              onSign={sign}
              error={alert}
            />
          ) : null}
        </div>
        <div className={step === "kind" ? "hidden lg:block" : ""}>{side}</div>
      </div>
      <div className="flex items-center gap-3">
        {prev ? (
          <Button variant="outline" onClick={() => go(prev)}>
            이전
          </Button>
        ) : null}
        <div className="flex-1" />
        {step === "confirm" ? (
          <Button disabled={!draft.signature || submit.isPending} onClick={() => void apply()}>
            신청하기
          </Button>
        ) : (
          <Button
            disabled={(step === "kind" && !draft.kind) || (step === "dates" && (!end || check.isPending))}
            onClick={() => void next()}
          >
            다음
          </Button>
        )}
      </div>
    </div>
  );
}

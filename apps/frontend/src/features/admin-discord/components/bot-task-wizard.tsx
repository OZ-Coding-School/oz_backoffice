import { useQuery } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import { Check } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { PanelHead } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { DiscardDialog } from "@/features/admin-org/components/shared";
import { errorText } from "@/features/admin-org/text";
import { cn } from "@/lib/utils";

import { KIND_LABELS, taskKind, useCreateTask, useUpdateTask, type BotTaskDetail } from "../bot-tasks";
import {
  createBody,
  draftOf,
  emptyDraft,
  stepProblems,
  stepsOf,
  STEP_LABELS,
  updateBody,
  type TaskDraft,
  type WizardStep,
} from "../task-draft";
import { guildsQuery } from "../api";
import { ContentStep, KindStep, ReviewStep, ScheduleStep, TargetsStep } from "./bot-task-wizard-steps";

const taskOf = (search: object) => ("task" in search ? search.task : undefined);

/**
 * 봇 작업 등록·수정 위저드 (FD-4b·F127): 넓은 패널 안 단계 `?step=`.
 * 등록은 종류 → 일정 → 내용 → 대상 → 확인, 수정은 종류를 뺀 단계(대상은 반복 메시지의 기수 단계만, 기수는 FD-4c).
 * 입력은 패널을 닫기 전까지 화면에만 둔다. 주소로 앞 단계를 건너뛰어 들어오면 처음 안 끝낸 단계를 보인다.
 */
export function BotTaskWizard({
  task,
  step,
  onStep,
  onDone,
}: {
  task?: BotTaskDetail;
  step: WizardStep | undefined;
  onStep: (step: WizardStep) => void;
  /** 닫기 · 저장 후 (등록이면 만든 작업 ID) */
  onDone: (id?: number) => void;
}) {
  const editing = !!task;
  const [now] = useState(() => Date.now());
  const [draft, setDraft] = useState<TaskDraft>(() => (task ? draftOf(task, now) : emptyDraft(now)));
  const [initial] = useState(() => JSON.stringify(draft));
  const [touched, setTouched] = useState<WizardStep | null>(null);
  const [error, setError] = useState<string | null>(null);
  const create = useCreateTask();
  const update = useUpdateTask(task?.id ?? 0);
  const pending = create.isPending || update.isPending;
  useQuery({ ...guildsQuery, enabled: draft.kind === "ALUMNI" });

  const steps = stepsOf(draft, editing);
  // 앞 단계를 끝내지 않았으면 그 단계부터
  const firstOpen = steps.find((s) => s !== "review" && stepProblems(s, draft, now, task).length > 0);
  const asked = step && steps.includes(step) ? step : steps[0];
  const current =
    firstOpen && asked && steps.indexOf(firstOpen) < steps.indexOf(asked) ? firstOpen : (asked ?? "review");
  const index = steps.indexOf(current);

  const dirty = JSON.stringify(draft) !== initial;
  // 저장한 뒤 패널을 닫을 때는 묻지 않는다
  const saved = useRef(false);
  const blocker = useBlocker({
    // 단계 이동(같은 패널의 ?step=)은 막지 않는다
    shouldBlockFn: ({ current: from, next }) =>
      dirty &&
      !pending &&
      !saved.current &&
      (next.pathname !== from.pathname || taskOf(next.search) !== taskOf(from.search)),
    enableBeforeUnload: () => dirty && !saved.current,
    withResolver: true,
  });

  const change = (patch: Partial<TaskDraft>) => {
    setError(null);
    setDraft((d) => ({ ...d, ...patch }));
  };
  const problems = touched === current ? stepProblems(current, draft, now, task) : [];

  const next = () => {
    const found = stepProblems(current, draft, now, task);
    if (found.length) {
      setTouched(current);
      return;
    }
    setTouched(null);
    const following = steps[index + 1];
    if (following) onStep(following);
  };

  const submit = async () => {
    setError(null);
    try {
      if (task) {
        await update.mutateAsync(updateBody(draft, task));
        saved.current = true;
        toast.success(`${draft.name.trim()} 작업을 저장했어요`);
        onDone(task.id);
      } else {
        const created = await create.mutateAsync(createBody(draft));
        saved.current = true;
        toast.success(
          draft.sendNow ? `${created.name} 작업을 등록하고 즉시 발송했어요` : `${created.name} 작업을 등록했어요`,
        );
        onDone(created.id);
      }
    } catch (e) {
      setError(errorText(e));
    }
  };

  const title = task ? `${task.name} 수정` : "봇 작업 등록";
  const kindLabel = draft.kind ? KIND_LABELS[draft.kind] : null;
  return (
    <>
      <PanelHead
        title={title}
        description={
          task ? `봇 작업 · ${KIND_LABELS[taskKind(task)]}` : kindLabel ? `봇 작업 · ${kindLabel}` : "종류부터 골라요"
        }
        onClose={() => onDone(task?.id)}
      />
      <ol
        aria-label="단계"
        className="grid border-b border-border bg-card px-4 pt-4 pb-3.5"
        style={{ gridTemplateColumns: `repeat(${steps.length}, minmax(0, 1fr))` }}
      >
        {steps.map((s, i) => {
          const done = i < index;
          const here = i === index;
          return (
            <li
              key={s}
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
                {STEP_LABELS[s]}
              </span>
            </li>
          );
        })}
      </ol>
      <form
        aria-label={title}
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          if (current === "review") void submit();
          else next();
        }}
        className="flex min-h-0 flex-1 flex-col"
      >
        <div className="flex flex-1 flex-col gap-4 overflow-y-auto bg-muted/30 p-6">
          {current === "kind" ? <KindStep draft={draft} onChange={change} /> : null}
          {current === "schedule" ? (
            <ScheduleStep draft={draft} onChange={change} now={now} editing={editing} task={task} />
          ) : null}
          {current === "content" ? <ContentStep draft={draft} onChange={change} editing={editing} /> : null}
          {current === "targets" ? <TargetsStep draft={draft} onChange={change} editing={editing} /> : null}
          {current === "review" ? (
            <ReviewStep draft={draft} onChange={change} editing={editing} onEdit={onStep} task={task} now={now} />
          ) : null}
          {problems.length ? (
            <Alert
              variant="error"
              title={problems[0] ?? ""}
              {...(problems.length > 1 ? { description: problems.slice(1).join(" ") } : {})}
            />
          ) : null}
          {error ? <Alert variant="error" title={error} /> : null}
        </div>
        <div className="flex items-center gap-2 border-t border-border bg-card px-6 py-3">
          <Button type="button" variant="ghost" onClick={() => onDone(task?.id)}>
            취소
          </Button>
          <div className="flex-1" />
          {index > 0 ? (
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                setTouched(null);
                const prev = steps[index - 1];
                if (prev) onStep(prev);
              }}
            >
              이전
            </Button>
          ) : null}
          {current === "review" ? (
            <Button type="submit" disabled={pending || (editing && !dirty)}>
              {editing ? "저장" : draft.sendNow ? "등록하고 즉시 발송" : "등록"}
            </Button>
          ) : (
            <Button type="submit">다음 · {STEP_LABELS[steps[index + 1] ?? "review"]}</Button>
          )}
        </div>
        <DiscardDialog blocker={blocker} />
      </form>
    </>
  );
}

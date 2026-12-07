import { useQuery } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import { LayoutTemplate, Plus, Trash2 } from "lucide-react";
import { useId, useRef, useState } from "react";
import { toast } from "sonner";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { HelpTip } from "@/components/ui/help-tip";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { DiscardDialog } from "@/features/admin-org/components/shared";
import { errorText } from "@/features/admin-org/text";
import { cn } from "@/lib/utils";

import { cohortLabel, type DiscordGuild } from "../api";
import {
  APPLY_STEP_LABELS,
  APPLY_STEPS,
  applyBody,
  cohortTemplatesQuery,
  emptyInputs,
  hasInputs,
  inputErrors,
  inputProblems,
  MAX_REPEAT_COUNT,
  MAX_ROWS,
  repeatItemExamples,
  type RepeatItemExample,
  usePreviewPlan,
  useStartApplication,
  VALUE_LIMIT,
  type ApplyInputs,
  type ApplyStep,
  type TemplatePlan,
} from "../guild-template-apply";
import { REPEAT_SET_HELP, SYSTEM_VARIABLE_HELP, repeatVariable, type GuildTemplate } from "../guild-templates";
import { GuildTemplateScopeBadge } from "./guild-template-parts";
import { PlanItemList, PlanSummaryTiles } from "./guild-template-plan";
import { StepBar } from "./step-bar";

type Cohort = NonNullable<DiscordGuild["cohort"]>;

const applyOf = (search: object) => ("apply" in search ? search.apply : undefined);

/**
 * 서버 템플릿 적용 위저드 (FD-6c-1·F135): 서버 패널 '템플릿' 탭 안 단계 `?apply=`.
 * 템플릿 → 값 입력 → 미리보기 → [적용] 확인 창. 미리보기를 받은 뒤에만 적용하고, 입력을 바꾸면 미리보기를 지운다(원본 규칙).
 * 적용하면 위저드를 나와 그 적용의 상세(`?application=`)로 간다.
 */
export function ApplyWizard({
  guild,
  cohort,
  step,
  onStep,
  onCancel,
  onApplied,
}: {
  guild: DiscordGuild;
  cohort: Cohort;
  step: ApplyStep;
  onStep: (step: ApplyStep) => void;
  onCancel: () => void;
  onApplied: (applicationId: string) => void;
}) {
  const options = useQuery(cohortTemplatesQuery(cohort.id));
  const [template, setTemplate] = useState<GuildTemplate | null>(null);
  const [inputs, setInputs] = useState<ApplyInputs | null>(null);
  const [plan, setPlan] = useState<TemplatePlan | null>(null);
  const [touched, setTouched] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const [confirming, setConfirming] = useState(false);
  const preview = usePreviewPlan(cohort.id);
  const start = useStartApplication(cohort.id);

  // 앞 단계를 끝내지 않았으면 그 단계부터
  const current: ApplyStep = !template ? "template" : step === "preview" && !plan ? "inputs" : step;
  const index = APPLY_STEPS.indexOf(current);

  const applied = useRef(false);
  const blocker = useBlocker({
    // 같은 탭 안 단계 이동은 막지 않는다
    shouldBlockFn: ({ current: from, next }) =>
      !!template &&
      !applied.current &&
      !start.isPending &&
      (next.pathname !== from.pathname || applyOf(next.search) === undefined),
    enableBeforeUnload: () => !!template && !applied.current,
    withResolver: true,
  });

  const choose = (t: GuildTemplate) => {
    if (template?.id === t.id) return;
    setTemplate(t);
    setInputs(emptyInputs(t));
    setPlan(null);
    setErrors([]);
  };
  const changeInputs = (next: ApplyInputs) => {
    setInputs(next);
    setPlan(null);
    setErrors([]);
  };

  const problems = template && inputs ? inputProblems(template, inputs) : [];
  const runPreview = async () => {
    if (!template || !inputs) return;
    if (problems.length) {
      setTouched(true);
      return;
    }
    setErrors([]);
    try {
      setPlan(await preview.mutateAsync(applyBody(template, inputs)));
      setTouched(false);
      onStep("preview");
    } catch (e) {
      setErrors(inputErrors(e, errorText));
    }
  };
  const next = () => {
    if (current === "template") {
      if (!template) {
        setTouched(true);
        return;
      }
      setTouched(false);
      onStep("inputs");
    } else if (current === "inputs") void runPreview();
    else setConfirming(true);
  };
  const apply = async () => {
    if (!template || !inputs) return;
    try {
      const created = await start.mutateAsync(applyBody(template, inputs));
      applied.current = true;
      toast.success(`${template.name} 템플릿 적용을 시작했어요`);
      onApplied(created.id);
    } catch (e) {
      setConfirming(false);
      setErrors([errorText(e)]);
    }
  };

  const changing = plan ? plan.summary.create + plan.summary.update : 0;
  const shownProblems = touched ? (current === "template" && !template ? ["적용할 템플릿을 고르세요."] : problems) : [];
  return (
    <form
      aria-label="템플릿 적용"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        next();
      }}
      className="flex min-h-0 flex-1 flex-col"
    >
      <StepBar labels={APPLY_STEPS.map((s) => APPLY_STEP_LABELS[s])} index={index} />
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto bg-muted/30 p-6">
        {current === "template" ? (
          options.isPending ? (
            <Spinner />
          ) : options.isError ? (
            <ErrorState onRetry={() => void options.refetch()} />
          ) : options.data.items.length === 0 ? (
            <EmptyState
              icon={LayoutTemplate}
              title="적용할 수 있는 템플릿이 없어요"
              description={`${cohort.bootcamp_name} 과정 템플릿이나 공통 템플릿을 먼저 만들어 주세요.`}
            />
          ) : (
            <TemplateStep items={options.data.items} selected={template?.id} onChoose={choose} />
          )
        ) : null}
        {current === "inputs" && template && inputs ? (
          <InputsStep template={template} cohort={cohort} inputs={inputs} onChange={changeInputs} />
        ) : null}
        {current === "preview" && plan ? (
          <>
            <PlanSummaryTiles summary={plan.summary} />
            {plan.summary.conflict + plan.summary.skip > 0 ? (
              <Alert
                variant="warning"
                title={`충돌 ${plan.summary.conflict}개 · 건너뜀 ${plan.summary.skip}개는 적용하지 않아요.`}
                description="나머지 항목은 그대로 적용해요. 항목마다 사유를 확인하세요."
              />
            ) : null}
            {changing === 0 ? <Alert variant="info" title="서버가 이미 템플릿과 같아요. 바꿀 항목이 없어요." /> : null}
            <PlanItemList items={plan.items} />
          </>
        ) : null}
        {shownProblems.length ? (
          <Alert
            variant="error"
            title={shownProblems[0] ?? ""}
            {...(shownProblems.length > 1 ? { description: shownProblems.slice(1).join(" ") } : {})}
          />
        ) : null}
        {errors.length ? (
          <Alert
            variant="error"
            title={errors[0] ?? ""}
            {...(errors.length > 1 ? { description: errors.slice(1).join(" ") } : {})}
          />
        ) : null}
      </div>
      <div className="flex items-center gap-2 border-t border-border bg-card px-6 py-3">
        <Button type="button" variant="ghost" onClick={onCancel}>
          취소
        </Button>
        <div className="flex-1" />
        {index > 0 ? (
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setTouched(false);
              const prev = APPLY_STEPS[index - 1];
              if (prev) onStep(prev);
            }}
          >
            이전
          </Button>
        ) : null}
        {current === "preview" ? (
          <Button type="submit" disabled={changing === 0 || start.isPending}>
            적용
          </Button>
        ) : current === "inputs" ? (
          <Button type="submit" disabled={preview.isPending}>
            {preview.isPending ? <Spinner /> : null}
            다음 · 미리보기
          </Button>
        ) : (
          <Button type="submit">다음 · 값 입력</Button>
        )}
      </div>
      {confirming && template && plan ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setConfirming(false))}>
          <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
            <DialogTitle className="text-h2 text-foreground">템플릿을 적용할까요?</DialogTitle>
            <DialogDescription className="text-body text-muted-foreground">
              {`${guild.name}(${cohortLabel(cohort)} 서버)에 ${template.name} 템플릿의 생성 ${plan.summary.create}개 · 변경 ${plan.summary.update}개를 바로 반영해요. 서버에 있는 다른 역할·채널은 지우지 않아요.`}
            </DialogDescription>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setConfirming(false)}>
                취소
              </Button>
              <Button type="button" disabled={start.isPending} onClick={() => void apply()}>
                적용
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
      <DiscardDialog blocker={blocker} />
    </form>
  );
}

function TemplateStep({
  items,
  selected,
  onChoose,
}: {
  items: GuildTemplate[];
  selected: string | undefined;
  onChoose: (t: GuildTemplate) => void;
}) {
  return (
    <div role="radiogroup" aria-label="적용할 템플릿" className="flex flex-col gap-2">
      <p className="text-caption text-muted-foreground">이 기수 과정의 템플릿과 공통 템플릿만 적용할 수 있어요.</p>
      {items.map((t) => {
        const on = t.id === selected;
        return (
          <button
            key={t.id}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => onChoose(t)}
            className={cn(
              "flex flex-col gap-1.5 rounded-xl border bg-card px-4 py-3 text-left outline-none transition-colors hover:border-primary/60 focus-visible:ring-2 focus-visible:ring-ring",
              on ? "border-primary ring-1 ring-primary" : "border-border",
            )}
          >
            <span className="flex items-center gap-2">
              <span
                aria-hidden
                className={cn(
                  "flex size-4 shrink-0 items-center justify-center rounded-full border-2",
                  on ? "border-primary" : "border-muted-foreground/50",
                )}
              >
                {on ? <span className="size-2 rounded-full bg-primary" /> : null}
              </span>
              <span className="min-w-0 flex-1 truncate text-body-strong text-foreground">{t.name}</span>
              <GuildTemplateScopeBadge bootcampId={t.bootcamp_id} />
            </span>
            {t.description ? <span className="pl-6 text-caption text-muted-foreground">{t.description}</span> : null}
            <span className="pl-6 text-caption text-muted-foreground tabular-nums">
              역할 {t.counts.roles} · 카테고리 {t.counts.categories} · 채널 {t.counts.channels}
              {t.counts.repeat_sets ? ` · 반복 생성 변수 ${t.counts.repeat_sets}` : ""}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function InputsStep({
  template,
  cohort,
  inputs,
  onChange,
}: {
  template: GuildTemplate;
  cohort: Cohort;
  inputs: ApplyInputs;
  onChange: (next: ApplyInputs) => void;
}) {
  const id = useId();
  const variables = template.content.variables ?? [];
  const sets = template.content.repeat_sets ?? [];
  const system = { 과정명: cohort.bootcamp_name, 기수: `${cohort.cohort_number}기` };
  const setRepeat = (key: string, patch: Partial<ApplyInputs["repeats"][string]>) => {
    const prev = inputs.repeats[key] ?? { start: 1, end: 1, values: [] };
    onChange({ ...inputs, repeats: { ...inputs.repeats, [key]: { ...prev, ...patch } } });
  };
  return (
    <>
      <PanelSection title="시스템 변수" actions={<HelpTip label="시스템 변수">{SYSTEM_VARIABLE_HELP}</HelpTip>}>
        <PanelRow label="과정명">{cohort.bootcamp_name}</PanelRow>
        <PanelRow label="기수">{cohort.cohort_number}기</PanelRow>
        <p className="text-caption text-muted-foreground">{"{과정 코드}는 학사 과정 코드로 채워요."}</p>
      </PanelSection>
      {!hasInputs(template) ? (
        <Alert variant="info" title="이 템플릿은 입력할 값이 없어요." description="[다음]으로 미리보기를 받아요." />
      ) : null}
      {variables.length ? (
        <PanelSection
          title="사용자 변수"
          actions={
            <HelpTip label="사용자 변수">
              {"적용할 때 물어보는 값이에요. 이름에 {이름}으로 넣은 자리를 입력한 값으로 채워요."}
            </HelpTip>
          }
        >
          {variables.map((v) => (
            <PanelRow key={v.name} label={v.name} htmlFor={`${id}-var-${v.name}`}>
              <Input
                id={`${id}-var-${v.name}`}
                value={inputs.variables[v.name] ?? ""}
                maxLength={VALUE_LIMIT}
                placeholder={v.default ? `비우면 기본값 ${v.default}` : "값을 입력하세요"}
                onChange={(e) => onChange({ ...inputs, variables: { ...inputs.variables, [v.name]: e.target.value } })}
              />
            </PanelRow>
          ))}
        </PanelSection>
      ) : null}
      {sets.map((s) => {
        const r = inputs.repeats[s.key] ?? { start: s.default_start, end: s.default_end, values: [] };
        const variable = `{${repeatVariable(s)}}`;
        if (s.kind === "RANGE") {
          const count = r.end - r.start + 1;
          return (
            <PanelSection
              key={s.key}
              title={`반복 생성 변수 · ${s.label}`}
              actions={<HelpTip label={`반복 생성 변수 ${s.label}`}>{REPEAT_SET_HELP}</HelpTip>}
            >
              <PanelRow label="번호" htmlFor={`${id}-${s.key}-start`}>
                <span className="flex items-center gap-2 font-normal">
                  <Input
                    id={`${id}-${s.key}-start`}
                    aria-label={`${s.label} 시작 번호`}
                    type="number"
                    min={1}
                    max={999}
                    value={r.start}
                    onChange={(e) => setRepeat(s.key, { start: Math.trunc(Number(e.target.value)) })}
                    className="w-24"
                  />
                  <span aria-hidden className="text-muted-foreground">
                    ~
                  </span>
                  <Input
                    aria-label={`${s.label} 끝 번호`}
                    type="number"
                    min={1}
                    max={999}
                    value={r.end}
                    onChange={(e) => setRepeat(s.key, { end: Math.trunc(Number(e.target.value)) })}
                    className="w-24"
                  />
                </span>
              </PanelRow>
              <p className="text-caption text-muted-foreground">
                {count >= 1 && count <= MAX_REPEAT_COUNT
                  ? `${count}개 만들어요. ${variable}는 ${r.start}${count > 1 ? ` ~ ${r.end}` : ""}로 채워요.`
                  : `1~999 안에서 최대 ${MAX_REPEAT_COUNT}개까지 만들 수 있어요.`}
              </p>
              <RepeatExamples label={s.label} examples={repeatItemExamples(template.content, s.key, inputs, system)} />
            </PanelSection>
          );
        }
        return (
          <PanelSection
            key={s.key}
            title={`반복 생성 변수 · ${s.label}`}
            actions={<HelpTip label={`반복 생성 변수 ${s.label}`}>{REPEAT_SET_HELP}</HelpTip>}
          >
            <p className="text-caption text-muted-foreground">
              줄마다 값 하나. 값 수만큼 만들고 {variable}를 그 값으로 채워요. 최대 {MAX_ROWS}개.
            </p>
            <ol aria-label={`${s.label} 목록`} className="flex flex-col gap-2">
              {r.values.map((value, i) => (
                <li key={i} className="flex items-center gap-2">
                  <span className="w-6 shrink-0 text-right text-caption text-muted-foreground tabular-nums">
                    {i + 1}
                  </span>
                  <Input
                    aria-label={`${s.label} ${i + 1}번째 값`}
                    value={value}
                    maxLength={VALUE_LIMIT}
                    placeholder={s.label}
                    onChange={(e) =>
                      setRepeat(s.key, { values: r.values.map((x, j) => (j === i ? e.target.value : x)) })
                    }
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    aria-label={`${i + 1}번째 값 빼기`}
                    onClick={() => setRepeat(s.key, { values: r.values.filter((_, j) => j !== i) })}
                  >
                    <Trash2 />
                  </Button>
                </li>
              ))}
            </ol>
            {r.values.length < MAX_ROWS ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="self-start"
                onClick={() => setRepeat(s.key, { values: [...r.values, ""] })}
              >
                <Plus />값 추가
              </Button>
            ) : null}
            <RepeatExamples label={s.label} examples={repeatItemExamples(template.content, s.key, inputs, system)} />
          </PanelSection>
        );
      })}
    </>
  );
}

/** 이 값으로 만들어지는 이름 (F141): 항목마다 앞 3개 + 총 개수 */
function RepeatExamples({ label, examples }: { label: string; examples: RepeatItemExample[] }) {
  if (!examples.length) return null;
  return (
    <div className="flex flex-col gap-1 rounded-lg bg-muted/50 px-3 py-2">
      <p className="text-caption font-medium text-muted-foreground">이 값으로 만들어지는 이름</p>
      <ul aria-label={`${label} 값으로 만들어지는 이름`} className="flex flex-col gap-1">
        {examples.map((e, i) => (
          <li key={i} className="flex gap-2 text-caption">
            <span className="w-12 shrink-0 text-muted-foreground">{e.kind}</span>
            <span className="min-w-0 break-words">
              {e.names.join(", ") || "만들 항목이 없어요"}
              {e.total > e.names.length ? ` … 총 ${e.total}개` : ""}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

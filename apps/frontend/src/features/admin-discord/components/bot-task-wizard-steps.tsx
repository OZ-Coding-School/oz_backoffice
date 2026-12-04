import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Bot, GraduationCap, MessageSquareText, X, type LucideIcon } from "lucide-react";
import { useId, useState, type ReactNode } from "react";

import { PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { hasPermissionIn, staffAccessQuery, type StaffAccess, type StaffCohort } from "@/features/staff/api";
import { CohortChooser } from "@/features/staff/components/cohort-picker";
import { pickableCohorts } from "@/features/staff/current-cohort";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { guildsQuery } from "../api";
import {
  KIND_LABELS,
  KIND_ORDER,
  scheduleSummary,
  STAGE_LABELS,
  type BotTaskDetail,
  type CohortStage,
  type TaskKind,
} from "../bot-tasks";
import { SCOPE_LABELS, templatesQuery, type MessageTemplate } from "../message-templates";
import {
  nextRuns,
  REPEAT_LABELS,
  REPEAT_ORDER,
  toCron,
  WEEKDAY_LABELS,
  WEEKDAY_ORDER,
  type RepeatKind,
} from "../schedule";
import { isMessage, isRepeatMessage, onceAt, STEP_LABELS, type TaskDraft, type WizardStep } from "../task-draft";
import { BodyEditor } from "./body-editor";
import { KindBadge } from "./bot-task-parts";
import { TemplatePreview, ValueInput } from "./template-preview";

const MANAGE = "discord.task.manage";
const STAGE_ORDER: CohortStage[] = ["PREPARING", "RECRUITING", "IN_PROGRESS", "FINISHED"];
const dayTime = (at: string | number) => formatKst(at, "yyyy. M. d. (EEE) HH:mm");

interface StepProps {
  draft: TaskDraft;
  onChange: (patch: Partial<TaskDraft>) => void;
}

/** 전체 범위 관리 권한 (수료생 서버 작업은 데이터 범위 전체만, DB-6b) */
function canManageAll(access: StaffAccess | undefined): boolean {
  return !!access && (access.is_super_admin || access.permissions.some((p) => p.code === MANAGE && p.is_global));
}

// ------------------------------------------------------------------ 종류

const KIND_INFO: Record<TaskKind, { icon: LucideIcon; text: string }> = {
  ROLE_AUTOMATION: { icon: Bot, text: "기수 서버에서 수강생의 상태에 맞춰 역할을 주고 빼요." },
  RESERVATION_MESSAGE: { icon: MessageSquareText, text: "기수 서버의 채널에 정해 둔 때 메시지를 보내요." },
  ALUMNI: { icon: GraduationCap, text: "수료생 서버에서 수료생 역할을 주고 정리해요." },
};

export function KindStep({ draft, onChange }: StepProps) {
  const access = useQuery(staffAccessQuery);
  const all = canManageAll(access.data);
  return (
    <PanelSection title="어떤 작업인가요?">
      <div role="radiogroup" aria-label="작업 종류" className="grid grid-cols-3 gap-3">
        {KIND_ORDER.map((k) => {
          const { icon: Icon, text } = KIND_INFO[k];
          const disabled = k === "ALUMNI" && !all;
          const checked = draft.kind === k;
          return (
            <button
              key={k}
              type="button"
              role="radio"
              aria-checked={checked}
              disabled={disabled}
              onClick={() => onChange({ kind: k, ...(k === "RESERVATION_MESSAGE" ? {} : { sendNow: false }) })}
              className={cn(
                "flex flex-col items-start gap-2 rounded-xl border p-4 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50",
                checked
                  ? "border-primary bg-primary/8 ring-1 ring-primary"
                  : "border-border bg-card hover:bg-accent/60",
              )}
            >
              <span
                aria-hidden
                className="inline-flex size-8 items-center justify-center rounded-lg bg-primary/12 text-primary-text"
              >
                <Icon className="size-4" />
              </span>
              <span className="text-body-strong text-foreground">{KIND_LABELS[k]}</span>
              <span className="text-caption text-muted-foreground">
                {disabled ? "데이터 범위가 전체인 운영진만 만들 수 있어요." : text}
              </span>
            </button>
          );
        })}
      </div>
      <p className="text-caption text-muted-foreground">종류는 등록한 뒤 바꿀 수 없어요.</p>
    </PanelSection>
  );
}

// ------------------------------------------------------------------ 일정

const SCHEDULE_TYPES = [
  { value: "CRON", label: "반복" },
  { value: "ONCE", label: "1회" },
] as const;
const ONCE_MODES = [
  { value: "at", label: "날짜·시각" },
  { value: "now", label: "등록하면서 바로" },
] as const;

export function ScheduleStep({
  draft: d,
  onChange,
  now,
  editing,
  task,
}: StepProps & { now: number; editing: boolean; task?: BotTaskDetail }) {
  const id = useId();
  const repeat = d.repeat;
  const setRepeat = (patch: Partial<typeof repeat>) => onChange({ repeat: { ...repeat, ...patch } });
  const runs =
    d.scheduleType === "CRON" && !d.keepCron
      ? nextRuns(repeat, now, 3)
      : d.scheduleType === "ONCE" && !d.sendNow && d.onceDate && /^\d{2}:\d{2}$/.test(d.onceTime)
        ? [onceAt(d)]
        : [];
  return (
    <>
      <PanelSection title="언제 실행할까요?">
        <PanelRow label="방식">
          <Segmented
            label="방식"
            value={d.scheduleType}
            onChange={(v) => onChange({ scheduleType: v, ...(v === "CRON" ? { sendNow: false } : {}) })}
            options={SCHEDULE_TYPES}
            className="w-56"
          />
        </PanelRow>
        {d.scheduleType === "CRON" ? (
          d.keepCron && task ? (
            <PanelRow label="지금 일정" help="화면에서 고를 수 없는 일정이에요. 그대로 두거나 새로 고를 수 있어요.">
              <span className="flex items-center gap-3">
                <span className="text-body text-foreground">{scheduleSummary(task, dayTime)}</span>
                <Button type="button" variant="outline" size="sm" onClick={() => onChange({ keepCron: false })}>
                  새로 고르기
                </Button>
              </span>
            </PanelRow>
          ) : (
            <>
              <PanelRow label="반복">
                <Segmented<RepeatKind>
                  label="반복"
                  value={repeat.kind}
                  onChange={(kind) => setRepeat({ kind })}
                  options={REPEAT_ORDER.map((k) => ({ value: k, label: REPEAT_LABELS[k] }))}
                />
              </PanelRow>
              {repeat.kind === "days" ? (
                <PanelRow label="요일">
                  <div role="group" aria-label="요일" className="flex gap-1.5">
                    {WEEKDAY_ORDER.map((w) => {
                      const on = repeat.days.includes(w);
                      return (
                        <ToggleChip
                          key={w}
                          pressed={on}
                          onClick={() =>
                            setRepeat({ days: on ? repeat.days.filter((x) => x !== w) : [...repeat.days, w] })
                          }
                        >
                          {WEEKDAY_LABELS[w]}
                        </ToggleChip>
                      );
                    })}
                  </div>
                </PanelRow>
              ) : null}
              {repeat.kind === "monthly" ? (
                <PanelRow label="날짜" htmlFor={`${id}-date`} help="그 날짜가 없는 달(예: 31일)은 건너뛰어요.">
                  <Select value={String(repeat.date)} onValueChange={(v) => setRepeat({ date: Number(v) })}>
                    <SelectTrigger id={`${id}-date`} className="w-32 font-normal">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {Array.from({ length: 31 }, (_, i) => i + 1).map((n) => (
                        <SelectItem key={n} value={String(n)}>
                          매월 {n}일
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </PanelRow>
              ) : null}
              <PanelRow label="시각" htmlFor={`${id}-time`} help="한국 시간 기준이에요.">
                <Input
                  id={`${id}-time`}
                  type="time"
                  step={60}
                  value={repeat.time}
                  onChange={(e) => setRepeat({ time: e.target.value })}
                  className="w-32 font-normal"
                />
              </PanelRow>
            </>
          )
        ) : (
          <>
            {isMessage(d) && !editing ? (
              <PanelRow label="보낼 때" help="바로 보내려면 대상 단계에서 기수를 하나 이상 골라야 해요.">
                <Segmented
                  label="보낼 때"
                  value={d.sendNow ? "now" : "at"}
                  onChange={(v) => onChange({ sendNow: v === "now" })}
                  options={ONCE_MODES}
                  className="w-72"
                />
              </PanelRow>
            ) : null}
            {d.sendNow ? null : (
              <>
                <PanelRow label="날짜" htmlFor={`${id}-once-date`}>
                  <Input
                    id={`${id}-once-date`}
                    type="date"
                    min={formatKst(now, "yyyy-MM-dd")}
                    value={d.onceDate}
                    onChange={(e) => onChange({ onceDate: e.target.value })}
                    className="w-44 font-normal"
                  />
                </PanelRow>
                <PanelRow label="시각" htmlFor={`${id}-once-time`} help="한국 시간 기준이에요.">
                  <Input
                    id={`${id}-once-time`}
                    type="time"
                    step={60}
                    value={d.onceTime}
                    onChange={(e) => onChange({ onceTime: e.target.value })}
                    className="w-32 font-normal"
                  />
                </PanelRow>
              </>
            )}
          </>
        )}
      </PanelSection>
      <PanelSection title="다음 실행">
        {d.sendNow ? (
          <p className="text-body text-foreground">등록하면 켜진 대상 기수에 바로 보내요.</p>
        ) : d.scheduleType === "CRON" && d.keepCron ? (
          <p className="text-body text-muted-foreground">지금 일정 그대로예요. 작업 패널에서 다음 실행을 확인해요.</p>
        ) : runs.length ? (
          <ul aria-label="다음 실행" className="flex flex-col gap-1.5">
            {runs.map((at, i) => (
              <li key={at} className="flex items-center gap-2 text-body text-foreground tabular-nums">
                {i === 0 ? <Badge variant="info">다음</Badge> : <span className="w-9.5" />}
                {dayTime(at)}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-body text-muted-foreground">일정을 고르면 실행할 때를 보여 드려요.</p>
        )}
      </PanelSection>
    </>
  );
}

function ToggleChip({ pressed, onClick, children }: { pressed: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={cn(
        "inline-flex h-9 min-w-10 items-center justify-center rounded-lg border px-3 text-body outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
        pressed
          ? "border-primary bg-primary/10 text-primary-text"
          : "border-border bg-card text-foreground hover:bg-accent/60",
      )}
    >
      {children}
    </button>
  );
}

// ------------------------------------------------------------------ 내용

const SOURCES = [
  { value: "template", label: "템플릿에서" },
  { value: "direct", label: "직접 쓰기" },
] as const;
const BODY_MODES = [
  { value: "edit", label: "편집" },
  { value: "preview", label: "미리보기" },
] as const;

export function ContentStep({ draft: d, onChange, editing }: StepProps & { editing: boolean }) {
  const id = useId();
  return (
    <>
      <PanelSection title="기본 정보">
        <PanelRow label="이름" htmlFor={`${id}-name`}>
          <Input
            id={`${id}-name`}
            value={d.name}
            maxLength={100}
            placeholder={isMessage(d) ? "예: 주간 만족도 조사 안내" : "예: 개강 역할부여"}
            onChange={(e) => onChange({ name: e.target.value })}
            className="font-normal"
          />
        </PanelRow>
        <PanelRow label="설명" htmlFor={`${id}-description`} top>
          <Textarea
            id={`${id}-description`}
            value={d.description}
            maxLength={300}
            rows={2}
            placeholder="어떤 작업인지 적어 두면 목록에서 알아보기 쉬워요"
            onChange={(e) => onChange({ description: e.target.value })}
            className="font-normal"
          />
        </PanelRow>
      </PanelSection>
      {isMessage(d) ? (
        <MessageContent draft={d} onChange={onChange} editing={editing} />
      ) : (
        <PanelSection title="결과">
          <PanelRow
            label="결과 채널"
            htmlFor={`${id}-result`}
            help="실행 결과를 이 이름의 채널에 남겨요. 비우면 남기지 않아요."
          >
            <ChannelInput
              id={`${id}-result`}
              value={d.resultChannelName}
              placeholder="예: 봇-결과"
              onChange={(v) => onChange({ resultChannelName: v })}
            />
          </PanelRow>
        </PanelSection>
      )}
    </>
  );
}

function ChannelInput({
  id,
  value,
  placeholder,
  onChange,
}: {
  id: string;
  value: string;
  placeholder: string;
  onChange: (v: string) => void;
}) {
  return (
    <div className="relative w-72">
      <span aria-hidden className="absolute top-1/2 left-3 -translate-y-1/2 text-body text-muted-foreground">
        #
      </span>
      <Input
        id={id}
        value={value}
        maxLength={50}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value.replace(/^#/, ""))}
        className="pl-7 font-normal"
      />
    </div>
  );
}

function MessageContent({ draft: d, onChange, editing }: StepProps & { editing: boolean }) {
  const id = useId();
  const [mode, setMode] = useState<"edit" | "preview">("edit");
  const templates = useInfiniteQuery({ ...templatesQuery({}), enabled: !editing && d.source === "template" });
  const items = templates.data?.pages.flatMap((p) => p.items) ?? [];
  const taskVariables = d.variables.filter((v) => v.input === "TASK");
  const scope = d.scopeCohortId ? "COHORT" : d.scopeBootcampId ? "BOOTCAMP" : "ALL";

  const pickTemplate = (t: MessageTemplate) =>
    onChange({
      templateId: t.id,
      body: t.body,
      variables: t.variables,
      scopeBootcampId: t.bootcamp_id,
      scopeCohortId: t.cohort_id,
      taskValues: {},
      // 템플릿 범위 밖 기수는 대상에서 뺀다
      targets: [],
    });

  return (
    <>
      <PanelSection title="메시지">
        {editing ? null : (
          <PanelRow label="본문">
            <Segmented
              label="본문 가져오기"
              value={d.source}
              onChange={(source) =>
                onChange(
                  source === "direct"
                    ? {
                        source,
                        templateId: null,
                        variables: [],
                        scopeBootcampId: null,
                        scopeCohortId: null,
                        taskValues: {},
                      }
                    : { source },
                )
              }
              options={SOURCES}
              className="w-64"
            />
          </PanelRow>
        )}
        {!editing && d.source === "template" ? (
          <PanelRow
            label="템플릿"
            htmlFor={`${id}-template`}
            help="템플릿의 본문·변수를 가져와요. 본문은 여기서 고칠 수 있어요."
          >
            <Select
              value={d.templateId ?? ""}
              onValueChange={(v) => {
                const t = items.find((x) => x.id === v);
                if (t) pickTemplate(t);
              }}
            >
              <SelectTrigger id={`${id}-template`} className="w-full font-normal">
                <SelectValue placeholder={templates.isPending ? "불러오는 중…" : "템플릿을 고르세요"} />
              </SelectTrigger>
              <SelectContent>
                {items.map((t) => (
                  <SelectItem key={t.id} value={t.id}>
                    {t.name}
                    <span className="ml-2 text-caption text-muted-foreground">
                      {SCOPE_LABELS[t.scope]}
                      {t.bootcamp_name ? ` · ${t.bootcamp_name}` : ""}
                      {t.cohort_number ? ` ${t.cohort_number}기` : ""}
                    </span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </PanelRow>
        ) : null}
        <PanelRow
          label="보낼 채널"
          htmlFor={`${id}-channel`}
          help="대상 기수 서버에서 이 이름의 채널에 보내요. 없으면 보낼 때 만들어요."
        >
          <ChannelInput
            id={`${id}-channel`}
            value={d.channelName}
            placeholder="예: 공지"
            onChange={(v) => onChange({ channelName: v })}
          />
        </PanelRow>
      </PanelSection>
      {d.source === "direct" || d.templateId || editing ? (
        <PanelSection
          title="본문"
          actions={
            <Segmented label="본문 보기" value={mode} onChange={setMode} options={BODY_MODES} className="w-44" />
          }
        >
          {mode === "preview" ? (
            <TemplatePreview
              scope={scope}
              bootcampId={d.scopeBootcampId}
              cohortId={d.scopeCohortId}
              body={d.body}
              variables={d.variables}
              taskValues={d.taskValues}
            />
          ) : (
            <BodyEditor
              body={d.body}
              onChange={(body) => onChange({ body })}
              userVariables={d.variables}
              cohortId={d.scopeCohortId}
              bootcampId={d.scopeBootcampId}
              rows={10}
            />
          )}
        </PanelSection>
      ) : null}
      {taskVariables.length ? (
        <PanelSection title="작업 공통 값">
          <p className="text-caption text-muted-foreground">모든 대상 기수에 같은 값으로 들어가요.</p>
          {taskVariables.map((v) => (
            <PanelRow key={v.name} label={v.name} {...(v.description ? { help: v.description } : {})}>
              <span className="flex items-center gap-2">
                <ValueInput
                  variable={v}
                  value={d.taskValues[v.name] ?? ""}
                  onChange={(value) => onChange({ taskValues: { ...d.taskValues, [v.name]: value } })}
                />
                {v.default ? (
                  <span className="shrink-0 text-caption text-muted-foreground">기본 {v.default}</span>
                ) : null}
              </span>
            </PanelRow>
          ))}
        </PanelSection>
      ) : null}
    </>
  );
}

// ------------------------------------------------------------------ 대상

/** 대상으로 고를 수 있는 기수: 관리 권한이 미치는 기수 중 템플릿 범위 안 */
function targetable(access: StaffAccess | undefined, d: TaskDraft): StaffCohort[] {
  if (!access) return [];
  return pickableCohorts(access.cohorts).filter(
    (c) =>
      hasPermissionIn(access, MANAGE, c) &&
      (!d.scopeCohortId || c.id === d.scopeCohortId) &&
      (!d.scopeBootcampId || c.bootcamp_id === d.scopeBootcampId),
  );
}

export function TargetsStep({ draft: d, onChange, editing }: StepProps & { editing: boolean }) {
  const id = useId();
  const access = useQuery(staffAccessQuery);
  const guilds = useQuery({ ...guildsQuery, enabled: d.kind === "ALUMNI" });
  const cohorts = targetable(access.data, d);
  const byId = new Map(cohorts.map((c) => [c.id, c]));
  const cohortVariables = isMessage(d) ? d.variables.filter((v) => v.input === "COHORT") : [];

  if (d.kind === "ALUMNI") {
    const alumni = (guilds.data ?? []).filter((g) => g.guild_type === "ALUMNI");
    return (
      <PanelSection title="대상 서버">
        <PanelRow label="서버" htmlFor={`${id}-guild`} help="수료생 서버로 연결한 서버만 고를 수 있어요.">
          <Select value={d.guildId} onValueChange={(guildId) => onChange({ guildId })}>
            <SelectTrigger id={`${id}-guild`} className="w-80 font-normal">
              <SelectValue
                placeholder={
                  guilds.isPending ? "불러오는 중…" : alumni.length ? "서버를 고르세요" : "연결된 수료생 서버가 없어요"
                }
              />
            </SelectTrigger>
            <SelectContent>
              {alumni.map((g) => (
                <SelectItem key={g.id} value={g.id}>
                  {g.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </PanelRow>
      </PanelSection>
    );
  }

  return (
    <>
      {isRepeatMessage(d) ? (
        <PanelSection title="보낼 기수 단계">
          <p className="text-caption text-muted-foreground">
            대상 기수 중 고른 단계에 있는 기수에만 보내요. 하나 이상 골라요.
          </p>
          <div role="group" aria-label="보낼 기수 단계" className="flex flex-wrap gap-1.5">
            {STAGE_ORDER.map((s) => {
              const on = d.stages.includes(s);
              return (
                <ToggleChip
                  key={s}
                  pressed={on}
                  onClick={() => onChange({ stages: on ? d.stages.filter((x) => x !== s) : [...d.stages, s] })}
                >
                  {STAGE_LABELS[s]}
                </ToggleChip>
              );
            })}
          </div>
          <PanelRow label="발송 종료일" htmlFor={`${id}-until`} help="이 날까지만 보내요. 비우면 계속 보내요.">
            <span className="flex items-center gap-2">
              <Input
                id={`${id}-until`}
                type="date"
                value={d.sendUntil}
                onChange={(e) => onChange({ sendUntil: e.target.value })}
                className="w-44 font-normal"
              />
              {d.sendUntil ? (
                <Button type="button" variant="ghost" size="sm" onClick={() => onChange({ sendUntil: "" })}>
                  비우기
                </Button>
              ) : null}
            </span>
          </PanelRow>
        </PanelSection>
      ) : null}
      {editing ? (
        <p className="text-caption text-muted-foreground">대상 기수는 작업 패널의 대상 탭에서 관리해요.</p>
      ) : (
        <PanelSection title={`대상 기수 ${d.targets.length}`}>
          <p className="text-caption text-muted-foreground">
            {d.sendNow
              ? "바로 보낼 기수를 하나 이상 골라요."
              : "지금 골라 두지 않아도 돼요. 대상 없이 등록하고 나중에 작업 패널에서 더할 수 있어요."}
            {d.scopeCohortId || d.scopeBootcampId ? " 템플릿 범위 안의 기수만 고를 수 있어요." : ""}
          </p>
          <CohortChooser
            cohorts={cohorts.filter((c) => !d.targets.some((t) => t.cohortId === c.id))}
            value={undefined}
            onPick={(c) => {
              if (c && !d.targets.some((t) => t.cohortId === c.id))
                onChange({ targets: [...d.targets, { cohortId: c.id, values: {} }] });
            }}
            variant="field"
            label="대상 기수 추가"
            remember={false}
            className="w-80"
          />
          {d.targets.length ? (
            <ul aria-label="대상 기수" className="flex flex-col gap-2">
              {d.targets.map((t) => {
                const c = byId.get(t.cohortId);
                const name = c ? `${c.bootcamp_name} ${c.cohort_number}기` : "기수";
                return (
                  <li
                    key={t.cohortId}
                    aria-label={name}
                    className="flex flex-col gap-2 rounded-lg border border-border p-3"
                  >
                    <div className="flex items-center gap-2">
                      <span className="flex-1 text-body-strong text-foreground">{name}</span>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        aria-label={`${name} 빼기`}
                        className="px-2"
                        onClick={() => onChange({ targets: d.targets.filter((x) => x.cohortId !== t.cohortId) })}
                      >
                        <X />
                      </Button>
                    </div>
                    {cohortVariables.map((v) => (
                      <PanelRow key={v.name} label={v.name} {...(v.description ? { help: v.description } : {})}>
                        <span className="flex items-center gap-2">
                          <ValueInput
                            variable={v}
                            value={t.values[v.name] ?? ""}
                            onChange={(value) =>
                              onChange({
                                targets: d.targets.map((x) =>
                                  x.cohortId === t.cohortId ? { ...x, values: { ...x.values, [v.name]: value } } : x,
                                ),
                              })
                            }
                          />
                          {v.default ? (
                            <span className="shrink-0 text-caption text-muted-foreground">기본 {v.default}</span>
                          ) : null}
                        </span>
                      </PanelRow>
                    ))}
                  </li>
                );
              })}
            </ul>
          ) : null}
        </PanelSection>
      )}
    </>
  );
}

// ------------------------------------------------------------------ 확인

export function ReviewStep({
  draft: d,
  onChange,
  editing,
  onEdit,
  task,
  now,
}: StepProps & { editing: boolean; onEdit: (step: WizardStep) => void; task?: BotTaskDetail; now: number }) {
  const access = useQuery(staffAccessQuery);
  const guilds = useQuery({ ...guildsQuery, enabled: d.kind === "ALUMNI" });
  const cohorts = new Map((access.data?.cohorts ?? []).map((c) => [c.id, c]));
  const schedule =
    d.scheduleType === "ONCE"
      ? d.sendNow
        ? "1회 · 등록하면서 바로"
        : `1회 · ${dayTime(onceAt(d))}`
      : d.keepCron && task
        ? scheduleSummary(task, dayTime)
        : scheduleSummary(
            { schedule_type: "CRON", cron_expression: toCron(d.repeat), once_scheduled_at: null },
            dayTime,
          );
  const edit = (step: WizardStep) => (
    <Button type="button" variant="ghost" size="sm" onClick={() => onEdit(step)}>
      {STEP_LABELS[step]} 고치기
    </Button>
  );
  return (
    <>
      <PanelSection title="작업" actions={edit("content")}>
        <PanelRow label="종류">{d.kind ? <KindBadge kind={d.kind} /> : null}</PanelRow>
        <PanelRow label="이름">{d.name.trim()}</PanelRow>
        {d.description.trim() ? (
          <PanelRow label="설명" top="text">
            <span className="whitespace-pre-wrap">{d.description.trim()}</span>
          </PanelRow>
        ) : null}
        {isMessage(d) ? (
          <PanelRow label="보낼 채널">#{d.channelName.trim()}</PanelRow>
        ) : (
          <PanelRow label="결과 채널">
            {d.resultChannelName.trim() ? `#${d.resultChannelName.trim()}` : <Muted>남기지 않음</Muted>}
          </PanelRow>
        )}
      </PanelSection>
      <PanelSection title="일정" actions={edit("schedule")}>
        <PanelRow label="반복">{schedule}</PanelRow>
      </PanelSection>
      {isMessage(d) ? (
        <PanelSection title="본문 미리보기" actions={edit("content")}>
          <TemplatePreview
            scope={d.scopeCohortId ? "COHORT" : d.scopeBootcampId ? "BOOTCAMP" : "ALL"}
            bootcampId={d.scopeBootcampId}
            cohortId={d.scopeCohortId}
            body={d.body}
            variables={d.variables}
            cohortIds={d.targets.map((t) => t.cohortId)}
            taskValues={d.taskValues}
            targetValues={Object.fromEntries(d.targets.map((t) => [t.cohortId, t.values]))}
            defaultAt={d.scheduleType === "ONCE" && !d.sendNow ? onceAt(d) : (nextRuns(d.repeat, now, 1)[0] ?? null)}
          />
        </PanelSection>
      ) : null}
      {editing && !isRepeatMessage(d) ? null : (
        <PanelSection title="대상" actions={edit("targets")}>
          {d.kind === "ALUMNI" ? (
            <PanelRow label="서버">{guilds.data?.find((g) => g.id === d.guildId)?.name ?? d.guildId}</PanelRow>
          ) : null}
          {isRepeatMessage(d) ? (
            <>
              <PanelRow label="기수 단계">{d.stages.map((s) => STAGE_LABELS[s]).join(" · ")}</PanelRow>
              <PanelRow label="발송 종료일">{d.sendUntil || <Muted>없음</Muted>}</PanelRow>
            </>
          ) : null}
          {d.kind !== "ALUMNI" && !editing ? (
            <PanelRow label="대상 기수" top="text">
              {d.targets.length ? (
                <span className="flex flex-wrap gap-1.5">
                  {d.targets.map((t) => {
                    const c = cohorts.get(t.cohortId);
                    return (
                      <Badge key={t.cohortId} variant="secondary">
                        {c ? `${c.bootcamp_name} ${c.cohort_number}기` : "기수"}
                      </Badge>
                    );
                  })}
                </span>
              ) : (
                <Muted>없음 · 등록한 뒤 작업 패널에서 더해요</Muted>
              )}
            </PanelRow>
          ) : null}
        </PanelSection>
      )}
      {editing ? null : (
        <PanelSection title="켜기">
          <PanelRow label="등록 후" help="끄고 등록하면 켤 때까지 실행하지 않아요.">
            <span className="flex items-center gap-2">
              <Switch
                aria-label="등록하고 켜기"
                checked={d.isActive}
                onCheckedChange={(isActive) => onChange({ isActive })}
              />
              <span className="text-body text-foreground">{d.isActive ? "켜기" : "꺼 두기"}</span>
            </span>
          </PanelRow>
        </PanelSection>
      )}
    </>
  );
}

function Muted({ children }: { children: ReactNode }) {
  return <span className="text-muted-foreground">{children}</span>;
}

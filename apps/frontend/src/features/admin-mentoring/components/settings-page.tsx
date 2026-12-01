import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import {
  CalendarClock,
  CalendarOff,
  Check,
  CircleCheck,
  Hourglass,
  ListChecks,
  Plus,
  SlidersHorizontal,
  Sparkles,
  Timer,
  UserRound,
  Users,
  type LucideIcon,
} from "lucide-react";
import { useState } from "react";
import { Controller, useForm, useWatch, type Control, type UseFormReturn } from "react-hook-form";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { SaveBar } from "@/components/save-bar";
import { SectionCard, SettingRow } from "@/components/section-card";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { Spinner } from "@/components/ui/spinner";
import { cohortSettingsQuery } from "@/features/admin-academy/api";
import { DiscardDialog } from "@/features/admin-org/components/shared";
import { hasPermissionIn, staffAccessQuery } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { blockTimesQuery, useSaveSettings, type BlockTime, type MentoringSettings } from "../api";
import { blockDaysLabel, settingsBody, settingsForm, settingsSchema, type SettingsForm } from "../form";
import { BlockTimeSheet, type BlockSheetState } from "./block-time-sheet";

const FORM_ID = "mentoring-settings-form";

const HELP = {
  blocks:
    "야간·정규 강의·기수 일정처럼 신청을 막을 시간이에요. 기간 안에서 매일·평일·주말·공휴일 중 고른 날에 적용돼요. 금지 시간대가 없으면 24시간 신청할 수 있어요. 등록 전 신청·세션에는 영향이 없어요.",
};

const ERROR_MESSAGES: Record<string, string> = {
  mentoring_mode_required: "1:1과 팀 멘토링 중 하나 이상을 허용해 주세요.",
  invalid_allowed_duration: "진행 단위는 30분 또는 60분이에요.",
  invalid_min_lead_hours: "신청 마감은 6·12·24시간 중에서 골라 주세요.",
  invalid_max_pending_requests: "대기 신청 수는 1~3건이에요.",
};

/** 멘토링 설정 (Figma `멘토링 설정 (FE-19a)`, F90·A34·A37). 기본 규칙은 아래 저장 막대, 금지 시간대는 패널(A131) */
export function SettingsPage({ cohortId }: { cohortId: string }) {
  const access = useQuery(staffAccessQuery);
  const settings = useQuery(cohortSettingsQuery(cohortId));
  const cohort = access.data?.cohorts.find((c) => c.id === cohortId);
  const canManage = !!access.data && !!cohort && hasPermissionIn(access.data, "mentoring.settings.manage", cohort);
  const title = cohort ? `${cohort.bootcamp_name} ${cohort.cohort_number}기` : "";

  if (settings.isPending)
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    );
  if (settings.isError) return <ErrorState onRetry={() => void settings.refetch()} />;
  return <SettingsForm cohortId={cohortId} title={title} settings={settings.data} canManage={canManage} />;
}

function SettingsForm({
  cohortId,
  title,
  settings,
  canManage,
}: {
  cohortId: string;
  title: string;
  settings: MentoringSettings | null;
  canManage: boolean;
}) {
  const save = useSaveSettings(cohortId);
  const [error, setError] = useState<string | null>(null);
  const form = useForm<SettingsForm>({ resolver: zodResolver(settingsSchema), defaultValues: settingsForm(settings) });
  const values = useWatch({ control: form.control }) as SettingsForm;
  const dirty = form.formState.isDirty;
  // 아직 저장하지 않은 기수는 기본값 그대로도 저장할 수 있다
  const canSave = canManage && (dirty || !settings) && !save.isPending;
  const blocker = useBlocker({
    shouldBlockFn: () => dirty && !save.isPending,
    enableBeforeUnload: () => dirty,
    withResolver: true,
  });
  const onSubmit = form.handleSubmit(async (v) => {
    setError(null);
    try {
      const saved = await save.mutateAsync(settingsBody(v));
      form.reset(settingsForm(saved));
      toast.success("멘토링 설정을 저장했어요");
    } catch (e) {
      const code = e instanceof ApiError ? e.code : undefined;
      setError((code && ERROR_MESSAGES[code]) ?? "저장하지 못했어요. 잠시 후 다시 시도해 주세요.");
    }
  });

  return (
    <div className={cn("flex flex-col gap-6", canManage && (dirty || !settings) && "pb-4")}>
      <PageHeader
        icon={SlidersHorizontal}
        title="멘토링 설정"
        meta={
          <>
            {settings?.updated_at ? (
              <span className="inline-flex items-center gap-1">
                <CircleCheck aria-hidden className="size-3.5 text-success-text" />
                마지막 저장 {formatKst(settings.updated_at, "M월 d일 HH:mm")}
              </span>
            ) : (
              <span>아직 저장하지 않았어요</span>
            )}
          </>
        }
      />
      {!settings ? (
        <Alert
          title="아직 저장하지 않은 기수예요"
          description="기본값을 확인하고 저장하면 이 기수에서 멘토링 신청을 받을 수 있어요."
        />
      ) : null}
      {error ? <Alert variant="error" title={error} /> : null}

      <div className="grid grid-cols-[minmax(0,1fr)_22rem] items-start gap-6">
        <div className="flex min-w-0 flex-col gap-6">
          {/* 금지 시간대 패널의 폼이 이 폼으로 제출되지 않게 설정 폼은 기본 규칙만 감싼다 */}
          <form id={FORM_ID} aria-label="멘토링 설정" noValidate onSubmit={(e) => void onSubmit(e)}>
            <fieldset disabled={!canManage} className="flex min-w-0 flex-col gap-6">
              <SectionCard
                rows
                icon={ListChecks}
                title="기본 규칙"
                description="수강생이 멘토링을 신청하는 방법이에요."
              >
                <ModeRow control={form.control} error={form.formState.errors.allow1on1?.message} />
                <Rules form={form} />
              </SectionCard>
            </fieldset>
          </form>
          <BlockTimes cohortId={cohortId} title={title} canManage={canManage} />
        </div>
        <div className="sticky top-20 flex flex-col gap-6">
          <Summary values={values} cohortId={cohortId} />
        </div>
      </div>

      {/* 바뀐 것이 있거나 처음 저장할 때만 아래에 떠오른다 */}
      {canManage && (dirty || !settings) ? (
        <SaveBar
          dirty={dirty}
          message={dirty ? undefined : "기본값으로 저장하면 이 기수에서 신청을 받을 수 있어요"}
          canSave={canSave}
          pending={save.isPending}
          onReset={() => form.reset()}
          form={FORM_ID}
        />
      ) : null}
      <DiscardDialog blocker={blocker} />
    </div>
  );
}

/** 멘토링 방식: 아이콘 선택 카드 두 개 (하나 이상) */
function ModeRow({ control, error }: { control: Control<SettingsForm>; error?: string }) {
  return (
    <div className="flex flex-col gap-3 px-6 py-4">
      <div className="flex flex-col gap-0.5">
        <span className="text-body-strong text-foreground">멘토링 방식</span>
        <span className="text-body-sm text-muted-foreground">신청받을 멘토링 종류를 하나 이상 골라요.</span>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <ModeCard
          control={control}
          name="allow1on1"
          icon={UserRound}
          label="1:1 멘토링"
          description="수강생 한 명이 멘토에게 신청해요"
        />
        <ModeCard
          control={control}
          name="allowTeam"
          icon={Users}
          label="팀 멘토링"
          description="팀이 함께 신청해요 · 팀 멘토링 사용"
        />
      </div>
      {error ? <span className="text-caption text-destructive-text">{error}</span> : null}
    </div>
  );
}

function ModeCard({
  control,
  name,
  icon: Icon,
  label,
  description,
}: {
  control: Control<SettingsForm>;
  name: "allow1on1" | "allowTeam";
  icon: LucideIcon;
  label: string;
  description: string;
}) {
  return (
    <Controller
      control={control}
      name={name}
      render={({ field }) => (
        <button
          type="button"
          role="switch"
          aria-checked={field.value}
          aria-label={label}
          onClick={() => field.onChange(!field.value)}
          className={cn(
            "group relative flex items-start gap-3 rounded-xl border p-4 text-left outline-none transition-all focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-60",
            field.value
              ? "border-primary/50 bg-sidebar-accent shadow-sm"
              : "border-border bg-card hover:border-primary/30 hover:bg-muted/40",
          )}
        >
          <span
            className={cn(
              "inline-flex size-10 shrink-0 items-center justify-center rounded-lg transition-colors",
              field.value ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground",
            )}
          >
            <Icon aria-hidden className="size-5" />
          </span>
          <span className="flex min-w-0 flex-col gap-0.5 pr-6">
            <span
              className={cn("text-body-strong", field.value ? "text-sidebar-accent-foreground" : "text-foreground")}
            >
              {label}
            </span>
            <span className="text-caption text-muted-foreground">{description}</span>
          </span>
          <span
            aria-hidden
            className={cn(
              "absolute top-3 right-3 inline-flex size-5 items-center justify-center rounded-full border transition-colors",
              field.value ? "border-primary bg-primary text-primary-foreground" : "border-border bg-card",
            )}
          >
            {field.value ? <Check className="size-3.5" strokeWidth={3} /> : null}
          </span>
        </button>
      )}
    />
  );
}

function Rules({ form }: { form: UseFormReturn<SettingsForm> }) {
  const segment = <N extends "duration" | "pending" | "lead">(
    name: N,
    label: string,
    options: readonly { value: SettingsForm[N]; label: string }[],
    width: string,
  ) => (
    <Controller
      control={form.control}
      name={name}
      render={({ field }) => (
        <Segmented label={label} value={field.value} onChange={field.onChange} options={options} className={width} />
      )}
    />
  );
  return (
    <>
      <SettingRow title="진행 단위" description="수강생이 고르는 신청 길이의 단위예요.">
        {segment(
          "duration",
          "진행 단위",
          [
            { value: "30", label: "30분" },
            { value: "60", label: "60분" },
          ],
          "w-44",
        )}
      </SettingRow>
      <SettingRow title="대기 신청 수" description="한 번에 기다릴 수 있는 신청 수 (1:1은 수강생, 팀은 팀마다)">
        {segment(
          "pending",
          "대기 신청 수",
          [
            { value: "1", label: "1건" },
            { value: "2", label: "2건" },
            { value: "3", label: "3건" },
          ],
          "w-52",
        )}
      </SettingRow>
      <SettingRow title="신청·취소 마감" description="세션 시작 몇 시간 전까지 신청·취소할 수 있어요.">
        {segment(
          "lead",
          "신청·취소 마감",
          [
            { value: "6", label: "6시간 전" },
            { value: "12", label: "12시간 전" },
            { value: "24", label: "24시간 전" },
          ],
          "w-80",
        )}
      </SettingRow>
    </>
  );
}

/** 오른쪽 한눈에 보기: 지금 입력값으로 바로 바뀌고, 아래에 금지 시간대 (F114) */
function Summary({ values: v, cohortId }: { values: SettingsForm; cohortId: string }) {
  const blocks = sortBlocks(useQuery(blockTimesQuery(cohortId)).data ?? []);
  const modes = [v.allow1on1 ? "1:1" : null, v.allowTeam ? "팀" : null].filter(Boolean).join(" · ") || "없음";
  const rows: [LucideIcon, string, string][] = [
    [Users, "신청 받는 멘토링", modes],
    [Timer, "신청 길이", `${v.duration}분 단위`],
    [Hourglass, "대기 신청", `최대 ${v.pending}건`],
    [CalendarClock, "신청·취소 마감", `시작 ${v.lead}시간 전`],
  ];
  return (
    <section
      aria-label="한눈에 보기"
      className="overflow-hidden rounded-2xl border border-primary/20 bg-linear-to-br from-sidebar-accent to-card shadow-sm"
    >
      <div className="flex items-center gap-2 px-5 pt-4 pb-3">
        <Sparkles aria-hidden className="size-4 text-primary-text" />
        <h2 className="text-body-strong text-foreground">한눈에 보기</h2>
      </div>
      <dl className="flex flex-col gap-2.5 px-5 pb-5">
        {rows.map(([Icon, label, value]) => (
          <div key={label} className="flex items-center gap-2.5">
            <Icon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
            <dt className="flex-1 text-body-sm text-muted-foreground">{label}</dt>
            <dd className="text-body-strong text-foreground">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="flex flex-col gap-2 border-t border-primary/15 px-5 py-4">
        <h3 className="flex items-center gap-2 text-body-sm text-muted-foreground">
          <CalendarOff aria-hidden className="size-4 shrink-0" />
          <span className="flex-1">금지 시간대</span>
          <span className="text-body-strong text-foreground">{blocks.length ? `${blocks.length}개` : "없음"}</span>
        </h3>
        {blocks.length ? (
          <ul aria-label="한눈에 보기 금지 시간대" className="flex flex-col gap-1.5">
            {blocks.map((b) => (
              <li key={b.id} className="flex items-center gap-2 text-body-sm">
                <span className="w-18 shrink-0 text-muted-foreground">{blockDaysLabel(b.days)}</span>
                <span className="text-body-strong text-foreground">
                  {b.start_time}–{b.end_time}
                </span>
                <span className="ml-auto text-caption text-muted-foreground">
                  {md(b.period_start)}~{md(b.period_end)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-caption text-muted-foreground">24시간 신청할 수 있어요.</p>
        )}
      </div>
    </section>
  );
}

function sortBlocks(blocks: BlockTime[]): BlockTime[] {
  return [...blocks].sort(
    (a, b) => a.period_start.localeCompare(b.period_start) || a.start_time.localeCompare(b.start_time),
  );
}

function minuteOf(t: string): number {
  return Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
}

/** 0~24시 막대에 막힌 시간을 칠한다 */
function DayTrack({ start, end }: { start: string; end: string }) {
  const from = (minuteOf(start) / 1440) * 100;
  const width = ((minuteOf(end) - minuteOf(start)) / 1440) * 100;
  return (
    <span aria-hidden className="flex w-full flex-col gap-1">
      <span className="relative h-2 w-full overflow-hidden rounded-full bg-muted">
        <span
          className="absolute inset-y-0 rounded-full bg-destructive/60"
          style={{ left: `${from}%`, width: `${width}%` }}
        />
      </span>
      <span className="flex justify-between text-caption text-muted-foreground">
        <span>0시</span>
        <span>6시</span>
        <span>12시</span>
        <span>18시</span>
        <span>24시</span>
      </span>
    </span>
  );
}

function md(key: string): string {
  return `${Number(key.slice(5, 7))}.${Number(key.slice(8, 10))}`;
}

/** 금지 시간대 (F114): 기본 규칙 아래 넓은 카드, 줄마다 적용 날·시간·0~24시 막대·기간·사유, 누르면 패널 */
function BlockTimes({ cohortId, title, canManage }: { cohortId: string; title: string; canManage: boolean }) {
  const blocks = useQuery(blockTimesQuery(cohortId));
  const cohort = useQuery(staffAccessQuery).data?.cohorts.find((c) => c.id === cohortId);
  const [sheet, setSheet] = useState<BlockSheetState | null>(null);
  const items = sortBlocks(blocks.data ?? []);
  return (
    <SectionCard
      icon={CalendarOff}
      title="금지 시간대"
      description="이 시간에는 수강생이 신청할 수 없어요."
      help={HELP.blocks}
      rows
      action={
        canManage ? (
          <Button size="sm" onClick={() => setSheet({ mode: "add" })}>
            <Plus aria-hidden />
            금지 시간대 추가
          </Button>
        ) : null
      }
    >
      {blocks.isPending ? (
        <div className="flex justify-center py-6">
          <Spinner />
        </div>
      ) : blocks.isError ? (
        <ErrorState className="m-5" onRetry={() => void blocks.refetch()} />
      ) : items.length === 0 ? (
        <p className="px-6 py-8 text-center text-body text-muted-foreground">
          등록한 금지 시간대가 없어요. 야간·정규 강의·기수 일정처럼 신청을 막을 시간을 추가해 주세요.
        </p>
      ) : (
        <ul aria-label="금지 시간대 목록" className="flex flex-col divide-y divide-border">
          {items.map((b) => (
            <li key={b.id}>
              <button
                type="button"
                aria-label={`${md(b.period_start)} ~ ${md(b.period_end)} · ${blockDaysLabel(b.days)} ${b.start_time} ~ ${b.end_time}`}
                onClick={() => setSheet({ mode: "view", block: b })}
                className="grid w-full grid-cols-[7rem_minmax(0,1fr)_10rem] items-center gap-5 px-6 py-4 text-left outline-none transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
              >
                <span className="flex flex-col gap-1">
                  <Badge variant="default" className="w-fit">
                    {blockDaysLabel(b.days)}
                  </Badge>
                  <span className="text-h3 text-foreground">
                    {b.start_time}–{b.end_time}
                  </span>
                </span>
                <DayTrack start={b.start_time} end={b.end_time} />
                <span className="flex min-w-0 flex-col items-end gap-0.5 text-right">
                  <span className="text-body-strong text-foreground">
                    {md(b.period_start)} ~ {md(b.period_end)}
                  </span>
                  <span className="w-full truncate text-body-sm text-muted-foreground">{b.reason ?? "사유 없음"}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <BlockTimeSheet
        cohortId={cohortId}
        cohortTitle={title}
        cohortPeriod={cohort}
        state={sheet}
        canManage={canManage}
        onChange={setSheet}
      />
    </SectionCard>
  );
}

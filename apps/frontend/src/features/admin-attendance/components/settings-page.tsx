import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import {
  Bell,
  CalendarClock,
  CalendarOff,
  CircleCheck,
  Coffee,
  Hash,
  Send,
  SlidersHorizontal,
  TriangleAlert,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { Controller, useForm, useWatch, type UseFormReturn } from "react-hook-form";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { SaveBar } from "@/components/save-bar";
import { SectionCard } from "@/components/section-card";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { HelpTip } from "@/components/ui/help-tip";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { DiscardDialog } from "@/features/admin-org/components/shared";
import { hasPermissionIn, staffAccessQuery, type StaffAccess } from "@/features/staff/api";
import { useDebounced } from "@/lib/use-debounced";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import {
  attendanceSettingsQuery,
  dayGuidePreviewQuery,
  useCreateChannel,
  useSaveAttendanceSettings,
  useSaveBootcampChannel,
  useSendTestDm,
  type AttendanceSettings,
  type AttendanceSettingsFields,
  type DmTemplate,
} from "../api";
import {
  addMinutes,
  checkoutOptions,
  settingsFields,
  settingsForm,
  settingsSchema,
  timesValid,
  type SettingsForm,
} from "../form";
import { DM_TEMPLATES, WEEKDAYS, errorMessage } from "../labels";
import { ChangesSheet } from "./changes-sheet";
import { ChannelPicker } from "./channel-picker";
import { ClosedDayChips, ClosedDaysAdd } from "./closed-days";
import { ChangesCard, DayFlowCard, ReadinessCard } from "./summary";

const FORM_ID = "attendance-settings-form";

const HELP = {
  classTime: "HRD-Net 기준과 같아요. 시작 10분 뒤까지 정상 입실, 종료 10분 전부터 정상 퇴실이에요.",
  lunch: "점심시간은 휴식·훈련 시간 계산에서 빠져요.",
  checkout: "수업 종료 뒤 이 시각까지 ZEP에서 나가지 않으면 '늦은 퇴실'로 남겨요.",
  zepGrace:
    "HRD 입실 마감(시작 + 10분) 뒤 이 시간 안에 ZEP 입실과 카메라 ON이 없으면 'ZEP 입실 지연'으로 남겨요. 0분이면 HRD 입실 마감과 같아요.",
  breakLimit: "카메라를 끈 한 번의 시간이 이 시간을 넘으면 '1회 휴식 초과'예요.",
  dailyBreak: "소정 훈련 시간에 맞춰 규정대로 계산돼요. 지각한 날은 입실 완료 뒤 시간으로 다시 계산해요.",
  closedDays: "수업 요일이어도 휴강일에는 출결을 기록하거나 알리지 않아요.",
  staff: "담당 배정에서 정해져요. Slack 멤버 ID가 없는 사람은 알림에서 태그하지 못해요.",
  testDm: "고른 문구를 예시 값으로 채워 내 디스코드 DM으로 보내요.",
};

/** 출결 설정 (FA-1, Figma `출결 설정 (FA-1 2차 초안)`, T19·T45·T58·T65·F169) */
export function SettingsPage({
  cohortId,
  changesOpen,
  onChangesOpen,
}: {
  cohortId: string;
  changesOpen: boolean;
  onChangesOpen: (open: boolean) => void;
}) {
  const access = useQuery(staffAccessQuery);
  const settings = useQuery(attendanceSettingsQuery(cohortId));
  const cohort = access.data?.cohorts.find((c) => c.id === cohortId);
  const title = cohort ? `${cohort.bootcamp_name} ${cohort.cohort_number}기` : "";

  if (settings.isPending || access.isPending)
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    );
  if (settings.isError) return <ErrorState onRetry={() => void settings.refetch()} />;
  const data = settings.data;
  const can = (code: string) => !!access.data && !!cohort && hasPermissionIn(access.data, code, cohort);
  return (
    <>
      <SettingsEditor
        // 저장하면 새 revision으로 폼을 다시 만든다
        key={data.revision}
        cohortId={cohortId}
        settings={data}
        canManage={can("attendance.settings.manage")}
        canManageBootcamp={!!access.data && managesBootcamp(access.data, data.bootcamp_id)}
        canTestDm={can("attendance.roster.manage")}
        onOpenChanges={() => onChangesOpen(true)}
      />
      <ChangesSheet cohortId={cohortId} title={title} open={changesOpen} onClose={() => onChangesOpen(false)} />
    </>
  );
}

/** 과정 알림 채널은 과정 단위로 저장해 과정 범위 권한이 있어야 한다 */
function managesBootcamp(access: StaffAccess, bootcampId: string): boolean {
  if (access.is_super_admin) return true;
  return access.permissions.some(
    (p) => p.code === "attendance.settings.manage" && (p.is_global || p.bootcamp_ids.includes(bootcampId)),
  );
}

function SettingsEditor({
  cohortId,
  settings,
  canManage,
  canManageBootcamp,
  canTestDm,
  onOpenChanges,
}: {
  cohortId: string;
  settings: AttendanceSettings;
  canManage: boolean;
  canManageBootcamp: boolean;
  canTestDm: boolean;
  onOpenChanges: () => void;
}) {
  const client = useQueryClient();
  const save = useSaveAttendanceSettings(cohortId);
  const saveBootcamp = useSaveBootcampChannel(cohortId);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<SettingsForm | null>(null);
  const initial = settingsForm(settings);
  const form = useForm<SettingsForm>({ resolver: zodResolver(settingsSchema), defaultValues: initial });
  const values = useWatch({ control: form.control }) as SettingsForm;
  const dirty = form.formState.isDirty;
  const pending = save.isPending || saveBootcamp.isPending;
  const showBar = canManage && (dirty || !settings.configured);
  const blocker = useBlocker({
    shouldBlockFn: () => dirty && !pending,
    enableBeforeUnload: () => dirty,
    withResolver: true,
  });

  // 하루 흐름: 고치는 중이면 입력이 멈춘 뒤 서버가 계산한 값 (T65)
  const fields = settingsFields(values);
  const fieldsKey = JSON.stringify(fields);
  const debouncedKey = useDebounced(fieldsKey, 400);
  const previewOn = dirty && timesValid(values);
  const preview = useQuery({
    ...dayGuidePreviewQuery(cohortId, JSON.parse(debouncedKey) as AttendanceSettingsFields),
    enabled: previewOn,
  });
  const previewError =
    previewOn && preview.isError
      ? errorMessage(preview.error instanceof ApiError ? preview.error.code : undefined, "시각을 확인해 주세요.")
      : null;
  const guide = dirty ? (preview.data ?? undefined) : settings.day_guide;
  const stale = dirty && (!previewOn || debouncedKey !== fieldsKey || preview.isFetching || preview.isError);

  const persist = async (v: SettingsForm) => {
    setError(null);
    const bootcampChanged = v.bootcampChannel !== initial.bootcampChannel;
    const cohortChanged =
      !settings.configured || JSON.stringify(settingsFields(v)) !== JSON.stringify(settingsFields(initial));
    try {
      if (bootcampChanged)
        await saveBootcamp.mutateAsync({ bootcampId: settings.bootcamp_id, channelId: v.bootcampChannel });
      if (cohortChanged) await save.mutateAsync({ ...settingsFields(v), revision: settings.revision });
      else await client.refetchQueries({ queryKey: attendanceSettingsQuery(cohortId).queryKey });
      form.reset(v);
      toast.success("출결 설정을 저장했어요");
    } catch (e) {
      setError(
        errorMessage(e instanceof ApiError ? e.code : undefined, "저장하지 못했어요. 잠시 후 다시 시도해 주세요."),
      );
    }
  };
  const onSubmit = form.handleSubmit((v) => {
    // 과정 알림 채널은 그 과정의 모든 기수가 함께 쓴다
    if (v.bootcampChannel !== initial.bootcampChannel) setConfirm(v);
    else void persist(v);
  });

  return (
    <div className={cn("flex flex-col gap-6", showBar && "pb-4")}>
      <PageHeader
        icon={SlidersHorizontal}
        title="출결 설정"
        meta={
          settings.updated_at ? (
            <span className="inline-flex items-center gap-1">
              <CircleCheck aria-hidden className="size-3.5 text-success-text" />
              마지막 저장 {formatKst(settings.updated_at, "M월 d일 HH:mm")}
            </span>
          ) : (
            <span>아직 저장하지 않았어요</span>
          )
        }
      />
      {!settings.configured ? (
        <Alert
          title="아직 저장하지 않은 기수예요"
          description="기본값을 확인하고 저장하면 이 기수의 출결 기록과 알림이 이 기준을 따라요."
        />
      ) : null}
      {error ? <Alert variant="error" title={error} /> : null}

      <div className="grid grid-cols-[minmax(0,1fr)_22rem] items-start gap-6">
        <form id={FORM_ID} aria-label="출결 설정" noValidate onSubmit={(e) => void onSubmit(e)}>
          <fieldset disabled={!canManage} className="flex min-w-0 flex-col gap-6">
            <ScheduleCard form={form} previewError={previewError} />
            <BreakCard form={form} dailyBreak={guide?.daily_break_limit_minutes} stale={stale} />
            <ClosedDaysCard form={form} />
            <AlertsCard form={form} settings={settings} cohortId={cohortId} canTestDm={canTestDm} />
            <ChannelsCard
              form={form}
              settings={settings}
              cohortId={cohortId}
              dirty={dirty}
              canManageBootcamp={canManageBootcamp}
            />
          </fieldset>
        </form>
        <div className="sticky top-20 flex flex-col gap-6">
          <ReadinessCard cohortId={cohortId} />
          <DayFlowCard
            guide={guide}
            classDays={daysLabel(values.classDays)}
            entry={values.entry}
            exit={values.exit}
            lunchStart={values.lunchStart}
            lunchEnd={values.lunchEnd}
            lateGrace={values.lateGrace}
            breakLimit={Number(values.breakLimit)}
            stale={stale}
          />
          <ChangesCard updatedAt={settings.updated_at} onOpen={onOpenChanges} />
        </div>
      </div>

      {showBar ? (
        <SaveBar
          dirty={dirty}
          message={dirty ? undefined : "기본값으로 저장하면 이 기수에 출결 기준이 적용돼요"}
          canSave={canManage && (dirty || !settings.configured) && !pending}
          pending={pending}
          onReset={() => form.reset()}
          form={FORM_ID}
        />
      ) : null}
      <BootcampChannelConfirm
        open={!!confirm}
        onCancel={() => setConfirm(null)}
        onConfirm={() => {
          const v = confirm;
          setConfirm(null);
          if (v) void persist(v);
        }}
      />
      <DiscardDialog blocker={blocker} />
    </div>
  );
}

function daysLabel(days: number[]): string {
  const sorted = [...days].sort();
  const key = sorted.join(",");
  if (key === "1,2,3,4,5") return "평일";
  if (key === "1,2,3,4,5,6,7") return "매일";
  return sorted.map((d) => WEEKDAYS[d - 1]).join("·") || "요일 없음";
}

/** 설정 한 줄 + `?` 설명 (공용 SettingRow에는 설명 칸이 없어 화면 안에 둔다) */
function Row({
  title,
  help,
  description,
  error,
  children,
}: {
  title: string;
  help?: string;
  description?: ReactNode;
  error?: string | null;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4 md:px-6">
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex items-center gap-1.5 text-body-strong text-foreground">
          {title}
          {help ? <HelpTip label={title}>{help}</HelpTip> : null}
        </span>
        {description ? <span className="text-body-sm text-muted-foreground">{description}</span> : null}
        {error ? <span className="text-caption text-destructive-text">{error}</span> : null}
      </div>
      <div className="flex shrink-0 items-center gap-2">{children}</div>
    </div>
  );
}

function TimeInput({ form, name, label }: { form: UseFormReturn<SettingsForm>; name: TimeField; label: string }) {
  return (
    <Input
      aria-label={label}
      inputMode="numeric"
      placeholder="HH:MM"
      maxLength={5}
      className="w-20 text-center tabular-nums"
      aria-invalid={!!form.formState.errors[name]}
      {...form.register(name)}
    />
  );
}
type TimeField = "entry" | "exit" | "lunchStart" | "lunchEnd";

function ScheduleCard({ form, previewError }: { form: UseFormReturn<SettingsForm>; previewError: string | null }) {
  const errors = form.formState.errors;
  const timeError = (a: TimeField, b: TimeField) => errors[a]?.message ?? errors[b]?.message;
  const exit = useWatch({ control: form.control, name: "exit" });
  return (
    <SectionCard rows icon={CalendarClock} title="수업 일정" description="출결을 보는 요일과 하루 시간이에요.">
      <Row title="수업 요일" error={errors.classDays?.message}>
        <Controller
          control={form.control}
          name="classDays"
          render={({ field }) => (
            <div role="group" aria-label="수업 요일" className="flex gap-1.5">
              {WEEKDAYS.map((label, i) => {
                const day = i + 1;
                const on = field.value.includes(day);
                return (
                  <button
                    key={label}
                    type="button"
                    aria-pressed={on}
                    onClick={() =>
                      field.onChange(on ? field.value.filter((d) => d !== day) : [...field.value, day].sort())
                    }
                    className={cn(
                      "inline-flex size-9 items-center justify-center rounded-full border text-body-sm outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-60",
                      on
                        ? "border-primary bg-primary text-primary-foreground"
                        : "border-border bg-card text-muted-foreground hover:bg-muted",
                    )}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
          )}
        />
      </Row>
      <Row title="수업 시간" help={HELP.classTime} error={timeError("entry", "exit") ?? previewError}>
        <TimeInput form={form} name="entry" label="수업 시작" />
        <span className="text-muted-foreground">~</span>
        <TimeInput form={form} name="exit" label="수업 종료" />
      </Row>
      <Row title="점심" help={HELP.lunch} error={timeError("lunchStart", "lunchEnd")}>
        <TimeInput form={form} name="lunchStart" label="점심 시작" />
        <span className="text-muted-foreground">~</span>
        <TimeInput form={form} name="lunchEnd" label="점심 끝" />
      </Row>
      <Row title="퇴실 마감" help={HELP.checkout}>
        <Controller
          control={form.control}
          name="checkoutDeadline"
          render={({ field }) => (
            <Select value={String(field.value)} onValueChange={(v) => field.onChange(Number(v))}>
              <SelectTrigger aria-label="퇴실 마감" className="w-48">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {checkoutOptions(field.value).map((m) => (
                  <SelectItem key={m} value={String(m)}>
                    종료 후 {m}분 · {/^\d\d:\d\d$/.test(exit) ? addMinutes(exit, m) : "-"}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        />
      </Row>
    </SectionCard>
  );
}

function BreakCard({
  form,
  dailyBreak,
  stale,
}: {
  form: UseFormReturn<SettingsForm>;
  dailyBreak: number | undefined;
  stale: boolean;
}) {
  return (
    <SectionCard rows icon={Coffee} title="ZEP·휴식 기준" description="ZEP 입실과 카메라 OFF를 보는 기준이에요.">
      <Row title="ZEP 미입실 유예" help={HELP.zepGrace} error={form.formState.errors.lateGrace?.message}>
        <Input
          type="number"
          aria-label="ZEP 미입실 유예"
          min={0}
          max={600}
          className="w-20 text-right tabular-nums"
          {...form.register("lateGrace", { valueAsNumber: true })}
        />
        <span className="text-body-sm text-muted-foreground">분</span>
      </Row>
      <Row title="1회 휴식 제한" help={HELP.breakLimit}>
        <Controller
          control={form.control}
          name="breakLimit"
          render={({ field }) => (
            <Segmented
              label="1회 휴식 제한"
              value={field.value}
              onChange={field.onChange}
              options={(["10", "15", "20", "25", "30"] as const).map((v) => ({ value: v, label: `${v}분` }))}
              className="w-80"
            />
          )}
        />
      </Row>
      <Row title="1일 휴식 제한" help={HELP.dailyBreak}>
        <Badge variant="secondary">자동 계산</Badge>
        <span
          aria-label="1일 휴식 제한"
          className={cn("w-16 text-right text-body-strong text-foreground tabular-nums", stale && "opacity-50")}
        >
          {dailyBreak === undefined ? "-" : `${dailyBreak}분`}
        </span>
      </Row>
    </SectionCard>
  );
}

function ClosedDaysCard({ form }: { form: UseFormReturn<SettingsForm> }) {
  return (
    <Controller
      control={form.control}
      name="closedDays"
      render={({ field }) => (
        <SectionCard
          icon={CalendarOff}
          title="휴강일"
          help={HELP.closedDays}
          description="법정공휴일은 따로 넣지 않아도 돼요."
          action={<ClosedDaysAdd value={field.value} onChange={field.onChange} />}
        >
          <ClosedDayChips value={field.value} onChange={field.onChange} />
        </SectionCard>
      )}
    />
  );
}

function AlertsCard({
  form,
  settings,
  cohortId,
  canTestDm,
}: {
  form: UseFormReturn<SettingsForm>;
  settings: AttendanceSettings;
  cohortId: string;
  canTestDm: boolean;
}) {
  const staff = [
    ...settings.alert_staff.assistants.map((s) => ({ ...s, role: "조교" })),
    ...settings.alert_staff.managers.map((s) => ({ ...s, role: "매니저" })),
  ];
  const toggle = (name: "slackAlerts" | "studentDm", label: string, description: string) => (
    <Row title={label} description={description}>
      <Controller
        control={form.control}
        name={name}
        render={({ field }) => <Switch aria-label={label} checked={field.value} onCheckedChange={field.onChange} />}
      />
    </Row>
  );
  return (
    <SectionCard rows icon={Bell} title="알림" description="확인이 필요한 출결을 알리는 방법이에요.">
      {toggle("slackAlerts", "Slack 운영진 알림", "과정 알림 채널 · 즉시 알림 + 매일 08:00 요약")}
      {toggle("studentDm", "수강생 Discord DM", "수강생 본인에게 정해진 문구로 바로 알려요")}
      <Row title="알림 담당" help={HELP.staff}>
        {staff.length ? (
          <ul aria-label="알림 담당" className="flex max-w-90 flex-wrap justify-end gap-1.5">
            {staff.map((s) => (
              <li
                key={`${s.role}-${s.employee_id}`}
                title={s.slack_member_id ? undefined : "Slack 멤버 ID가 없어 태그하지 못해요"}
                className={cn(
                  "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-body-sm",
                  s.slack_member_id
                    ? "border-border bg-muted text-foreground"
                    : "border-destructive/50 bg-destructive/5 text-destructive-text",
                )}
              >
                {s.slack_member_id ? null : <TriangleAlert aria-label="Slack ID 없음" className="size-3.5" />}
                <span className="text-caption text-muted-foreground">{s.role}</span>
                {s.name}
              </li>
            ))}
          </ul>
        ) : (
          <span className="text-body-sm text-muted-foreground">담당 조교·매니저가 없어요</span>
        )}
      </Row>
      {canTestDm ? <TestDmRow cohortId={cohortId} /> : null}
    </SectionCard>
  );
}

function TestDmRow({ cohortId }: { cohortId: string }) {
  const send = useSendTestDm(cohortId);
  const [template, setTemplate] = useState<DmTemplate>("NO_ENTRY");
  return (
    <Row title="시험 DM" help={HELP.testDm}>
      <Select value={template} onValueChange={(v) => setTemplate(v as DmTemplate)}>
        <SelectTrigger aria-label="시험 DM 문구" className="w-56">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {DM_TEMPLATES.map((t) => (
            <SelectItem key={t.value} value={t.value}>
              {t.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Button
        type="button"
        variant="outline"
        disabled={send.isPending}
        onClick={() =>
          send.mutate(template, {
            onSuccess: (r) =>
              r.sent
                ? toast.success("내 디스코드 DM으로 보냈어요")
                : toast.info("디스코드 발송이 꺼져 있어 보내지 않았어요"),
            onError: (e) => toast.error(errorMessage(e instanceof ApiError ? e.code : undefined, "보내지 못했어요.")),
          })
        }
      >
        <Send aria-hidden />
        보내기
      </Button>
    </Row>
  );
}

function ChannelsCard({
  form,
  settings,
  cohortId,
  dirty,
  canManageBootcamp,
}: {
  form: UseFormReturn<SettingsForm>;
  settings: AttendanceSettings;
  cohortId: string;
  dirty: boolean;
  canManageBootcamp: boolean;
}) {
  const create = useCreateChannel(cohortId);
  const make = (target: Parameters<typeof create.mutate>[0], after: string) =>
    create.mutate(target, {
      onSuccess: (r) => toast.success(`# ${r.channel_name} 채널을 만들었어요`, { description: after }),
      onError: (e) => toast.error(errorMessage(e instanceof ApiError ? e.code : undefined, "채널을 만들지 못했어요.")),
    });
  // 만들기는 저장된 값 기준이라 고치는 중에는 막는다
  const createHint = dirty ? "저장한 뒤 만들 수 있어요" : undefined;
  return (
    <SectionCard rows icon={Hash} title="연결 채널" description="봇이 들어간 Slack 채널에서 골라요.">
      <Row title="ZEP 로그 채널" description="이 기수의 ZEP 입퇴실·카메라 로그가 올라오는 채널">
        <Controller
          control={form.control}
          name="zepChannel"
          render={({ field }) => (
            <ChannelPicker
              label="ZEP 로그 채널"
              value={field.value}
              suggestion={settings.channel_suggestions.zep_log}
              onChange={field.onChange}
            />
          )}
        />
        {!settings.zep_log_channel_id ? (
          <Button
            type="button"
            variant="outline"
            title={createHint}
            disabled={dirty || create.isPending || !settings.channel_suggestions.zep_log}
            onClick={() =>
              make({ kind: "zep", revision: settings.revision }, "ZEP 로그가 이 채널로 오도록 ZEP에서 연결해 주세요.")
            }
          >
            만들기
          </Button>
        ) : null}
      </Row>
      <Row
        title="과정 알림 채널"
        description={
          canManageBootcamp
            ? "과정의 모든 기수가 함께 써요"
            : "과정의 모든 기수가 함께 써요 · 과정 권한이 있어야 바꿀 수 있어요"
        }
      >
        <Controller
          control={form.control}
          name="bootcampChannel"
          render={({ field }) => (
            <ChannelPicker
              label="과정 알림 채널"
              value={field.value}
              suggestion={settings.channel_suggestions.bootcamp_alert}
              onChange={field.onChange}
              disabled={!canManageBootcamp}
            />
          )}
        />
        {!settings.bootcamp_slack_channel_id && canManageBootcamp ? (
          <Button
            type="button"
            variant="outline"
            title={createHint}
            disabled={dirty || create.isPending || !settings.channel_suggestions.bootcamp_alert}
            onClick={() => make({ kind: "bootcamp", bootcampId: settings.bootcamp_id }, "과정 운영진을 초대했어요.")}
          >
            만들기
          </Button>
        ) : null}
      </Row>
    </SectionCard>
  );
}

function BootcampChannelConfirm({
  open,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={(o) => (o ? undefined : onCancel())}>
      <DialogContent className="flex max-w-110 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">과정 알림 채널을 바꿀까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          과정 알림 채널은 이 과정의 모든 기수에 함께 적용돼요. 다른 기수의 출결 알림도 새 채널로 가요.
        </DialogDescription>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onCancel}>
            취소
          </Button>
          <Button onClick={onConfirm}>바꾸고 저장</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

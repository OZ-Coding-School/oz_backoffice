import { useQuery } from "@tanstack/react-query";
import { Ellipsis, Play, Plus } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { PanelRow } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { errorText } from "@/features/admin-org/text";
import { hasPermission, hasPermissionIn, staffAccessQuery, type StaffAccess } from "@/features/staff/api";
import { CohortChooser } from "@/features/staff/components/cohort-picker";
import { pickableCohorts } from "@/features/staff/current-cohort";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { channelsQuery, cohortLabel, guildsQuery, useGuildNames } from "../api";
import {
  executionQuery,
  isRunning,
  progressOf,
  progressText,
  resultLines,
  useDeleteTarget,
  useRunTask,
  useSaveGuildTarget,
  useSaveTarget,
  type TargetUpsert,
} from "../bot-task-targets";
import { FAILURE_CATEGORY_LABELS, type BotTaskDetail, type GuildTarget, type TaskTarget } from "../bot-tasks";
import { ExecutionBadge, TargetStatusBadge } from "./bot-task-parts";
import { ValueInput } from "./template-preview";

const MANAGE = "discord.task.manage";
const TASK_CHANNEL = "__task__";
const dayTime = (at: string) => formatKst(at, "yyyy. M. d. (EEE) HH:mm");

interface CohortRef {
  id: string;
  bootcamp_id: string;
  bootcamp_name: string;
  cohort_number: number;
}

const globalManage = (a: StaffAccess | undefined) =>
  !!a && (a.is_super_admin || a.permissions.some((p) => p.code === MANAGE && p.is_global));

/**
 * 대상 탭 (F128): 카드 안에서 켜고 끄기·[수정]·⋯ 빼기·[실행].
 * 기수 대상은 점선 카드 [대상 기수 추가]로 기수를 더하고, 수료생 작업은 서버 카드 하나.
 */
export function TargetsTab({ task: t }: { task: BotTaskDetail }) {
  const access = useQuery(staffAccessQuery);
  const [adding, setAdding] = useState<CohortRef | null>(null);
  if (t.target_type === "ALUMNI") {
    return t.guild_target ? (
      <GuildTargetCard task={t} target={t.guild_target} canManage={globalManage(access.data)} />
    ) : (
      <p className="text-body text-muted-foreground">대상 서버가 없어요.</p>
    );
  }
  const a = access.data;
  const taken = new Set([...t.targets.map((g) => g.cohort.id), ...(adding ? [adding.id] : [])]);
  const addable = a
    ? pickableCohorts(a.cohorts).filter(
        (c) =>
          !taken.has(c.id) &&
          hasPermissionIn(a, MANAGE, c) &&
          (!t.template_cohort_id || c.id === t.template_cohort_id) &&
          (!t.template_bootcamp_id || c.bootcamp_id === t.template_bootcamp_id),
      )
    : [];
  return (
    <div className="flex flex-col gap-3">
      {addable.length && !adding ? (
        <div className="flex flex-col gap-1.5 rounded-xl border border-dashed border-primary/40 bg-sidebar-accent/40 p-3">
          <span className="flex items-center gap-1.5 text-body-strong text-sidebar-accent-foreground">
            <Plus aria-hidden className="size-4" />
            대상 기수 추가
          </span>
          <CohortChooser
            cohorts={addable}
            value={undefined}
            onPick={(c) => (c ? setAdding(c) : undefined)}
            variant="field"
            label="대상 기수 추가"
            remember={false}
            className="w-80"
          />
          {t.template_cohort_id || t.template_bootcamp_id ? (
            <span className="text-caption text-muted-foreground">템플릿 범위 안의 기수만 고를 수 있어요.</span>
          ) : null}
        </div>
      ) : null}
      {adding ? (
        <ul aria-label="새 대상 기수">
          <CohortTargetCard task={t} cohort={adding} target={null} canManage onDone={() => setAdding(null)} />
        </ul>
      ) : null}
      {t.targets.length ? (
        <ul aria-label="대상 기수" className="flex flex-col gap-3">
          {t.targets.map((g) => (
            <CohortTargetCard
              key={g.id}
              task={t}
              cohort={g.cohort}
              target={g}
              canManage={!!a && hasPermissionIn(a, MANAGE, g.cohort)}
            />
          ))}
        </ul>
      ) : adding ? null : (
        <p className="text-body text-muted-foreground">대상 기수가 없어요. 기수를 더하면 그 기수에 실행해요.</p>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ 기수 카드

function CohortTargetCard({
  task: t,
  cohort,
  target: g,
  canManage,
  onDone,
}: {
  task: BotTaskDetail;
  cohort: CohortRef;
  /** null이면 새로 더하는 기수 (편집 모양으로 시작) */
  target: TaskTarget | null;
  canManage: boolean;
  onDone?: () => void;
}) {
  const message = t.task_type === "RESERVATION_MESSAGE";
  const name = cohortLabel(cohort);
  const [editing, setEditing] = useState(!g);
  const [running, setRunning] = useState(false);
  const [removing, setRemoving] = useState(false);
  const save = useSaveTarget(t.id);
  const values = Object.entries(g?.message_values ?? {});
  const guild = useCohortGuild(cohort.id);
  const channels = useTextChannels(guild);

  const toggle = async (on: boolean) => {
    try {
      await save.mutateAsync({ cohortId: cohort.id, body: { is_active: on } });
      toast.success(`${name}을(를) ${on ? "켰어요" : "껐어요"}`);
    } catch (e) {
      toast.error(errorText(e));
    }
  };

  return (
    <li
      aria-label={name}
      className={cn(
        "flex flex-col gap-3 rounded-xl border border-border bg-card p-4",
        g && !g.is_active && !editing && "opacity-80",
      )}
    >
      <div className="flex items-center gap-2">
        <span className="text-body-strong text-foreground">{name}</span>
        {g ? <TargetStatusBadge status={g.status} /> : <Badge variant="info">새 대상</Badge>}
        {g && !g.is_active ? <Badge variant="secondary">꺼짐</Badge> : null}
        <span className="flex-1" />
        {g && canManage && !editing ? (
          <>
            <Switch
              aria-label={`${name} 켜기`}
              checked={g.is_active}
              disabled={save.isPending}
              onCheckedChange={(on) => void toggle(on)}
            />
            <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
              수정
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="sm" aria-label={`${name} 더보기`} className="px-2">
                  <Ellipsis />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="min-w-32">
                <DropdownMenuItem className="text-destructive-text" onSelect={() => setRemoving(true)}>
                  대상에서 빼기
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        ) : null}
      </div>

      {editing ? (
        <TargetEditor
          task={t}
          name={name}
          target={g}
          channels={channels}
          onCancel={() => (g ? setEditing(false) : onDone?.())}
          onSave={async (body) => {
            await save.mutateAsync({ cohortId: cohort.id, body });
            toast.success(g ? `${name} 대상을 저장했어요` : `${name}을(를) 대상에 더했어요`);
            if (g) setEditing(false);
            else onDone?.();
          }}
        />
      ) : g ? (
        <>
          <dl className="grid grid-cols-[minmax(112px,max-content)_minmax(0,1fr)] gap-x-8 gap-y-1.5 text-body">
            <Row label="다음 실행">
              {g.next_send_at ? <span className="tabular-nums">{dayTime(g.next_send_at)}</span> : <Muted>없음</Muted>}
            </Row>
            <Row label="마지막 실행">
              <LastExecution target={g} />
            </Row>
            {message ? (
              <Row label="보낼 채널">
                <ChannelName id={g.target_channel_id} channels={channels} fallback={t.target_channel_name} />
              </Row>
            ) : (
              <Row label="결과 채널">
                {g.result_disabled ? (
                  <Muted>남기지 않음</Muted>
                ) : (
                  <ChannelName id={g.target_channel_id} channels={channels} fallback={t.result_channel_name} />
                )}
              </Row>
            )}
            {values.length ? (
              <Row label="기수별 값">
                <span className="flex flex-col gap-0.5">
                  {values.map(([k, v]) => (
                    <span key={k} className="break-all">
                      <span className="text-muted-foreground">{`{${k}}`}</span> {v}
                    </span>
                  ))}
                </span>
              </Row>
            ) : null}
          </dl>
          {canManage ? (
            <div className="flex justify-end">
              <Button variant="outline" size="sm" onClick={() => setRunning(true)}>
                <Play aria-hidden />
                실행
              </Button>
            </div>
          ) : null}
        </>
      ) : null}

      {running && g ? (
        <RunDialog
          task={t}
          name={name}
          cohortId={cohort.id}
          off={!g.is_active || !t.is_active}
          onClose={() => setRunning(false)}
        />
      ) : null}
      {removing ? <RemoveDialog task={t} cohortId={cohort.id} name={name} onClose={() => setRemoving(false)} /> : null}
    </li>
  );
}

/** 카드 안 편집 (F128): 메시지는 기수별 값·보낼 채널, 역할부여는 결과 남기지 않기·결과 채널 */
function TargetEditor({
  task: t,
  name,
  target: g,
  channels,
  onCancel,
  onSave,
}: {
  task: BotTaskDetail;
  name: string;
  target: TaskTarget | null;
  channels: TextChannels;
  onCancel: () => void;
  onSave: (body: TargetUpsert) => Promise<void>;
}) {
  const id = useId();
  const message = t.task_type === "RESERVATION_MESSAGE";
  const variables = message ? t.message_variables.filter((v) => v.input === "COHORT") : [];
  const [values, setValues] = useState<Record<string, string>>(g?.message_values ?? {});
  const [channelId, setChannelId] = useState<string | null>(g?.target_channel_id ?? null);
  const [noResult, setNoResult] = useState(g?.result_disabled ?? false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const missing = variables.filter((v) => !v.default && !values[v.name]?.trim()).map((v) => v.name);
  const submit = async () => {
    if (missing.length) {
      setError(`기수별 값을 입력하세요: ${missing.join(", ")}`);
      return;
    }
    setError(null);
    setPending(true);
    try {
      const kept = Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim()));
      await onSave({
        is_active: g?.is_active ?? true,
        channel_id: !message && noResult ? null : channelId,
        ...(message ? { values: Object.keys(kept).length ? kept : null } : { result_disabled: noResult }),
      });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setPending(false);
    }
  };

  return (
    <form
      aria-label={`${name} 대상 수정`}
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
      className="flex flex-col gap-3"
    >
      {variables.map((v) => (
        <PanelRow key={v.name} label={v.name} {...(v.description ? { help: v.description } : {})}>
          <span className="flex items-center gap-2">
            <ValueInput
              variable={v}
              value={values[v.name] ?? ""}
              onChange={(value) => setValues((x) => ({ ...x, [v.name]: value }))}
            />
            {v.default ? <span className="shrink-0 text-caption text-muted-foreground">기본 {v.default}</span> : null}
          </span>
        </PanelRow>
      ))}
      {!message ? (
        <PanelRow
          label="결과 남기기"
          htmlFor={`${id}-result`}
          help="끄면 이 기수의 역할부여 결과를 채널에 남기지 않아요."
        >
          <Switch id={`${id}-result`} checked={!noResult} onCheckedChange={(on) => setNoResult(!on)} />
        </PanelRow>
      ) : null}
      {message || !noResult ? (
        <PanelRow
          label={message ? "보낼 채널" : "결과 채널"}
          help="비워 두면 작업에 적은 채널 이름으로 찾아요. 그 기수 서버의 텍스트 채널만 고를 수 있어요."
        >
          <ChannelSelect
            label={message ? "보낼 채널" : "결과 채널"}
            value={channelId}
            onChange={setChannelId}
            channels={channels}
            fallback={message ? t.target_channel_name : t.result_channel_name}
          />
        </PanelRow>
      ) : null}
      {error ? <Alert variant="error" title={error} /> : null}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
          취소
        </Button>
        <Button type="submit" size="sm" disabled={pending}>
          {g ? "저장" : "대상에 더하기"}
        </Button>
      </div>
    </form>
  );
}

// ------------------------------------------------------------------ 수료생 서버 카드

function GuildTargetCard({
  task: t,
  target: g,
  canManage,
}: {
  task: BotTaskDetail;
  target: GuildTarget;
  canManage: boolean;
}) {
  const names = useGuildNames();
  const name = names?.get(g.guild_id) ?? `수료생 서버 (${g.guild_id})`;
  const save = useSaveGuildTarget(t.id);
  const channels = useTextChannels(g.guild_id);
  const [editing, setEditing] = useState(false);
  const [running, setRunning] = useState(false);
  const [channelId, setChannelId] = useState<string | null>(g.target_channel_id);
  const [noResult, setNoResult] = useState(g.result_disabled);
  const [error, setError] = useState<string | null>(null);

  const toggle = async (on: boolean) => {
    try {
      await save.mutateAsync({ is_active: on });
      toast.success(`${name}을(를) ${on ? "켰어요" : "껐어요"}`);
    } catch (e) {
      toast.error(errorText(e));
    }
  };
  const submit = async () => {
    setError(null);
    try {
      await save.mutateAsync({ result_disabled: noResult, channel_id: noResult ? null : channelId });
      toast.success("대상 서버를 저장했어요");
      setEditing(false);
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <div
      aria-label={name}
      className={cn(
        "flex flex-col gap-3 rounded-xl border border-border bg-card p-4",
        !g.is_active && !editing && "opacity-80",
      )}
    >
      <div className="flex items-center gap-2">
        <span className="text-body-strong text-foreground">{name}</span>
        {g.is_active ? null : <Badge variant="secondary">꺼짐</Badge>}
        <span className="flex-1" />
        {canManage && !editing ? (
          <>
            <Switch
              aria-label={`${name} 켜기`}
              checked={g.is_active}
              disabled={save.isPending}
              onCheckedChange={(on) => void toggle(on)}
            />
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setChannelId(g.target_channel_id);
                setNoResult(g.result_disabled);
                setEditing(true);
              }}
            >
              수정
            </Button>
          </>
        ) : null}
      </div>
      {editing ? (
        <form
          aria-label={`${name} 대상 수정`}
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
          className="flex flex-col gap-3"
        >
          <PanelRow label="결과 남기기" help="끄면 역할부여 결과를 채널에 남기지 않아요.">
            <Switch aria-label="결과 남기기" checked={!noResult} onCheckedChange={(on) => setNoResult(!on)} />
          </PanelRow>
          {noResult ? null : (
            <PanelRow label="결과 채널" help="비워 두면 작업에 적은 결과 채널 이름으로 찾아요.">
              <ChannelSelect
                label="결과 채널"
                value={channelId}
                onChange={setChannelId}
                channels={channels}
                fallback={t.result_channel_name}
              />
            </PanelRow>
          )}
          {error ? <Alert variant="error" title={error} /> : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" size="sm" onClick={() => setEditing(false)}>
              취소
            </Button>
            <Button type="submit" size="sm" disabled={save.isPending}>
              저장
            </Button>
          </div>
        </form>
      ) : (
        <>
          <dl className="grid grid-cols-[minmax(112px,max-content)_minmax(0,1fr)] gap-x-8 gap-y-1.5 text-body">
            <Row label="다음 실행">
              {g.next_send_at ? <span className="tabular-nums">{dayTime(g.next_send_at)}</span> : <Muted>없음</Muted>}
            </Row>
            <Row label="마지막 실행">
              <LastExecution target={g} />
            </Row>
            <Row label="결과 채널">
              {g.result_disabled ? (
                <Muted>남기지 않음</Muted>
              ) : (
                <ChannelName id={g.target_channel_id} channels={channels} fallback={t.result_channel_name} />
              )}
            </Row>
          </dl>
          {canManage ? (
            <div className="flex justify-end">
              <Button variant="outline" size="sm" onClick={() => setRunning(true)}>
                <Play aria-hidden />
                실행
              </Button>
            </div>
          ) : null}
        </>
      )}
      {running ? (
        <RunDialog
          task={t}
          name={name}
          cohortId={null}
          off={!g.is_active || !t.is_active}
          onClose={() => setRunning(false)}
        />
      ) : null}
    </div>
  );
}

// ------------------------------------------------------------------ 수동 실행

/**
 * 수동 실행 창 (F128): 역할부여는 dry run·닉네임 안내 DM, 메시지는 옵션 없음.
 * 실행하면 같은 창이 3초마다 상태·진행 단계를 보이고 끝나면 결과 요약. 창을 닫아도 실행은 계속된다.
 */
function RunDialog({
  task: t,
  name,
  cohortId,
  off,
  onClose,
}: {
  task: BotTaskDetail;
  name: string;
  cohortId: string | null;
  off: boolean;
  onClose: () => void;
}) {
  const role = t.task_type === "ROLE_AUTOMATION";
  const run = useRunTask(t.id);
  const [dryRun, setDryRun] = useState(false);
  const [notify, setNotify] = useState(false);
  const [executionId, setExecutionId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const start = async () => {
    setError(null);
    try {
      const e = await run.mutateAsync({
        cohortId,
        options: { dry_run: role && dryRun, notify_nickname: role && notify && !dryRun },
      });
      setExecutionId(e.id);
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">{`${name} 실행`}</DialogTitle>
        {executionId ? (
          <RunProgress id={executionId} onClose={onClose} />
        ) : (
          <>
            <DialogDescription className="text-body text-muted-foreground">
              {role
                ? `${t.name} 작업을 지금 실행해요. 수강생 상태에 맞춰 역할을 주고 빼요.`
                : `${t.name} 메시지를 지금 보내요.`}
            </DialogDescription>
            {off ? (
              <Alert variant="info" title="꺼진 대상이에요" description="정기 실행은 하지 않고 이번에만 실행해요." />
            ) : null}
            {role ? (
              <div className="flex flex-col gap-2.5">
                <CheckRow
                  checked={dryRun}
                  onChange={setDryRun}
                  label="dry run"
                  description="역할을 바꾸지 않고 매칭 결과만 봐요."
                />
                <CheckRow
                  checked={notify && !dryRun}
                  disabled={dryRun}
                  onChange={setNotify}
                  label="닉네임 안내 DM 보내기"
                  description="닉네임 형식이 맞지 않는 멤버에게 안내 DM을 보내요. dry run에서는 보내지 않아요."
                />
              </div>
            ) : null}
            {error ? <Alert variant="error" title={error} /> : null}
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={onClose}>
                취소
              </Button>
              <Button disabled={run.isPending} onClick={() => void start()}>
                {role && dryRun ? "dry run 실행" : role ? "실행" : "지금 보내기"}
              </Button>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function RunProgress({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useQuery(executionQuery(id));
  const e = q.data;
  const running = !e || isRunning(e.status);
  const progress = e ? progressOf(e) : null;
  const lines = e ? resultLines(e) : [];
  return (
    <>
      <DialogDescription className="text-body text-muted-foreground">
        {running ? "실행하고 있어요. 창을 닫아도 실행은 계속돼요." : "실행이 끝났어요."}
      </DialogDescription>
      <div aria-live="polite" className="flex flex-col gap-3 rounded-xl border border-border bg-muted/30 p-4">
        <div className="flex items-center gap-2">
          {e ? <ExecutionBadge status={e.status} /> : null}
          {e?.dry_run ? <Badge variant="outline">dry run</Badge> : null}
          {running ? <Spinner className="size-4" /> : null}
          {running && progress ? <span className="text-body text-foreground">{progressText(progress)}</span> : null}
        </div>
        {e && !running && lines.length ? (
          <dl
            aria-label="실행 결과"
            className="grid grid-cols-[minmax(112px,max-content)_minmax(0,1fr)] gap-x-8 gap-y-1.5 text-body"
          >
            {lines.map(([label, value]) => (
              <Row key={label} label={label}>
                <span className="tabular-nums">{value}</span>
              </Row>
            ))}
          </dl>
        ) : null}
        {e?.status === "FAILED" || e?.status === "CANCELED" ? (
          <p className="text-body text-foreground">
            {e.failure_category ? `${FAILURE_CATEGORY_LABELS[e.failure_category]} · ` : ""}
            {e.error_message ?? "실행하지 못했어요."}
          </p>
        ) : null}
        {q.isError ? <p className="text-body text-muted-foreground">진행 상태를 불러오지 못했어요.</p> : null}
      </div>
      <div className="flex justify-end">
        <Button variant={running ? "outline" : "primary"} onClick={onClose}>
          닫기
        </Button>
      </div>
    </>
  );
}

function CheckRow({
  checked,
  disabled = false,
  onChange,
  label,
  description,
}: {
  checked: boolean;
  disabled?: boolean;
  onChange: (on: boolean) => void;
  label: string;
  description: string;
}) {
  const id = useId();
  return (
    <div className={cn("flex items-start gap-2.5", disabled && "opacity-60")}>
      <Checkbox id={id} checked={checked} disabled={disabled} onCheckedChange={(v) => onChange(v === true)} />
      <label htmlFor={id} className="flex flex-col gap-0.5">
        <span className="text-body-strong text-foreground">{label}</span>
        <span className="text-caption text-muted-foreground">{description}</span>
      </label>
    </div>
  );
}

function RemoveDialog({
  task: t,
  cohortId,
  name,
  onClose,
}: {
  task: BotTaskDetail;
  cohortId: string;
  name: string;
  onClose: () => void;
}) {
  const remove = useDeleteTarget(t.id);
  const [error, setError] = useState<string | null>(null);
  const onConfirm = async () => {
    setError(null);
    try {
      await remove.mutateAsync(cohortId);
      toast.success(`${name}을(를) 대상에서 뺐어요`);
      onClose();
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">대상에서 뺄까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {name}에는 이 작업을 더 실행하지 않아요. 지난 실행 이력은 그대로 남아요. 대기·진행 중인 실행이 있으면 뺄 수
          없어요.
        </DialogDescription>
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button variant="destructive" disabled={remove.isPending} onClick={() => void onConfirm()}>
            빼기
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ------------------------------------------------------------------ 채널

interface TextChannels {
  /** 서버 채널을 볼 수 없음 (권한 없음·서버 없음) */
  unavailable: boolean;
  loading: boolean;
  groups: { id: string; name: string | null; channels: { id: string; name: string }[] }[];
}

/** 기수에 연결된 서버 ID (서버 조회 권한이 있을 때만) */
function useCohortGuild(cohortId: string): string | null {
  const access = useQuery(staffAccessQuery);
  const can = !!access.data && hasPermission(access.data, "discord.guild.read");
  const guilds = useQuery({ ...guildsQuery, enabled: can });
  return guilds.data?.find((g) => g.cohort?.id === cohortId)?.id ?? null;
}

/** 메시지를 보낼 수 있는 채널(텍스트·공지)을 카테고리별로 */
function useTextChannels(guildId: string | null): TextChannels {
  const access = useQuery(staffAccessQuery);
  const can = !!access.data && hasPermission(access.data, "discord.guild.read");
  const tree = useQuery({ ...channelsQuery(guildId ?? ""), enabled: can && !!guildId });
  if (!can || !guildId) return { unavailable: true, loading: false, groups: [] };
  const pick = (list: { id: string; name: string; type: string }[]) =>
    list.filter((c) => c.type === "TEXT" || c.type === "ANNOUNCEMENT").map((c) => ({ id: c.id, name: c.name }));
  const data = tree.data;
  return {
    unavailable: tree.isError,
    loading: tree.isPending,
    groups: data
      ? [
          { id: "none", name: null, channels: pick(data.uncategorized) },
          ...data.categories.map((c) => ({ id: c.id, name: c.name, channels: pick(c.channels) })),
        ].filter((c) => c.channels.length)
      : [],
  };
}

function ChannelSelect({
  label,
  value,
  onChange,
  channels,
  fallback,
}: {
  label: string;
  value: string | null;
  onChange: (id: string | null) => void;
  channels: TextChannels;
  fallback: string | null;
}) {
  const followText = `작업 채널 이름 따름${fallback ? ` (#${fallback})` : ""}`;
  const known = channels.groups.some((g) => g.channels.some((c) => c.id === value));
  return (
    <span className="flex flex-col gap-1">
      <Select
        value={value ?? TASK_CHANNEL}
        onValueChange={(v) => onChange(v === TASK_CHANNEL ? null : v)}
        disabled={channels.unavailable && !value}
      >
        <SelectTrigger aria-label={label} className="w-80">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={TASK_CHANNEL}>{followText}</SelectItem>
          {value && !known ? <SelectItem value={value}>{`채널 ID ${value}`}</SelectItem> : null}
          {channels.groups.map((g) => (
            <SelectGroup key={g.id}>
              {g.name ? <SelectLabel>{g.name}</SelectLabel> : null}
              {g.channels.map((c) => (
                <SelectItem key={c.id} value={c.id}>{`# ${c.name}`}</SelectItem>
              ))}
            </SelectGroup>
          ))}
        </SelectContent>
      </Select>
      {channels.unavailable ? (
        <span className="text-caption text-muted-foreground">서버 채널을 볼 수 없어 작업 채널 이름을 따라요.</span>
      ) : channels.loading ? (
        <span className="text-caption text-muted-foreground">채널을 불러오는 중이에요.</span>
      ) : null}
    </span>
  );
}

function ChannelName({
  id,
  channels,
  fallback,
}: {
  id: string | null;
  channels: TextChannels;
  fallback: string | null;
}) {
  if (!id) return <Muted>{fallback ? `작업 채널 이름 따름 (#${fallback})` : "작업 채널 이름 따름"}</Muted>;
  const found = channels.groups.flatMap((g) => g.channels).find((c) => c.id === id);
  return <span>{found ? `# ${found.name}` : `채널 ID ${id}`}</span>;
}

// ------------------------------------------------------------------ 공통

function LastExecution({ target: g }: { target: Pick<TaskTarget, "last_execution"> }) {
  if (!g.last_execution) return <Muted>없음</Muted>;
  return (
    <span className="flex items-center gap-2 tabular-nums">
      <ExecutionBadge status={g.last_execution.status} />
      {dayTime(g.last_execution.scheduled_at ?? g.last_execution.created_at ?? "")}
    </span>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="whitespace-nowrap text-muted-foreground">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}

function Muted({ children }: { children: ReactNode }) {
  return <span className="text-muted-foreground">{children}</span>;
}

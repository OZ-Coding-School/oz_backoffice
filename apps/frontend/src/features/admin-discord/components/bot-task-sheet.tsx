import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Segmented } from "@/components/ui/segmented";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { errorText } from "@/features/admin-org/text";
import { hasPermission, staffAccessQuery } from "@/features/staff/api";
import { formatKst, formatKstDayTime } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { cohortLabel, useGuildNames } from "../api";
import {
  FAILURE_CATEGORY_LABELS,
  KIND_LABELS,
  nextRunsQuery,
  scheduleSummary,
  STAGE_LABELS,
  taskExecutionsQuery,
  taskKind,
  taskQuery,
  useDeleteTask,
  useToggleTask,
  type BotTaskDetail,
  type GuildTarget,
  type TaskTarget,
} from "../bot-tasks";
import { ExecutionBadge, KindBadge, TargetStatusBadge } from "./bot-task-parts";
import type { BotTaskSheetTab, BotTasksSearch } from "./bot-tasks-page";
import { BodyView } from "./template-parts";
import { TemplatePreview } from "./template-preview";
import { BotTaskWizard } from "./bot-task-wizard";
import type { WizardStep } from "../task-draft";

const MANAGE = "discord.task.manage";
const BODY_MODES = [
  { value: "raw", label: "원문" },
  { value: "preview", label: "미리보기" },
] as const;
const dayTime = (at: string) => formatKst(at, "yyyy. M. d. (EEE) HH:mm");

/** 등록 위저드 패널 (F127) */
export function NewTaskSheet({
  step,
  onStep,
  onDone,
}: {
  step: WizardStep | undefined;
  onStep: (step: WizardStep) => void;
  onDone: (id?: number) => void;
}) {
  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onDone())}>
      <SheetContent aria-describedby={undefined} className="w-220">
        <BotTaskWizard step={step} onStep={onStep} onDone={onDone} />
      </SheetContent>
    </Sheet>
  );
}

/** 봇 작업 패널 (F126): 넓은 패널, 탭 정보 · 대상 · 최근 실행. 머리에 켜기/끄기·[삭제] */
export function BotTaskSheet({ id, search, onClose }: { id: number; search: BotTasksSearch; onClose: () => void }) {
  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-220">
        <TaskDetail key={id} id={id} search={search} onClose={onClose} />
      </SheetContent>
    </Sheet>
  );
}

function TaskDetail({ id, search, onClose }: { id: number; search: BotTasksSearch; onClose: () => void }) {
  const task = useQuery(taskQuery(id));
  const access = useQuery(staffAccessQuery);
  const canManage = !!access.data && hasPermission(access.data, MANAGE);
  const [deleting, setDeleting] = useState(false);
  const navigate = useNavigate();
  const goStep = (step: WizardStep | undefined) =>
    void navigate({ to: "/admin/discord/tasks", search: { ...search, step, tab: undefined } });

  if (task.isPending) {
    return (
      <>
        <PanelHead title="봇 작업" description="불러오는 중" onClose={onClose} />
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      </>
    );
  }
  if (task.isError) {
    const notFound = task.error instanceof ApiError && task.error.status === 404;
    return (
      <>
        <PanelHead title="봇 작업" description="봇 작업" onClose={onClose} />
        <div className="p-6">
          <ErrorState
            title={notFound ? "작업을 찾을 수 없어요" : "작업을 불러오지 못했어요"}
            {...(notFound ? { description: "삭제됐거나 볼 수 있는 범위 밖의 작업이에요." } : {})}
            {...(notFound ? {} : { onRetry: () => void task.refetch() })}
          />
        </div>
      </>
    );
  }
  const t = task.data;
  const kind = taskKind(t);
  if (search.step && canManage) {
    return <BotTaskWizard key={t.id} task={t} step={search.step} onStep={goStep} onDone={() => goStep(undefined)} />;
  }
  return (
    <>
      <PanelHead
        title={t.name}
        description={`봇 작업 · ${KIND_LABELS[kind]}`}
        badges={
          <>
            <KindBadge kind={kind} />
            <Badge variant={t.is_active ? "success" : "secondary"}>{t.is_active ? "켜짐" : "꺼짐"}</Badge>
          </>
        }
        actions={
          canManage ? (
            <div className="flex items-center gap-3">
              <ActiveSwitch task={t} />
              <Button variant="outline" size="sm" asChild>
                <Link to="/admin/discord/tasks" search={{ ...search, step: "schedule", tab: undefined }}>
                  수정
                </Link>
              </Button>
              <Button
                variant="outline"
                size="sm"
                className="border-destructive-text text-destructive-text hover:bg-destructive-subtle hover:text-destructive-text"
                onClick={() => setDeleting(true)}
              >
                삭제
              </Button>
            </div>
          ) : null
        }
        onClose={onClose}
      />
      <SheetTabs search={search} targetCount={t.target_type === "ALUMNI" ? 1 : t.targets.length} />
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
        {search.tab === "targets" ? (
          <TargetsTab task={t} />
        ) : search.tab === "executions" ? (
          <ExecutionsTab taskId={t.id} />
        ) : (
          <InfoTab task={t} />
        )}
      </div>
      {deleting ? <DeleteDialog task={t} onClose={() => setDeleting(false)} onDeleted={onClose} /> : null}
    </>
  );
}

const TABS: { value: BotTaskSheetTab | undefined; label: string }[] = [
  { value: undefined, label: "정보" },
  { value: "targets", label: "대상" },
  { value: "executions", label: "최근 실행" },
];

function SheetTabs({ search, targetCount }: { search: BotTasksSearch; targetCount: number }) {
  return (
    <nav aria-label="작업 패널" className="border-b border-border px-6">
      <ul className="flex gap-1">
        {TABS.map((t) => (
          <li key={t.label}>
            <Link
              to="/admin/discord/tasks"
              search={{ ...search, tab: t.value }}
              aria-current={search.tab === t.value ? "page" : undefined}
              aria-label={t.value === "targets" ? `${t.label} ${targetCount}` : t.label}
              className={cn(
                "-mb-px inline-flex h-10 items-center gap-1.5 border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                search.tab === t.value
                  ? "border-primary text-primary-text"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {t.label}
              {t.value === "targets" ? <span>{targetCount}</span> : null}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** 머리의 켜기/끄기: 끄면 정기 실행을 멈춘다 (대상별 켜짐은 그대로) */
function ActiveSwitch({ task: t }: { task: BotTaskDetail }) {
  const toggle = useToggleTask(t.id);
  return (
    <label className="inline-flex items-center gap-2 text-body text-foreground">
      <Switch
        checked={t.is_active}
        disabled={toggle.isPending}
        aria-label="작업 켜기"
        onCheckedChange={async (next) => {
          try {
            await toggle.mutateAsync(next);
            toast.success(next ? `${t.name} 작업을 켰어요` : `${t.name} 작업을 껐어요`);
          } catch (e) {
            toast.error(errorText(e));
          }
        }}
      />
      {t.is_active ? "켜짐" : "꺼짐"}
    </label>
  );
}

function Muted({ children }: { children: ReactNode }) {
  return <span className="text-muted-foreground">{children}</span>;
}

function InfoTab({ task: t }: { task: BotTaskDetail }) {
  const runs = useQuery(nextRunsQuery(t.id));
  const message = t.task_type === "RESERVATION_MESSAGE";
  const values = Object.entries(t.message_values ?? {});
  // 본문은 디스코드 메시지 미리보기가 먼저 (F123)
  const [bodyMode, setBodyMode] = useState<"raw" | "preview">("preview");
  return (
    <>
      <PanelSection title="기본 정보">
        <PanelRow label="종류">{KIND_LABELS[taskKind(t)]}</PanelRow>
        <PanelRow label="설명" top="text">
          {t.description ? <span className="font-normal whitespace-pre-wrap">{t.description}</span> : <Muted>—</Muted>}
        </PanelRow>
        <PanelRow label="등록일">{t.created_at ? formatKstDayTime(t.created_at) : "—"}</PanelRow>
        <PanelRow label="수정일">{t.updated_at ? formatKstDayTime(t.updated_at) : "—"}</PanelRow>
      </PanelSection>
      <PanelSection title="일정">
        <PanelRow label="반복" help="한국 시간 기준이에요.">
          {scheduleSummary(t, dayTime)}
        </PanelRow>
        <PanelRow
          label="다음 실행"
          top="text"
          help="일정만 보고 계산한 시각이에요. 기수마다 실제 실행 여부는 대상 탭의 다음 실행을 봐요."
        >
          {runs.isPending ? (
            <Spinner />
          ) : runs.data?.length ? (
            <ol aria-label="다음 실행" className="flex flex-col gap-0.5 font-normal tabular-nums">
              {runs.data.map((at) => (
                <li key={at}>{dayTime(at)}</li>
              ))}
            </ol>
          ) : (
            <Muted>없음</Muted>
          )}
        </PanelRow>
      </PanelSection>
      {message ? (
        <PanelSection title="메시지">
          <PanelRow label="보낼 채널">
            {t.target_channel_name ? `#${t.target_channel_name}` : <Muted>—</Muted>}
          </PanelRow>
          <PanelRow label="보내는 단계" help="기수가 이 단계일 때만 보내요.">
            {t.send_stages?.length ? t.send_stages.map((s) => STAGE_LABELS[s]).join(" · ") : <Muted>—</Muted>}
          </PanelRow>
          <PanelRow label="발송 종료일">
            {t.send_until ? formatKst(t.send_until, "yyyy. M. d.") : <Muted>없음</Muted>}
          </PanelRow>
          {values.length ? (
            <PanelRow label="작업 공통 값" top="text">
              <ul className="flex flex-col gap-0.5 font-normal">
                {values.map(([k, v]) => (
                  <li key={k} className="break-all">
                    <span className="text-muted-foreground">{`{${k}}`}</span> {v}
                  </li>
                ))}
              </ul>
            </PanelRow>
          ) : null}
        </PanelSection>
      ) : null}
      {message ? (
        <PanelSection
          title="본문"
          actions={
            t.message_body ? (
              <Segmented
                label="본문 보기"
                value={bodyMode}
                onChange={setBodyMode}
                options={BODY_MODES}
                className="w-44"
              />
            ) : null
          }
        >
          {!t.message_body ? (
            <Muted>—</Muted>
          ) : bodyMode === "preview" ? (
            <TemplatePreview
              key={runs.data?.[0] ?? "now"}
              defaultAt={runs.data?.[0] ?? null}
              scope={t.template_cohort_id ? "COHORT" : t.template_bootcamp_id ? "BOOTCAMP" : "ALL"}
              bootcampId={t.template_bootcamp_id}
              cohortId={t.template_cohort_id}
              body={t.message_body}
              variables={t.message_variables}
              cohortIds={t.targets.map((x) => x.cohort.id)}
              taskValues={t.message_values}
              targetValues={Object.fromEntries(t.targets.map((x) => [x.cohort.id, x.message_values]))}
            />
          ) : (
            <BodyView body={t.message_body} />
          )}
        </PanelSection>
      ) : (
        <PanelSection title="역할부여">
          <PanelRow label="결과 채널" help="실행 결과를 이 이름의 채널에 남겨요. 대상마다 끌 수 있어요.">
            {t.result_channel_name ? `#${t.result_channel_name}` : <Muted>—</Muted>}
          </PanelRow>
        </PanelSection>
      )}
    </>
  );
}

function TargetsTab({ task: t }: { task: BotTaskDetail }) {
  if (t.target_type === "ALUMNI") {
    return t.guild_target ? <GuildTargetCard target={t.guild_target} /> : <Muted>대상 서버가 없어요.</Muted>;
  }
  if (!t.targets.length) {
    return <p className="text-body text-muted-foreground">대상 기수가 없어요. 기수를 더하면 그 기수에 실행해요.</p>;
  }
  return (
    <ul aria-label="대상 기수" className="flex flex-col gap-3">
      {t.targets.map((target) => (
        <TargetCard key={target.id} target={target} message={t.task_type === "RESERVATION_MESSAGE"} />
      ))}
    </ul>
  );
}

function TargetCard({ target: g, message }: { target: TaskTarget; message: boolean }) {
  const values = Object.entries(g.message_values ?? {});
  return (
    <li
      aria-label={cohortLabel(g.cohort)}
      className={cn("flex flex-col gap-2 rounded-xl border border-border bg-card p-4", !g.is_active && "opacity-70")}
    >
      <div className="flex items-center gap-2">
        <span className="text-body-strong text-foreground">{cohortLabel(g.cohort)}</span>
        <TargetStatusBadge status={g.status} />
        {g.is_active ? null : <Badge variant="secondary">꺼짐</Badge>}
      </div>
      <dl className="grid grid-cols-[96px_minmax(0,1fr)] gap-x-3 gap-y-1 text-body">
        <dt className="text-muted-foreground">다음 실행</dt>
        <dd className="tabular-nums">{g.next_send_at ? dayTime(g.next_send_at) : <Muted>없음</Muted>}</dd>
        <dt className="text-muted-foreground">마지막 실행</dt>
        <dd className="flex items-center gap-2 tabular-nums">
          {g.last_execution ? (
            <>
              <ExecutionBadge status={g.last_execution.status} />
              {dayTime(g.last_execution.scheduled_at ?? g.last_execution.created_at ?? "")}
            </>
          ) : (
            <Muted>없음</Muted>
          )}
        </dd>
        {message ? (
          <>
            <dt className="text-muted-foreground">채널</dt>
            <dd>{g.target_channel_id ? `채널 ID ${g.target_channel_id}` : <Muted>작업의 채널 이름</Muted>}</dd>
          </>
        ) : (
          <>
            <dt className="text-muted-foreground">결과 채널</dt>
            <dd>{g.result_disabled ? <Muted>남기지 않음</Muted> : "작업의 결과 채널"}</dd>
          </>
        )}
        {values.length ? (
          <>
            <dt className="text-muted-foreground">기수별 값</dt>
            <dd className="flex flex-col gap-0.5">
              {values.map(([k, v]) => (
                <span key={k} className="break-all">
                  <span className="text-muted-foreground">{`{${k}}`}</span> {v}
                </span>
              ))}
            </dd>
          </>
        ) : null}
      </dl>
    </li>
  );
}

function GuildTargetCard({ target: g }: { target: GuildTarget }) {
  const names = useGuildNames();
  return (
    <div
      className={cn("flex flex-col gap-2 rounded-xl border border-border bg-card p-4", !g.is_active && "opacity-70")}
    >
      <div className="flex items-center gap-2">
        <span className="text-body-strong text-foreground">
          {names?.get(g.guild_id) ?? `수료생 서버 (${g.guild_id})`}
        </span>
        <Badge variant={g.is_active ? "success" : "secondary"}>{g.is_active ? "켜짐" : "꺼짐"}</Badge>
      </div>
      <dl className="grid grid-cols-[96px_minmax(0,1fr)] gap-x-3 gap-y-1 text-body">
        <dt className="text-muted-foreground">다음 실행</dt>
        <dd className="tabular-nums">{g.next_send_at ? dayTime(g.next_send_at) : <Muted>없음</Muted>}</dd>
        <dt className="text-muted-foreground">마지막 실행</dt>
        <dd className="flex items-center gap-2 tabular-nums">
          {g.last_execution ? (
            <>
              <ExecutionBadge status={g.last_execution.status} />
              {dayTime(g.last_execution.scheduled_at ?? g.last_execution.created_at ?? "")}
            </>
          ) : (
            <Muted>없음</Muted>
          )}
        </dd>
        <dt className="text-muted-foreground">결과 채널</dt>
        <dd>
          {g.result_disabled ? (
            <Muted>남기지 않음</Muted>
          ) : g.target_channel_id ? (
            `채널 ID ${g.target_channel_id}`
          ) : (
            "작업의 결과 채널"
          )}
        </dd>
      </dl>
    </div>
  );
}

function ExecutionsTab({ taskId }: { taskId: number }) {
  const list = useQuery(taskExecutionsQuery(taskId));
  if (list.isPending) {
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    );
  }
  if (list.isError) return <ErrorState onRetry={() => void list.refetch()} />;
  if (!list.data.items.length) return <p className="text-body text-muted-foreground">아직 실행한 적이 없어요.</p>;
  return (
    <div className="flex flex-col gap-2">
      <ul
        aria-label="최근 실행"
        className="flex flex-col divide-y divide-border rounded-xl border border-border bg-card"
      >
        {list.data.items.map((e) => (
          <li
            key={e.id}
            className="grid grid-cols-[150px_minmax(0,1fr)_150px_72px] items-center gap-3 px-4 py-2.5 text-body"
          >
            <span className="tabular-nums">{formatKst(e.scheduled_at ?? e.created_at ?? "", "MM.dd (EEE) HH:mm")}</span>
            <span className="flex min-w-0 items-center gap-2">
              <span className="truncate">{e.cohort ? cohortLabel(e.cohort) : "수료생 서버"}</span>
              {e.dry_run ? <Badge variant="outline">dry run</Badge> : null}
              {e.failure_category ? (
                <span className="truncate text-caption text-muted-foreground">
                  {FAILURE_CATEGORY_LABELS[e.failure_category]}
                </span>
              ) : null}
            </span>
            <span className="truncate text-caption text-muted-foreground">
              {e.execution_by === "USER" ? `수동${e.executed_by ? ` · ${e.executed_by.name}` : ""}` : "자동"}
            </span>
            <span className="justify-self-end">
              <ExecutionBadge status={e.status} />
            </span>
          </li>
        ))}
      </ul>
      <p className="text-caption text-muted-foreground">
        최근 {list.data.items.length}건{list.data.total > list.data.items.length ? ` / 전체 ${list.data.total}건` : ""}
      </p>
    </div>
  );
}

function DeleteDialog({
  task: t,
  onClose,
  onDeleted,
}: {
  task: BotTaskDetail;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const remove = useDeleteTask(t.id);
  const [error, setError] = useState<string | null>(null);
  const onConfirm = async () => {
    setError(null);
    try {
      await remove.mutateAsync();
      toast.success(`${t.name} 작업을 삭제했어요`);
      onDeleted();
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">작업을 삭제할까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {t.name} 작업과 대상·실행 이력을 함께 삭제해요. 대기·진행 중인 실행이 있으면 삭제할 수 없어요. 잠시 멈추려면
          삭제 대신 끄세요.
        </DialogDescription>
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button variant="destructive" disabled={remove.isPending} onClick={() => void onConfirm()}>
            삭제
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, LayoutTemplate } from "lucide-react";
import { useEffect, useRef } from "react";

import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { hasPermissionIn, staffAccessQuery } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";

import { discordKeys, type DiscordGuild } from "../api";
import {
  applicationQuery,
  applicationsQuery,
  isRunning,
  STATUS_LABELS,
  type ApplicationStatus,
  type ApplyStep,
  type TemplateApplication,
  type TemplateApplicationDetail,
} from "../guild-template-apply";
import { guildTemplateQuery } from "../guild-templates";
import { ApplyWizard } from "./guild-template-apply-wizard";
import { PlanItemList, PlanSummaryTiles } from "./guild-template-plan";

type Cohort = NonNullable<DiscordGuild["cohort"]>;

const STATUS_VARIANTS: Record<ApplicationStatus, BadgeProps["variant"]> = {
  PENDING: "secondary",
  IN_PROGRESS: "info",
  SUCCEEDED: "success",
  FAILED: "destructive",
};
const at = (v: string) => formatKst(v, "yyyy. M. d. (EEE) HH:mm");

export function ApplicationStatusBadge({ status }: { status: ApplicationStatus }) {
  return <Badge variant={STATUS_VARIANTS[status]}>{STATUS_LABELS[status]}</Badge>;
}

/**
 * 서버 패널 '템플릿' 탭 (FD-6c·F135): 기수 서버에만. 첫 화면은 적용 카드 + 적용 이력,
 * `?apply=`면 적용 위저드, `?application=`이면 그 적용의 진행·결과.
 */
export function GuildTemplatesTab({
  guild,
  cohort,
  apply,
  application,
  onApply,
  onApplication,
}: {
  guild: DiscordGuild;
  cohort: Cohort;
  apply: ApplyStep | undefined;
  application: string | undefined;
  /** 위저드 단계로 (없으면 위저드를 닫는다) */
  onApply: (step: ApplyStep | undefined) => void;
  /** 적용 상세로 (없으면 탭 첫 화면) */
  onApplication: (id: string | undefined) => void;
}) {
  const access = useQuery(staffAccessQuery);
  const canApply = !!access.data && hasPermissionIn(access.data, "discord.guild_template.manage", cohort);
  if (application) return <ApplicationView id={application} onBack={() => onApplication(undefined)} />;
  if (apply && canApply)
    return (
      <ApplyWizard
        guild={guild}
        cohort={cohort}
        step={apply}
        onStep={onApply}
        onCancel={() => onApply(undefined)}
        onApplied={onApplication}
      />
    );
  return <TabHome cohort={cohort} canApply={canApply} onApply={() => onApply("template")} onOpen={onApplication} />;
}

function TabHome({
  cohort,
  canApply,
  onApply,
  onOpen,
}: {
  cohort: Cohort;
  canApply: boolean;
  onApply: () => void;
  onOpen: (id: string) => void;
}) {
  const list = useInfiniteQuery(applicationsQuery(cohort.id));
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const total = list.data?.pages[0]?.total ?? 0;
  const runningOne = items.find((a) => isRunning(a.status));
  return (
    <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
      <PanelSection title="템플릿 적용" icon={LayoutTemplate}>
        <p className="text-body text-muted-foreground">
          서버 템플릿의 역할·카테고리·채널을 이 기수 서버에 만들거나 템플릿대로 맞춰요. 서버에 있는 다른 역할·채널은
          지우지 않아요.
        </p>
        {runningOne ? (
          <Alert
            variant="info"
            title={`${runningOne.template_name} 템플릿을 적용하고 있어요 (${runningOne.progress.done}/${runningOne.progress.total})`}
            description={
              <Button type="button" variant="outline" size="sm" className="mt-1" onClick={() => onOpen(runningOne.id)}>
                진행 보기
              </Button>
            }
          />
        ) : null}
        {canApply ? (
          <Button type="button" className="self-start" disabled={!!runningOne} onClick={onApply}>
            템플릿 적용
          </Button>
        ) : (
          <p className="text-caption text-muted-foreground">이 기수에 템플릿을 적용할 권한이 없어요.</p>
        )}
      </PanelSection>
      <PanelSection title={list.data ? `적용 이력 ${total}건` : "적용 이력"}>
        {list.isPending ? (
          <Spinner />
        ) : list.isError ? (
          <ErrorState onRetry={() => void list.refetch()} />
        ) : items.length === 0 ? (
          <p className="text-body text-muted-foreground">아직 적용한 템플릿이 없어요.</p>
        ) : (
          <>
            <ul aria-label="적용 이력" className="flex flex-col gap-2">
              {items.map((a) => (
                <ApplicationRow key={a.id} application={a} onOpen={() => onOpen(a.id)} />
              ))}
            </ul>
            {list.hasNextPage ? (
              <LoadMore
                loading={list.isFetchingNextPage}
                label="적용 이력을 더 불러오는 중…"
                onVisible={() => void list.fetchNextPage()}
              />
            ) : total > 1 ? (
              <p className="text-center text-caption text-muted-foreground">{`${total}건을 모두 봤어요`}</p>
            ) : null}
          </>
        )}
      </PanelSection>
    </div>
  );
}

function ApplicationRow({ application: a, onOpen }: { application: TemplateApplication; onOpen: () => void }) {
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        aria-label={`${a.template_name} 적용 ${STATUS_LABELS[a.status]}`}
        className="flex w-full items-center gap-3 rounded-xl border border-border bg-card px-4 py-3 text-left outline-none transition-colors hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring"
      >
        <span className="flex min-w-0 flex-1 flex-col gap-1">
          <span className="flex items-center gap-2">
            <span className="min-w-0 truncate text-body-strong text-foreground">{a.template_name}</span>
            <ApplicationStatusBadge status={a.status} />
          </span>
          <span className="text-caption text-muted-foreground tabular-nums">
            {[
              a.created_at ? at(a.created_at) : null,
              a.requested_by?.name ?? null,
              `생성 ${a.summary.create} · 변경 ${a.summary.update}`,
              a.failed ? `실패 ${a.failed}` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </span>
        <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      </button>
    </li>
  );
}

/** 적용 상세 (F135): 진행 막대·항목별 결과(끝날 때까지 2초마다)·입력값 */
function ApplicationView({ id, onBack }: { id: string; onBack: () => void }) {
  const detail = useQuery(applicationQuery(id));
  useRefreshGuildWhenDone(detail.data);
  return (
    <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
      <Button type="button" variant="ghost" size="sm" className="-ml-2 self-start" onClick={onBack}>
        <ChevronLeft />
        템플릿 탭으로
      </Button>
      {detail.isPending ? (
        <Spinner />
      ) : detail.isError ? (
        <ErrorState onRetry={() => void detail.refetch()} />
      ) : (
        <ApplicationBody detail={detail.data} />
      )}
    </div>
  );
}

function ApplicationBody({ detail: d }: { detail: TemplateApplicationDetail }) {
  const running = isRunning(d.status);
  const percent = d.progress.total ? Math.round((d.progress.done / d.progress.total) * 100) : running ? 0 : 100;
  return (
    <>
      <div className="flex items-center gap-2">
        <h3 className="min-w-0 truncate text-h3 text-foreground">{d.template_name}</h3>
        <ApplicationStatusBadge status={d.status} />
      </div>
      <section aria-label="진행" className="flex flex-col gap-2 rounded-xl border border-border bg-card px-4 py-3">
        <div className="flex items-center justify-between text-body text-foreground">
          <span>{running ? "적용하고 있어요" : d.status === "FAILED" ? "적용하지 못했어요" : "적용을 마쳤어요"}</span>
          <span className="text-caption text-muted-foreground tabular-nums">
            {d.progress.done}/{d.progress.total} · 실패 {d.failed}
          </span>
        </div>
        <div
          role="progressbar"
          aria-label="적용 진행"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          className="h-2 overflow-hidden rounded-full bg-muted"
        >
          <div
            className={d.status === "FAILED" ? "h-full bg-destructive" : "h-full bg-primary"}
            style={{ width: `${percent}%` }}
          />
        </div>
        {running ? <p className="text-caption text-muted-foreground">패널을 닫아도 계속 적용해요.</p> : null}
      </section>
      {d.error_message ? <Alert variant="error" title={d.error_message} /> : null}
      <PanelSection title="요청">
        <PanelRow label="요청한 사람">{d.requested_by?.name ?? "—"}</PanelRow>
        <PanelRow label="요청 시각">{d.created_at ? at(d.created_at) : "—"}</PanelRow>
        <PanelRow label="끝난 시각">{d.finished_at ? at(d.finished_at) : "—"}</PanelRow>
        <InputRows detail={d} />
      </PanelSection>
      <PlanSummaryTiles summary={d.summary} />
      <PlanItemList items={d.items} results />
    </>
  );
}

/** 입력값: 사용자 변수 값, 여러 개 만들기마다 시작 ~ 끝 번호 또는 값 목록 */
function InputRows({ detail: d }: { detail: TemplateApplicationDetail }) {
  const variables = Object.entries(d.inputs.variables ?? {});
  const repeats = Object.entries(d.inputs.repeats ?? {});
  // 여러 개 만들기 이름은 템플릿에서 찾는다 (템플릿을 지웠으면 '여러 개 만들기')
  const template = useQuery({
    ...guildTemplateQuery(d.template_id ?? ""),
    enabled: !!d.template_id && repeats.length > 0,
  });
  const labels = new Map((template.data?.content.repeat_sets ?? []).map((s) => [s.key, s.label] as const));
  return (
    <>
      {variables.map(([name, value]) => (
        <PanelRow key={name} label={name}>
          {value || "—"}
        </PanelRow>
      ))}
      {repeats.map(([key, r]) => {
        return (
          <PanelRow key={key} label={`여러 개 만들기 · ${labels.get(key) ?? "이름 없음"}`}>
            {r.values
              ? r.values.join(", ") || "값 없음"
              : r.start != null && r.end != null
                ? `${r.start} ~ ${r.end}`
                : "기본값"}
          </PanelRow>
        );
      })}
    </>
  );
}

/** 적용이 끝나면 서버의 채널·역할 캐시를 다시 읽게 한다 */
function useRefreshGuildWhenDone(detail: TemplateApplicationDetail | undefined) {
  const client = useQueryClient();
  const was = useRef<boolean | null>(null);
  const running = detail ? isRunning(detail.status) : null;
  const guildId = detail?.guild_id;
  useEffect(() => {
    if (running === null || !guildId) return;
    if (was.current === true && !running) {
      void client.invalidateQueries({ queryKey: discordKeys.channels(guildId) });
      void client.invalidateQueries({ queryKey: discordKeys.roles(guildId) });
      void client.invalidateQueries({ queryKey: ["admin-discord", "guild-template-applications", "list"] });
    }
    was.current = running;
  }, [running, guildId, client]);
}

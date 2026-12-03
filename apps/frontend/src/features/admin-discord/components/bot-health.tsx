import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, CircleX, ExternalLink, RefreshCw, TriangleAlert, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { SectionCard } from "@/components/section-card";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission, staffAccessQuery } from "@/features/staff/api";
import { cn } from "@/lib/utils";

import { botHealthQuery, botInviteQuery, discordKeys, healthProblems, PERMISSION_LABELS } from "../api";

type Tone = "ok" | "error" | "warning";

const TONE: Record<Tone, { icon: LucideIcon; className: string; label: string }> = {
  ok: { icon: CircleCheck, className: "text-success-text", label: "정상" },
  error: { icon: CircleX, className: "text-destructive-text", label: "문제" },
  warning: { icon: TriangleAlert, className: "text-warning-text", label: "주의" },
};

/**
 * 봇 점검 탭 (FD-2a, 원본 BotHealthPanel): 문제 띠 + 카드 셋(봇 권한 · 역할 순서 · 결과 채널).
 * 문제는 빠진 권한과 봇 역할보다 위에 있는 역할. 없는 역할·채널은 봇이 만들 수 있어 주의만.
 */
export function BotHealthTab({ guildId }: { guildId: string }) {
  const client = useQueryClient();
  const health = useQuery(botHealthQuery(guildId));
  const access = useQuery(staffAccessQuery);
  const canManage = !!access.data && hasPermission(access.data, "discord.guild.manage");
  const invite = useQuery({ ...botInviteQuery, enabled: canManage });
  const recheck = () => void client.invalidateQueries({ queryKey: discordKeys.health(guildId) });

  if (health.isPending)
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    );
  if (health.isError)
    return (
      <ErrorState
        {...(health.error instanceof ApiError ? { description: health.error.message } : {})}
        onRetry={() => void health.refetch()}
      />
    );
  const h = health.data;
  const problems = healthProblems(h);
  const recheckButton = (
    <Button variant="outline" size="sm" onClick={recheck} disabled={health.isFetching}>
      <RefreshCw aria-hidden className={cn("size-4", health.isFetching && "animate-spin")} />
      다시 점검
    </Button>
  );

  return (
    <div className="flex flex-col gap-5">
      {problems ? (
        <div className="flex items-start gap-3">
          <Alert
            variant="error"
            title={`봇 설정에 문제가 ${problems}개 있어요`}
            description="봇 작업이 실패할 수 있어요. 아래 항목을 고친 뒤 [다시 점검]을 눌러요."
          />
          {recheckButton}
        </div>
      ) : (
        <div className="flex items-start gap-3">
          <Alert
            variant="success"
            title="봇 설정이 정상이에요"
            description="필요한 권한이 있고, 봇이 관리할 역할이 모두 봇 역할보다 아래에 있어요."
          />
          {recheckButton}
        </div>
      )}
      <div className="grid grid-cols-3 items-start gap-4">
        <SectionCard
          title="봇 권한"
          description="봇은 관리자 권한으로 추가해요. 관리자 권한이 있으면 역할·채널 관리, 메시지 보내기·읽기가 모두 돼요."
          rows
        >
          {h.permissions.map((p) => {
            const name = PERMISSION_LABELS[p.permission] ?? p.permission;
            return (
              <CheckRow
                key={p.permission}
                tone={p.granted ? "ok" : "error"}
                title={name}
                detail={
                  p.granted ? "있음" : `봇 역할에 ${name} 권한이 없어요. 봇을 다시 추가하면 ${name} 권한이 켜져요.`
                }
                action={
                  !p.granted && canManage && invite.data ? (
                    <Button size="sm" variant="outline" asChild>
                      <a href={invite.data.url} target="_blank" rel="noopener noreferrer">
                        <ExternalLink aria-hidden className="size-4" />봇 다시 추가
                      </a>
                    </Button>
                  ) : null
                }
              />
            );
          })}
        </SectionCard>
        <SectionCard
          title="역할 순서"
          description={`봇의 가장 높은 역할: ${h.bot_top_role ?? "없음"} · 봇이 부여하는 역할은 이보다 아래에 있어야 해요.`}
          rows
        >
          {h.role_checks.length === 0 ? <Empty text="연결된 기수가 없어 확인할 역할이 없어요." /> : null}
          {h.role_checks.map((r) => (
            <CheckRow
              key={r.role_name}
              tone={!r.exists ? "warning" : r.below_bot ? "ok" : "error"}
              title={r.role_name}
              detail={
                !r.exists
                  ? "역할이 없어요 — 첫 실행 때 봇이 만들거나 직접 만들어요"
                  : r.below_bot
                    ? "봇 역할보다 아래"
                    : "봇 역할보다 위에 있어요 — 디스코드에서 봇 역할을 위로 옮겨요"
              }
            />
          ))}
        </SectionCard>
        <SectionCard title="결과 채널" description="연결된 기수의 켜진 작업이 실행 결과를 남기는 채널이에요." rows>
          {h.channel_checks.length === 0 ? <Empty text="결과 채널을 쓰는 켜진 작업이 없어요." /> : null}
          {h.channel_checks.map((c) => (
            <CheckRow
              key={c.channel_name}
              tone={c.exists ? "ok" : "warning"}
              title={`#${c.channel_name}`}
              detail={c.exists ? "있음" : "없음 — 첫 실행 때 봇이 만들어요"}
            />
          ))}
        </SectionCard>
      </div>
    </div>
  );
}

function CheckRow({ tone, title, detail, action }: { tone: Tone; title: string; detail: string; action?: ReactNode }) {
  const t = TONE[tone];
  const Icon = t.icon;
  return (
    <div className="flex gap-3 px-5 py-3 md:px-6">
      <Icon role="img" aria-label={t.label} className={cn("mt-0.5 size-5 shrink-0", t.className)} />
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="text-body-strong break-all text-foreground">{title}</span>
        <span className="text-caption text-muted-foreground">{detail}</span>
        {action ? <div className="mt-2">{action}</div> : null}
      </div>
    </div>
  );
}

function Empty({ text }: { text: string }) {
  return <p className="px-5 py-4 text-caption text-muted-foreground md:px-6">{text}</p>;
}

import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowLeft, RefreshCw } from "lucide-react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { ProfileHero } from "@/components/profile-hero";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { errorText } from "@/features/admin-org/text";
import { hasPermission, staffAccessQuery } from "@/features/staff/api";
import { cn } from "@/lib/utils";

import { botHealthQuery, guildQuery, healthProblems, useRefreshGuild, type DiscordGuild } from "../api";
import { BotHealthTab } from "./bot-health";
import { GuildAvatar, GuildTypeBadge, LinkBadge } from "./parts";

export type GuildTab = "health";

const NUMBER = new Intl.NumberFormat("ko-KR");

function countText(n: number | null): string {
  return n === null ? "—" : `${NUMBER.format(n)}명`;
}

/**
 * 디스코드 › 서버 상세 (FD-2·F119): 원본 머리(이름·배지·서버 ID·멤버·접속, [기수 보기]·[새로고침]) + 탭.
 * 탭은 만든 것만 보인다(F59) — FD-2a는 봇 점검.
 */
export function GuildPage({ guildId, tab }: { guildId: string; tab: GuildTab }) {
  const guild = useQuery(guildQuery(guildId));
  const g = guild.data;
  return (
    <div className="flex flex-col gap-5">
      <Link
        to="/admin/discord/guilds"
        className="inline-flex w-fit items-center gap-1.5 text-body text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ArrowLeft aria-hidden className="size-4" />
        서버
      </Link>
      {guild.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : guild.isError || !g ? (
        <ErrorState
          {...(guild.error instanceof ApiError ? { description: guild.error.message } : {})}
          onRetry={() => void guild.refetch()}
        />
      ) : (
        <>
          <Head guild={g} />
          <Tabs guildId={guildId} tab={tab} />
          <BotHealthTab guildId={guildId} />
        </>
      )}
    </div>
  );
}

function Head({ guild: g }: { guild: DiscordGuild }) {
  const access = useQuery(staffAccessQuery);
  const canAcademy = !!access.data && hasPermission(access.data, "academy.bootcamp.read");
  const refresh = useRefreshGuild(g.id);
  const onRefresh = async () => {
    try {
      await refresh.mutateAsync();
      toast.success("Discord에서 서버 정보를 다시 읽었어요");
    } catch (e) {
      toast.error(errorText(e));
    }
  };
  return (
    <ProfileHero
      name={g.name}
      avatar={<GuildAvatar guild={g} size="lg" />}
      badges={
        <>
          <LinkBadge linked={!!g.guild_type} />
          {g.guild_type ? <GuildTypeBadge type={g.guild_type} /> : null}
          {g.cohort ? (
            <span className="text-body text-muted-foreground">
              {g.cohort.bootcamp_name} {g.cohort.cohort_number}기
            </span>
          ) : null}
        </>
      }
      description={`서버 ID ${g.id} · 멤버 ${countText(g.approximate_member_count)} · 접속 ${countText(g.approximate_presence_count)}`}
      actions={
        <>
          {g.cohort && canAcademy ? (
            <Button variant="outline" asChild>
              <Link to="/admin/academy/bootcamps" search={{ bootcamp: g.cohort.bootcamp_id, cohort: g.cohort.id }}>
                기수 보기
              </Link>
            </Button>
          ) : null}
          <Button variant="outline" onClick={() => void onRefresh()} disabled={refresh.isPending}>
            <RefreshCw aria-hidden className={cn("size-4", refresh.isPending && "animate-spin")} />
            새로고침
          </Button>
        </>
      }
    />
  );
}

/** 탭: 봇 점검은 문제가 있으면 '봇 점검 · 문제 N', 없으면 '정상' (원본) */
function Tabs({ guildId, tab }: { guildId: string; tab: GuildTab }) {
  const health = useQuery(botHealthQuery(guildId));
  const problems = health.data ? healthProblems(health.data) : null;
  const items: { value: GuildTab; label: string; extra: string | null; danger: boolean }[] = [
    {
      value: "health",
      label: problems ? `봇 점검 · 문제 ${problems}` : "봇 점검",
      extra: problems === 0 ? "정상" : null,
      danger: !!problems,
    },
  ];
  return (
    <nav aria-label="서버 상세">
      <ul className="flex gap-1 border-b border-border">
        {items.map((t) => (
          <li key={t.value}>
            <Link
              to="/admin/discord/guilds/$guildId"
              params={{ guildId }}
              search={{ tab: t.value }}
              aria-current={t.value === tab ? "page" : undefined}
              aria-label={t.extra ? `${t.label} ${t.extra}` : t.label}
              className={cn(
                "-mb-px inline-flex h-10 items-center gap-1.5 border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                t.value === tab
                  ? "border-primary text-primary-text"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {t.label}
              {t.danger ? <span aria-hidden className="size-1.5 rounded-full bg-destructive" /> : null}
              {t.extra ? <span className="text-caption text-muted-foreground">{t.extra}</span> : null}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

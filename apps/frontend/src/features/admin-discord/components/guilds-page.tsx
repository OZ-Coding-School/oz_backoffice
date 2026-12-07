import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ExternalLink, RefreshCw, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { DiscordIcon, DiscordLogo } from "@/components/icons/discord";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { errorText } from "@/features/admin-org/text";
import { hasPermission, staffAccessQuery } from "@/features/staff/api";
import { useDebounced } from "@/lib/use-debounced";
import { cn } from "@/lib/utils";

import {
  botInviteQuery,
  cohortLabel,
  GUILD_TYPE_LABELS,
  GUILD_TYPE_ORDER,
  guildsQuery,
  useRefreshGuilds,
  type DiscordGuild,
  type DiscordGuildType,
} from "../api";
import type { ApplyStep } from "../guild-template-apply";
import { GuildSheet } from "./guild-sheet";
import { GuildAvatar, GuildTypeBadge, LinkBadge } from "./parts";

export type GuildTab = "linked" | "unlinked";

export interface GuildsSearch {
  linked?: GuildTab;
  type?: DiscordGuildType;
  q?: string;
  /** 서버 패널 */
  guild?: string;
  /** 서버 패널 탭 (없으면 정보, F119) */
  tab?: GuildSheetTab;
  /** 채널 탭에서 고른 채널·카테고리 (F120) */
  channel?: string;
  /** 역할 탭에서 고른 역할 (F121) */
  role?: string;
  /** 템플릿 탭의 적용 위저드 단계 (F135) */
  apply?: ApplyStep;
  /** 템플릿 탭에서 연 적용 (F135) */
  application?: string;
}

export type GuildSheetTab = "channels" | "roles" | "templates";

const TABS: { value: GuildTab | "all"; label: string }[] = [
  { value: "all", label: "전체" },
  { value: "linked", label: "연결됨" },
  { value: "unlinked", label: "미연결" },
];
const ALL_TYPES = "all";
// 칸 폭을 고정하고 남는 폭은 서버 이름 칸이 받는다
const COLUMNS = "grid grid-cols-[minmax(0,1fr)_96px_200px_96px_96px_96px] items-center gap-4";
const NUMBER = new Intl.NumberFormat("ko-KR");

function matches(g: DiscordGuild, search: GuildsSearch, tab: GuildTab | "all", term: string): boolean {
  if (tab === "linked" && !g.guild_type) return false;
  if (tab === "unlinked" && g.guild_type) return false;
  if (search.type && g.guild_type !== search.type) return false;
  if (!term) return true;
  const text = [g.name, g.id, g.cohort ? cohortLabel(g.cohort) : ""].join(" ").toLowerCase();
  return text.includes(term.toLowerCase());
}

/** 디스코드 › 서버 (FD-1·F118): 탭(전체·연결됨·미연결) + 종류·검색, 행 → 서버 패널, 머리 [봇 추가]·[새로고침] */
export function GuildsPage({ search }: { search: GuildsSearch }) {
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  const canManage = !!access.data && hasPermission(access.data, "discord.guild.manage");
  const list = useQuery(guildsQuery);
  const invite = useQuery({ ...botInviteQuery, enabled: canManage });
  const refresh = useRefreshGuilds();
  const [q, setQ] = useState(search.q ?? "");
  const debounced = useDebounced(q.trim());
  const tab = search.linked ?? "all";
  const guilds = list.data ?? [];
  const items = guilds.filter((g) => matches(g, search, tab, search.q ?? ""));
  const opened = guilds.find((g) => g.id === search.guild);
  const count = (t: GuildTab | "all") => guilds.filter((g) => matches(g, { ...search, q: "" }, t, "")).length;

  const go = (next: Partial<GuildsSearch>, replace = false) =>
    void navigate({ to: "/admin/discord/guilds", search: { ...search, ...next }, replace });

  // 검색어는 입력이 멈추면 주소에 반영한다
  useEffect(() => {
    if ((search.q ?? "") === debounced) return;
    void navigate({ to: "/admin/discord/guilds", search: { ...search, q: debounced || undefined }, replace: true });
  }, [debounced, search, navigate]);

  const onRefresh = async () => {
    try {
      await refresh.mutateAsync();
      toast.success("Discord에서 서버 정보를 다시 읽었어요");
    } catch (e) {
      toast.error(errorText(e));
    }
  };

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={DiscordLogo}
        title="서버"
        description="봇이 들어간 디스코드 서버를 기수 서버나 수료생·취업지원 서버로 연결해요."
        actions={
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => void onRefresh()} disabled={refresh.isPending}>
              <RefreshCw aria-hidden className={cn("size-4", refresh.isPending && "animate-spin")} />
              새로고침
            </Button>
            {canManage ? (
              <Button asChild disabled={!invite.data}>
                <a href={invite.data?.url} target="_blank" rel="noreferrer">
                  <ExternalLink aria-hidden className="size-4" />봇 추가
                </a>
              </Button>
            ) : null}
          </div>
        }
      />
      <div className="flex items-center justify-between gap-3">
        <Select
          value={search.type ?? ALL_TYPES}
          onValueChange={(v) =>
            go({
              type: v === ALL_TYPES ? undefined : (v as DiscordGuildType),
              guild: undefined,
              tab: undefined,
              channel: undefined,
              role: undefined,
            })
          }
        >
          <SelectTrigger aria-label="종류" className="w-48">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL_TYPES}>모든 종류</SelectItem>
            {GUILD_TYPE_ORDER.map((t) => (
              <SelectItem key={t} value={t}>
                {GUILD_TYPE_LABELS[t]} 서버
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <div className="relative w-65">
          <Search aria-hidden className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            aria-label="서버 검색"
            placeholder="서버 이름·ID·기수 검색"
            value={q}
            maxLength={50}
            onChange={(e) => setQ(e.target.value)}
            className="pl-9"
          />
        </div>
      </div>
      <nav aria-label="연결 상태">
        <ul className="flex gap-1 border-b border-border">
          {TABS.map((t) => {
            const n = list.data ? count(t.value) : null;
            return (
              <li key={t.value}>
                <Link
                  to="/admin/discord/guilds"
                  search={{
                    ...search,
                    guild: undefined,
                    tab: undefined,
                    channel: undefined,
                    role: undefined,
                    linked: t.value === "all" ? undefined : t.value,
                  }}
                  aria-current={t.value === tab ? "page" : undefined}
                  aria-label={n === null ? t.label : `${t.label} ${n}`}
                  className={cn(
                    "-mb-px inline-flex h-10 items-center gap-1.5 border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    t.value === tab
                      ? "border-primary text-primary-text"
                      : "border-transparent text-muted-foreground hover:text-foreground",
                  )}
                >
                  {t.label}
                  {n !== null ? <span>{n}</span> : null}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      {list.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : list.isError ? (
        <ErrorState
          {...(list.error instanceof ApiError ? { description: list.error.message } : {})}
          onRetry={() => void list.refetch()}
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={DiscordIcon}
          title={guilds.length === 0 ? "봇이 들어간 서버가 없어요" : "조건에 맞는 서버가 없어요"}
          {...(guilds.length === 0 && canManage
            ? { description: "[봇 추가]로 봇을 서버에 초대하면 여기에 나와요." }
            : {})}
        />
      ) : (
        <div className="flex flex-col gap-3">
          <div
            role="table"
            aria-label="서버"
            className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
          >
            <div role="row" className={cn(COLUMNS, "bg-muted px-4 py-2.5 text-caption text-muted-foreground")}>
              {["서버", "종류", "연결 기수", "멤버", "접속 중", "연결"].map((h) => (
                <span key={h} role="columnheader">
                  {h}
                </span>
              ))}
            </div>
            {items.map((g) => (
              <GuildRow key={g.id} guild={g} search={search} active={g.id === search.guild} />
            ))}
          </div>
          <p className="text-caption text-muted-foreground">
            멤버·접속 수는 Discord가 주는 대략적인 값이에요. 서버 정보는 5분마다 새로 읽고, 바로 보려면 [새로고침]을
            눌러요.
          </p>
        </div>
      )}
      {opened ? (
        <GuildSheet
          guild={opened}
          guilds={guilds}
          canManage={canManage}
          search={search}
          onSelectChannel={(channel) => go({ channel }, true)}
          onSelectRole={(role) => go({ role }, true)}
          onApply={(apply) => go({ apply, application: undefined })}
          onApplication={(application) => go({ application, apply: undefined })}
          onClose={() =>
            go({
              guild: undefined,
              tab: undefined,
              channel: undefined,
              role: undefined,
              apply: undefined,
              application: undefined,
            })
          }
        />
      ) : null}
    </div>
  );
}

function GuildRow({ guild: g, search, active }: { guild: DiscordGuild; search: GuildsSearch; active: boolean }) {
  return (
    <div
      role="row"
      aria-label={g.name}
      className={cn(COLUMNS, "relative border-t border-border px-4 py-3 hover:bg-accent/60", active && "bg-accent/60")}
    >
      <span role="cell" className="flex min-w-0 items-center gap-3">
        <GuildAvatar guild={g} size="sm" />
        <Link
          to="/admin/discord/guilds"
          search={{ ...search, guild: g.id, channel: undefined, role: undefined }}
          className="truncate text-body-strong text-foreground after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-ring"
        >
          {g.name}
        </Link>
      </span>
      <span role="cell">{g.guild_type ? <GuildTypeBadge type={g.guild_type} /> : <Muted />}</span>
      <span role="cell" className="truncate text-body text-foreground">
        {g.cohort ? cohortLabel(g.cohort) : <Muted />}
      </span>
      <span role="cell" className="text-body text-foreground tabular-nums">
        {g.approximate_member_count === null ? <Muted /> : NUMBER.format(g.approximate_member_count)}
      </span>
      <span role="cell" className="text-body text-foreground tabular-nums">
        {g.approximate_presence_count === null ? <Muted /> : NUMBER.format(g.approximate_presence_count)}
      </span>
      <span role="cell">
        <LinkBadge linked={!!g.guild_type} />
      </span>
    </div>
  );
}

function Muted() {
  return <span className="text-body text-muted-foreground">—</span>;
}

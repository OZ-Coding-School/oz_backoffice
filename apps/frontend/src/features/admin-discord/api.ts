import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";
import { hasPermission, staffAccessQuery } from "@/features/staff/api";

export type DiscordGuild = components["schemas"]["DiscordGuildResponse"];
export type DiscordGuildType = components["schemas"]["DiscordGuildType"];
export type BotHealth = components["schemas"]["DiscordBotHealthResponse"];

export const discordKeys = {
  all: ["admin-discord"] as const,
  guilds: () => ["admin-discord", "guilds"] as const,
  invite: () => ["admin-discord", "bot-invite"] as const,
  guild: (id: string) => ["admin-discord", "guild", id] as const,
  health: (id: string) => ["admin-discord", "guild", id, "health"] as const,
};

/** 서버 종류 (G4·G25): 기수 · 수료생·취업지원 */
export const GUILD_TYPE_LABELS: Record<DiscordGuildType, string> = {
  COHORT: "기수",
  ALUMNI: "수료생·취업지원",
};
export const GUILD_TYPE_ORDER: DiscordGuildType[] = ["COHORT", "ALUMNI"];

function fetchGuilds(refresh: boolean) {
  return unwrap(api.GET("/api/v1/admin/discord/guilds", { params: { query: refresh ? { refresh: true } : {} } })).then(
    (r) => r.items,
  );
}

/**
 * 봇이 들어간 서버 중 볼 수 있는 것 전체 (DB-3). 외부 목록이라 한 번에 받고 탭·종류·검색은 화면에서 거른다.
 * 서버 정보는 백엔드가 5분 캐시한다.
 */
export const guildsQuery = queryOptions({
  queryKey: discordKeys.guilds(),
  queryFn: () => fetchGuilds(false),
  staleTime: 60_000,
});

/** [새로고침]: 캐시를 쓰지 않고 Discord에서 다시 읽는다 */
export function useRefreshGuilds() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => fetchGuilds(true),
    onSuccess: (items) => client.setQueryData(discordKeys.guilds(), items),
  });
}

function fetchGuild(id: string, refresh: boolean) {
  return unwrap(
    api.GET("/api/v1/admin/discord/guilds/{guild_id}", {
      params: { path: { guild_id: id }, query: refresh ? { refresh: true } : {} },
    }),
  );
}

/** 서버 하나 (FD-2 상세 머리) */
export const guildQuery = (id: string) =>
  queryOptions({ queryKey: discordKeys.guild(id), queryFn: () => fetchGuild(id, false), staleTime: 60_000 });

/** 상세 [새로고침]: 서버 정보를 캐시 없이 다시 읽고 탭 데이터(점검 등)도 다시 부른다 */
export function useRefreshGuild(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => fetchGuild(id, true),
    onSuccess: async (saved) => {
      client.setQueryData(discordKeys.guild(id), saved);
      client.setQueryData<DiscordGuild[]>(discordKeys.guilds(), (old) =>
        old?.map((g) => (g.id === saved.id ? saved : g)),
      );
      await client.invalidateQueries({ queryKey: discordKeys.health(id) });
    },
  });
}

/** 봇 점검 (DB-3): 백엔드가 캐시 없이 Discord에서 읽는다 */
export const botHealthQuery = (id: string) =>
  queryOptions({
    queryKey: discordKeys.health(id),
    queryFn: () =>
      unwrap(api.GET("/api/v1/admin/discord/guilds/{guild_id}/bot-health", { params: { path: { guild_id: id } } })),
    staleTime: 0,
  });

/** 점검의 문제 수 — 빠진 권한, 봇 역할보다 위에 있는 역할 (없는 역할·채널은 봇이 만들 수 있어 주의만, 원본 규칙) */
export function healthProblems(h: BotHealth): number {
  return (
    h.permissions.filter((p) => !p.granted).length +
    h.role_checks.filter((r) => r.exists && r.below_bot === false).length
  );
}

/** 봇 권한 이름 */
export const PERMISSION_LABELS: Record<string, string> = { ADMINISTRATOR: "관리자" };

/** 봇 초대 링크 */
export const botInviteQuery = queryOptions({
  queryKey: discordKeys.invite(),
  queryFn: () => unwrap(api.GET("/api/v1/admin/discord/guilds/bot-invite")),
  staleTime: 10 * 60_000,
});

/** 연결 (기수 서버는 기수 필수) */
export function useConnectGuild(guildId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { guild_type: DiscordGuildType; cohort_id?: string | null }) =>
      unwrap(
        api.POST("/api/v1/admin/discord/guilds/{guild_id}/connection", {
          params: { path: { guild_id: guildId } },
          body,
        }),
      ),
    onSuccess: (saved) => {
      client.setQueryData(discordKeys.guild(saved.id), saved);
      client.setQueryData<DiscordGuild[]>(discordKeys.guilds(), (old) =>
        old?.map((g) => (g.id === saved.id ? saved : g)),
      );
    },
    // 기수의 서버 칸(학사)도 바뀐다
    onSettled: () => client.invalidateQueries({ queryKey: ["admin-academy"] }),
  });
}

/** 연결 해제 (수료생·취업지원 서버는 그 서버의 작업이 있으면 409 `guild_in_use`) */
export function useDisconnectGuild(guildId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.DELETE("/api/v1/admin/discord/guilds/{guild_id}/connection", {
          params: { path: { guild_id: guildId } },
        }),
      ),
    onSuccess: () => {
      const clear = (g: DiscordGuild) => ({ ...g, guild_type: null, cohort: null });
      client.setQueryData<DiscordGuild>(discordKeys.guild(guildId), (old) => (old ? clear(old) : old));
      client.setQueryData<DiscordGuild[]>(discordKeys.guilds(), (old) =>
        old?.map((g) => (g.id === guildId ? clear(g) : g)),
      );
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["admin-academy"] }),
  });
}

/** 기수 서버 연결의 이름: '백엔드 12기' */
export function cohortLabel(c: NonNullable<DiscordGuild["cohort"]>): string {
  return `${c.bootcamp_name} ${c.cohort_number}기`;
}

/**
 * 서버 ID → 이름 (학사 기수 패널·표, F118). 서버 조회 권한이 없거나 아직 못 읽었으면 null — 그때는 ID를 보여 준다.
 */
export function useGuildNames(): Map<string, string> | null {
  const access = useQuery(staffAccessQuery);
  const can = !!access.data && hasPermission(access.data, "discord.guild.read");
  const list = useQuery({ ...guildsQuery, enabled: can });
  return useMemo(() => (list.data ? new Map(list.data.map((g) => [g.id, g.name])) : null), [list.data]);
}

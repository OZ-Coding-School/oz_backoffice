import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";
import { hasPermission, staffAccessQuery } from "@/features/staff/api";

export type DiscordGuild = components["schemas"]["DiscordGuildResponse"];
export type DiscordGuildType = components["schemas"]["DiscordGuildType"];
export type BotHealth = components["schemas"]["DiscordBotHealthResponse"];
export type ChannelTree = components["schemas"]["DiscordChannelTreeResponse"];
export type DiscordChannel = components["schemas"]["DiscordChannelResponse"];
export type DiscordCategory = components["schemas"]["DiscordCategoryResponse"];
export type ChannelType = components["schemas"]["ChannelType"];
export type RoleOverwrite = components["schemas"]["DiscordChannelRoleOverwrite"];
export type OverwriteValue = RoleOverwrite["view_channel"];
export type DiscordRole = components["schemas"]["DiscordRoleResponse"];
export type ChannelCreate = components["schemas"]["DiscordChannelCreateRequest"];
export type ChannelUpdate = components["schemas"]["DiscordChannelUpdateRequest"];

export const discordKeys = {
  all: ["admin-discord"] as const,
  guilds: () => ["admin-discord", "guilds"] as const,
  invite: () => ["admin-discord", "bot-invite"] as const,
  health: (id: string) => ["admin-discord", "health", id] as const,
  channels: (id: string) => ["admin-discord", "channels", id] as const,
  roles: (id: string) => ["admin-discord", "roles", id] as const,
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

/** 서버 패널 [새로고침]: 서버 정보를 캐시 없이 다시 읽고, 이미 본 채널·역할도 캐시 없이 다시 읽고, 봇 점검도 다시 부른다 */
export function useRefreshGuild(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const [guild, channels, roles] = await Promise.all([
        fetchGuild(id, true),
        client.getQueryData(discordKeys.channels(id)) ? fetchChannels(id, true) : null,
        client.getQueryData(discordKeys.roles(id)) ? fetchRoles(id, true) : null,
      ]);
      return { guild, channels, roles };
    },
    onSuccess: async ({ guild, channels, roles }) => {
      client.setQueryData<DiscordGuild[]>(discordKeys.guilds(), (old) =>
        old?.map((g) => (g.id === guild.id ? guild : g)),
      );
      if (channels) client.setQueryData(discordKeys.channels(id), channels);
      if (roles) client.setQueryData(discordKeys.roles(id), roles);
      await client.invalidateQueries({ queryKey: discordKeys.health(id) });
    },
  });
}

function fetchChannels(id: string, refresh: boolean) {
  return unwrap(
    api.GET("/api/v1/admin/discord/guilds/{guild_id}/channels", {
      params: { path: { guild_id: id }, query: refresh ? { refresh: true } : {} },
    }),
  );
}

function fetchRoles(id: string, refresh: boolean) {
  return unwrap(
    api.GET("/api/v1/admin/discord/guilds/{guild_id}/roles", {
      params: { path: { guild_id: id }, query: refresh ? { refresh: true } : {} },
    }),
  ).then((r) => r.items);
}

/** 채널 트리 (DB-4): 카테고리(위치순) > 채널, 카테고리 밖 채널. 백엔드가 60초 캐시한다 */
export const channelsQuery = (id: string) =>
  queryOptions({ queryKey: discordKeys.channels(id), queryFn: () => fetchChannels(id, false), staleTime: 30_000 });

/** 역할 목록 (DB-4): 위부터. 채널의 역할별 설정에 이름·색을 붙일 때도 쓴다 */
export const rolesQuery = (id: string) =>
  queryOptions({ queryKey: discordKeys.roles(id), queryFn: () => fetchRoles(id, false), staleTime: 30_000 });

/** 채널·카테고리 만들기 */
export function useCreateChannel(guildId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: ChannelCreate) =>
      unwrap(
        api.POST("/api/v1/admin/discord/guilds/{guild_id}/channels", { params: { path: { guild_id: guildId } }, body }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: discordKeys.channels(guildId) }),
  });
}

/** 채널 수정: 보낸 칸만 (토픽·카테고리는 null이면 해제, 역할별 설정은 전체) */
export function useUpdateChannel(guildId: string, channelId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: ChannelUpdate) =>
      unwrap(
        api.PATCH("/api/v1/admin/discord/guilds/{guild_id}/channels/{channel_id}", {
          params: { path: { guild_id: guildId, channel_id: channelId } },
          body,
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: discordKeys.channels(guildId) }),
  });
}

/** 채널 삭제: 이름을 똑같이 보내야 한다 (422 `confirm_mismatch`) */
export function useDeleteChannel(guildId: string, channelId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (confirm: string) =>
      unwrap(
        api.DELETE("/api/v1/admin/discord/guilds/{guild_id}/channels/{channel_id}", {
          params: { path: { guild_id: guildId, channel_id: channelId } },
          body: { confirm },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: discordKeys.channels(guildId) }),
  });
}

/** 채널 종류 이름 */
export const CHANNEL_TYPE_LABELS: Record<ChannelType, string> = {
  TEXT: "텍스트",
  VOICE: "음성",
  CATEGORY: "카테고리",
  ANNOUNCEMENT: "공지",
  STAGE: "스테이지",
  FORUM: "포럼",
  OTHER: "기타",
};

/** 토픽을 가질 수 있는 채널 */
export const TOPIC_TYPES: ReadonlySet<ChannelType> = new Set(["TEXT", "ANNOUNCEMENT", "FORUM"]);

/** 역할별 보기·보내기 값 */
export const OVERWRITE_LABELS: Record<OverwriteValue, string> = { allow: "허용", inherit: "상속", deny: "거부" };
export const OVERWRITE_ORDER: OverwriteValue[] = ["allow", "inherit", "deny"];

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

export type DiscordPermission = components["schemas"]["DiscordPermission"];
export type RoleCreate = components["schemas"]["DiscordRoleCreateRequest"];
export type RoleUpdate = components["schemas"]["DiscordRoleUpdateRequest"];

/** 권한 이름 (Discord 한국어 화면 기준) */
export const PERMISSION_LABELS: Record<DiscordPermission, string> = {
  VIEW_CHANNEL: "채널 보기",
  MANAGE_CHANNELS: "채널 관리하기",
  MANAGE_ROLES: "역할 관리하기",
  MANAGE_GUILD_EXPRESSIONS: "표현 관리하기",
  VIEW_AUDIT_LOG: "감사 로그 보기",
  MANAGE_WEBHOOKS: "웹후크 관리하기",
  MANAGE_GUILD: "서버 관리하기",
  CREATE_INSTANT_INVITE: "초대 코드 만들기",
  CHANGE_NICKNAME: "별명 변경하기",
  MANAGE_NICKNAMES: "별명 관리하기",
  KICK_MEMBERS: "멤버 추방하기",
  BAN_MEMBERS: "멤버 차단하기",
  MODERATE_MEMBERS: "멤버 타임아웃",
  SEND_MESSAGES: "메시지 보내기",
  SEND_MESSAGES_IN_THREADS: "스레드에서 메시지 보내기",
  CREATE_PUBLIC_THREADS: "공개 스레드 만들기",
  EMBED_LINKS: "링크 첨부",
  ATTACH_FILES: "파일 첨부",
  ADD_REACTIONS: "반응 추가하기",
  USE_EXTERNAL_EMOJIS: "외부 이모지 사용",
  MENTION_EVERYONE: "@everyone·@here·모든 역할 멘션하기",
  MANAGE_MESSAGES: "메시지 관리",
  MANAGE_THREADS: "스레드 관리하기",
  READ_MESSAGE_HISTORY: "메시지 기록 보기",
  SEND_TTS_MESSAGES: "TTS 메시지 보내기",
  CONNECT: "음성 채널 연결",
  SPEAK: "말하기",
  STREAM: "영상",
  PRIORITY_SPEAKER: "우선 발언권",
  MUTE_MEMBERS: "멤버 마이크 음소거",
  DEAFEN_MEMBERS: "멤버 헤드셋 음소거",
  MOVE_MEMBERS: "멤버 이동",
  ADMINISTRATOR: "관리자",
};

/** 권한 묶음 (F121) */
export const PERMISSION_GROUPS: { title: string; items: DiscordPermission[] }[] = [
  {
    title: "일반",
    items: [
      "VIEW_CHANNEL",
      "MANAGE_CHANNELS",
      "MANAGE_ROLES",
      "MANAGE_GUILD_EXPRESSIONS",
      "VIEW_AUDIT_LOG",
      "MANAGE_WEBHOOKS",
      "MANAGE_GUILD",
    ],
  },
  {
    title: "멤버",
    items: [
      "CREATE_INSTANT_INVITE",
      "CHANGE_NICKNAME",
      "MANAGE_NICKNAMES",
      "KICK_MEMBERS",
      "BAN_MEMBERS",
      "MODERATE_MEMBERS",
    ],
  },
  {
    title: "텍스트",
    items: [
      "SEND_MESSAGES",
      "SEND_MESSAGES_IN_THREADS",
      "CREATE_PUBLIC_THREADS",
      "EMBED_LINKS",
      "ATTACH_FILES",
      "ADD_REACTIONS",
      "USE_EXTERNAL_EMOJIS",
      "MENTION_EVERYONE",
      "MANAGE_MESSAGES",
      "MANAGE_THREADS",
      "READ_MESSAGE_HISTORY",
      "SEND_TTS_MESSAGES",
    ],
  },
  {
    title: "음성",
    items: ["CONNECT", "SPEAK", "STREAM", "PRIORITY_SPEAKER", "MUTE_MEMBERS", "DEAFEN_MEMBERS", "MOVE_MEMBERS"],
  },
  { title: "고급", items: ["ADMINISTRATOR"] },
];

/** 서버 전체에 영향을 주는 위험 권한: 최고 관리자만 붙이거나 뗀다 (G9, 백엔드 403 `dangerous_permission_super_admin_only`) */
export const DANGEROUS_PERMISSIONS: ReadonlySet<DiscordPermission> = new Set([
  "ADMINISTRATOR",
  "MANAGE_GUILD",
  "MANAGE_ROLES",
  "MANAGE_CHANNELS",
  "KICK_MEMBERS",
  "BAN_MEMBERS",
  "MANAGE_WEBHOOKS",
]);

/** 역할 만들기 (Discord가 맨 아래, @everyone 바로 위에 둔다) */
export function useCreateRole(guildId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: RoleCreate) =>
      unwrap(
        api.POST("/api/v1/admin/discord/guilds/{guild_id}/roles", { params: { path: { guild_id: guildId } }, body }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: discordKeys.roles(guildId) }),
  });
}

/** 역할 수정: 보낸 칸만 (색은 null이면 색 없음) */
export function useUpdateRole(guildId: string, roleId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: RoleUpdate) =>
      unwrap(
        api.PATCH("/api/v1/admin/discord/guilds/{guild_id}/roles/{role_id}", {
          params: { path: { guild_id: guildId, role_id: roleId } },
          body,
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: discordKeys.roles(guildId) }),
  });
}

/** 역할 삭제: 이름을 똑같이 보내야 한다 */
export function useDeleteRole(guildId: string, roleId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (confirm: string) =>
      unwrap(
        api.DELETE("/api/v1/admin/discord/guilds/{guild_id}/roles/{role_id}", {
          params: { path: { guild_id: guildId, role_id: roleId } },
          body: { confirm },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: discordKeys.roles(guildId) }),
  });
}

/** 역할 순서 저장: 바뀐 역할의 위치만 (1이 @everyone 바로 위). 응답(새 목록)으로 캐시를 바꾼다 */
export function useReorderRoles(guildId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (positions: { role_id: string; position: number }[]) =>
      unwrap(
        api.PATCH("/api/v1/admin/discord/guilds/{guild_id}/roles/positions", {
          params: { path: { guild_id: guildId } },
          body: { positions },
        }),
      ),
    onSuccess: (r) => client.setQueryData(discordKeys.roles(guildId), r.items),
  });
}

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

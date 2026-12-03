import { createFileRoute } from "@tanstack/react-router";

import { guildQuery } from "@/features/admin-discord/api";
import { GuildPage, type GuildTab } from "@/features/admin-discord/components/guild-page";

/** 디스코드 › 서버 상세 (FD-2·F119). 탭 `tab=health` (채널·역할은 FD-2b·2c) */
export const Route = createFileRoute("/_staff/admin/discord/guilds/$guildId")({
  validateSearch: (search: Record<string, unknown>): { tab?: GuildTab } =>
    search.tab === "health" ? { tab: search.tab } : {},
  loader: ({ context, params }) => context.queryClient.prefetchQuery(guildQuery(params.guildId)),
  component: function Guild() {
    const { guildId } = Route.useParams();
    const { tab } = Route.useSearch();
    return <GuildPage guildId={guildId} tab={tab ?? "health"} />;
  },
});

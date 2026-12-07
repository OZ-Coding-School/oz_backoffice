import { createFileRoute } from "@tanstack/react-router";

import { guildsQuery } from "@/features/admin-discord/api";
import { GuildsPage, type GuildsSearch } from "@/features/admin-discord/components/guilds-page";

/** 디스코드 › 서버 (FD-1·F118). 연결 탭 `linked`, 종류 `type`, 검색 `q`, 서버 패널 `guild`, 패널 탭 `tab`, 채널 `channel`, 역할 `role` (F119~F121), 템플릿 탭 적용 `apply`·`application` (F135) */
export const Route = createFileRoute("/_staff/admin/discord/guilds")({
  validateSearch: (search: Record<string, unknown>): GuildsSearch => {
    const out: GuildsSearch = {};
    if (search.linked === "linked" || search.linked === "unlinked") out.linked = search.linked;
    if (search.type === "COHORT" || search.type === "ALUMNI") out.type = search.type;
    if (typeof search.q === "string" && search.q) out.q = search.q;
    // 서버 ID는 큰 숫자라 라우터가 따옴표로 감싼 문자열로 쓴다. 손으로 친 작은 숫자도 받아 준다
    const guild =
      typeof search.guild === "number" && Number.isSafeInteger(search.guild) ? String(search.guild) : search.guild;
    if (typeof guild === "string" && /^\d{1,32}$/.test(guild)) out.guild = guild;
    if (out.guild && (search.tab === "channels" || search.tab === "roles" || search.tab === "templates"))
      out.tab = search.tab;
    // 채널·역할 ID도 큰 숫자라 문자열로
    const id = (v: unknown) => (typeof v === "number" && Number.isSafeInteger(v) ? String(v) : v);
    const channel = id(search.channel);
    if (out.tab === "channels" && typeof channel === "string" && /^\d{1,32}$/.test(channel)) out.channel = channel;
    const role = id(search.role);
    if (out.tab === "roles" && typeof role === "string" && /^\d{1,32}$/.test(role)) out.role = role;
    // 템플릿 탭: 적용 위저드 단계 또는 적용 상세 (F135)
    if (out.tab === "templates") {
      if (search.apply === "template" || search.apply === "inputs" || search.apply === "preview")
        out.apply = search.apply;
      else if (typeof search.application === "string" && /^[0-9a-f-]{36}$/.test(search.application))
        out.application = search.application;
    }
    return out;
  },
  loader: ({ context }) => context.queryClient.prefetchQuery(guildsQuery),
  component: function Guilds() {
    return <GuildsPage search={Route.useSearch()} />;
  },
});

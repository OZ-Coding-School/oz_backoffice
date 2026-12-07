import { createFileRoute } from "@tanstack/react-router";

import {
  GuildTemplatesPage,
  type GuildTemplatesSearch,
  type GuildTemplateTab,
} from "@/features/admin-discord/components/guild-templates-page";
import { GUILD_TEMPLATE_SCOPES, type GuildTemplateScope } from "@/features/admin-discord/guild-templates";
import { TEMPLATE_STEPS, type TemplateStep } from "@/features/admin-discord/guild-template-wizard";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const uuid = (v: unknown) => (typeof v === "string" && UUID.test(v) ? v : undefined);
const TABS: GuildTemplateTab[] = ["roles", "channels"];

/**
 * 디스코드 › 서버 템플릿 (FD-6a·F131·F138). 범위 `scope`, 과정 `bootcamp`, 검색 `q`,
 * 패널 `template`(`new`는 추가, `copy`는 복제할 템플릿)·탭 `tab`·위저드 단계 `step`
 */
export const Route = createFileRoute("/_staff/admin/discord/guild-templates")({
  validateSearch: (search: Record<string, unknown>): GuildTemplatesSearch => {
    const out: GuildTemplatesSearch = {};
    if (GUILD_TEMPLATE_SCOPES.includes(search.scope as GuildTemplateScope))
      out.scope = search.scope as GuildTemplateScope;
    const bootcamp = uuid(search.bootcamp);
    if (bootcamp) out.bootcamp = bootcamp;
    if (typeof search.q === "string" && search.q.trim()) out.q = search.q.trim().slice(0, 50);
    const template = search.template === "new" ? "new" : uuid(search.template);
    if (template) {
      out.template = template;
      if (TABS.includes(search.tab as GuildTemplateTab)) out.tab = search.tab as GuildTemplateTab;
      const copy = uuid(search.copy);
      if (template === "new" && copy) out.copy = copy;
      if (TEMPLATE_STEPS.includes(search.step as TemplateStep)) out.step = search.step as TemplateStep;
    }
    return out;
  },
  component: function GuildTemplates() {
    return <GuildTemplatesPage search={Route.useSearch()} />;
  },
});

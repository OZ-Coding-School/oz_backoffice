import { createFileRoute } from "@tanstack/react-router";

import { MessageTemplatesPage, type TemplatesSearch } from "@/features/admin-discord/components/message-templates-page";
import {
  CATEGORY_ORDER,
  SCOPE_ORDER,
  type TemplateCategory,
  type TemplateScope,
} from "@/features/admin-discord/message-templates";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const uuid = (v: unknown) => (typeof v === "string" && UUID.test(v) ? v : undefined);

/** 디스코드 › 메시지 템플릿 (FD-3·F122). 범위 `scope`, 분류 `category`, 과정 `bootcamp`·기수 `cohort`, 검색 `q`, 패널 `template`(`new`는 추가) */
export const Route = createFileRoute("/_staff/admin/discord/message-templates")({
  validateSearch: (search: Record<string, unknown>): TemplatesSearch => {
    const out: TemplatesSearch = {};
    if (SCOPE_ORDER.includes(search.scope as TemplateScope)) out.scope = search.scope as TemplateScope;
    if (CATEGORY_ORDER.includes(search.category as TemplateCategory))
      out.category = search.category as TemplateCategory;
    const cohort = uuid(search.cohort);
    const bootcamp = uuid(search.bootcamp);
    if (cohort) out.cohort = cohort;
    else if (bootcamp) out.bootcamp = bootcamp;
    if (typeof search.q === "string" && search.q.trim()) out.q = search.q.trim().slice(0, 50);
    if (search.template === "new") out.template = "new";
    else if (uuid(search.template)) out.template = uuid(search.template);
    return out;
  },
  component: function MessageTemplates() {
    return <MessageTemplatesPage search={Route.useSearch()} />;
  },
});

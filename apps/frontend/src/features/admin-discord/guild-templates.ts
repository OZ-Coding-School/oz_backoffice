import { infiniteQueryOptions, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import { ApiError } from "@/api/errors";
import type { components } from "@/api/schema.gen";
import type { StaffAccess } from "@/features/staff/api";

export type GuildTemplate = components["schemas"]["DiscordGuildTemplateResponse"];
export type GuildTemplateSummary = components["schemas"]["DiscordGuildTemplateSummary"];
export type GuildTemplateContent = components["schemas"]["DiscordGuildTemplateContent"];
export type TemplateRole = components["schemas"]["DiscordTemplateRole"];
export type TemplateCategory = components["schemas"]["DiscordTemplateCategory"];
export type TemplateChannel = components["schemas"]["DiscordTemplateChannel"];
export type TemplateOverwrite = components["schemas"]["DiscordTemplateOverwrite"];
export type TemplateRepeatSet = components["schemas"]["DiscordTemplateRepeatSet"];
export type TemplateOwnRole = components["schemas"]["DiscordTemplateOwnRole"];
/** 항목에 건 여러 개 만들기 (G31): 숫자 범위 1개 + 값 목록 1개까지 */
export type ItemRepeats = { range_repeat?: string | null; list_repeat?: string | null };
export type GuildTemplateScopeCounts = components["schemas"]["DiscordGuildTemplateScopeCounts"];

/** 범위 탭 (G30): 전체(없음) · 과정 · 공통 */
export type GuildTemplateScope = "BOOTCAMP" | "COMMON";
export const GUILD_TEMPLATE_SCOPES: GuildTemplateScope[] = ["BOOTCAMP", "COMMON"];
export const GUILD_TEMPLATE_SCOPE_LABELS: Record<GuildTemplateScope, string> = { BOOTCAMP: "과정", COMMON: "공통" };

/** 목록 필터 (주소 검색 파라미터와 같다, F131) */
export interface GuildTemplateFilter {
  scope?: GuildTemplateScope;
  /** 그 과정의 템플릿만 */
  bootcamp?: string;
  q?: string;
}

const PAGE_SIZE = 50;
const MANAGE = "discord.guild_template.manage";
export const EVERYONE = "@everyone";

export const guildTemplateKeys = {
  all: ["admin-discord", "guild-templates"] as const,
  list: (f: GuildTemplateFilter) => ["admin-discord", "guild-templates", "list", f.scope, f.bootcamp, f.q] as const,
  detail: (id: string) => ["admin-discord", "guild-templates", "detail", id] as const,
};

/** 목록 (공통 → 과정, 이름순). `counts`는 과정·공통 필터만 뺀 범위별 건수 (G30) */
export function guildTemplatesQuery(f: GuildTemplateFilter) {
  return infiniteQueryOptions({
    queryKey: guildTemplateKeys.list(f),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/discord/guild-templates", {
          params: {
            query: {
              limit: PAGE_SIZE,
              offset: pageParam,
              ...(f.scope ? { common: f.scope === "COMMON" } : {}),
              ...(f.bootcamp ? { bootcamp_id: f.bootcamp } : {}),
              ...(f.q ? { q: f.q } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
  });
}

export const guildTemplateQuery = (id: string) =>
  queryOptions({
    queryKey: guildTemplateKeys.detail(id),
    queryFn: () =>
      unwrap(api.GET("/api/v1/admin/discord/guild-templates/{template_id}", { params: { path: { template_id: id } } })),
  });

export function useDeleteGuildTemplate(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.DELETE("/api/v1/admin/discord/guild-templates/{template_id}", { params: { path: { template_id: id } } }),
      ),
    onSuccess: () => {
      client.removeQueries({ queryKey: guildTemplateKeys.detail(id) });
      return client.invalidateQueries({ queryKey: [...guildTemplateKeys.all, "list"] });
    },
  });
}

/** 고치기·지우기 (G9): 과정 템플릿은 그 과정 범위, 공통 템플릿은 데이터 범위 전체만 */
export function canManageGuildTemplate(
  access: Pick<StaffAccess, "is_super_admin" | "permissions">,
  bootcampId: string | null,
): boolean {
  if (access.is_super_admin) return true;
  return access.permissions.some(
    (p) => p.code === MANAGE && (p.is_global || (bootcampId !== null && p.bootcamp_ids.includes(bootcampId))),
  );
}

/** 비공개: @everyone 채널 보기를 거부한 카테고리·채널 (원본 화면 규칙) */
export function isPrivate(overwrites: readonly TemplateOverwrite[]): boolean {
  return overwrites.some((o) => o.role === EVERYONE && o.view_channel === "deny");
}

/** 시스템 변수 설명 (F142) */
export const SYSTEM_VARIABLE_HELP =
  "적용하는 기수의 정보로 자동으로 채우는 변수예요. {과정 코드}·{과정명}·{기수}를 이름에 넣으면 그 기수의 값으로 바뀌어요.";

/** 반복 생성 변수 설명 (F142) */
export const REPEAT_SET_HELP =
  "역할·카테고리·채널을 반복해서 만들 때 쓰는 변수예요. 숫자 범위(1~5팀)는 번호마다, 값 목록(웹·AI)은 값마다 하나씩 만들고, 적용할 때 범위·값을 바꿀 수 있어요.";

/** 이름에 넣는 반복 값 이름 (G31): 숫자 범위 '팀' → '팀 번호', 값 목록 '트랙' → '트랙' */
export function repeatVariable(s: Pick<TemplateRepeatSet, "label" | "kind">): string {
  return s.kind === "RANGE" ? `${s.label} 번호` : s.label;
}

/** 항목에 건 여러 개 만들기 (값 목록 먼저 — 펼치는 순서와 같다) */
export function repeatSetsOf(content: GuildTemplateContent, item: ItemRepeats | null | undefined): TemplateRepeatSet[] {
  const sets = content.repeat_sets ?? [];
  return [item?.list_repeat, item?.range_repeat].flatMap((key) => sets.filter((s) => key && s.key === key));
}

/** 항목의 여러 개 만들기 이름 ('트랙 × 팀'), 없으면 null */
export function repeatLabel(content: GuildTemplateContent, item: ItemRepeats | null | undefined): string | null {
  return (
    repeatSetsOf(content, item)
      .map((s) => s.label)
      .join(" × ") || null
  );
}

/** 여러 개 만들기를 쓰는 곳 수 (역할·카테고리·채널) */
export function repeatUsage(content: GuildTemplateContent, key: string): number {
  const categories = content.categories ?? [];
  const channels = [...(content.channels ?? []), ...categories.flatMap((c) => c.channels ?? [])];
  return [...(content.roles ?? []), ...categories, ...channels].filter(
    (x) => x.range_repeat === key || x.list_repeat === key,
  ).length;
}

/** 카테고리·채널의 전용 역할들 (구성 순서) */
export function ownRoles(content: GuildTemplateContent): TemplateOwnRole[] {
  return [
    ...(content.categories ?? []).flatMap((c) => (c.own_role ? [c.own_role] : [])),
    ...(content.categories ?? [])
      .filter((c) => !c.range_repeat && !c.list_repeat)
      .flatMap((c) => (c.channels ?? []).flatMap((ch) => (ch.own_role ? [ch.own_role] : []))),
    ...(content.channels ?? []).flatMap((c) => (c.own_role ? [c.own_role] : [])),
  ];
}

/** 채널 권한의 역할: 템플릿 역할(키, 전용 역할 포함) · @everyone · 서버에 있는 역할 이름 */
export type OverwriteRole =
  | { kind: "template"; role: TemplateRole | TemplateOwnRole; own: boolean }
  | { kind: "everyone" }
  | { kind: "server"; name: string };

export function overwriteRole(content: GuildTemplateContent, role: string): OverwriteRole {
  if (role === EVERYONE) return { kind: "everyone" };
  const found = (content.roles ?? []).find((r) => r.key === role);
  if (found) return { kind: "template", role: found, own: false };
  const own = ownRoles(content).find((r) => r.key === role);
  return own ? { kind: "template", role: own, own: true } : { kind: "server", name: role };
}

export type GuildTemplateCreate = components["schemas"]["DiscordGuildTemplateCreateRequest"];
export type GuildTemplateUpdate = components["schemas"]["DiscordGuildTemplateRequest"];

export function useCreateGuildTemplate() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: GuildTemplateCreate) => unwrap(api.POST("/api/v1/admin/discord/guild-templates", { body })),
    onSuccess: (created) => {
      client.setQueryData(guildTemplateKeys.detail(created.id), created);
      return client.invalidateQueries({ queryKey: [...guildTemplateKeys.all, "list"] });
    },
  });
}

export function useUpdateGuildTemplate(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: GuildTemplateUpdate) =>
      unwrap(
        api.PUT("/api/v1/admin/discord/guild-templates/{template_id}", {
          params: { path: { template_id: id } },
          body,
        }),
      ),
    onSuccess: (saved) => {
      client.setQueryData(guildTemplateKeys.detail(id), saved);
      return client.invalidateQueries({ queryKey: [...guildTemplateKeys.all, "list"] });
    },
  });
}

/** 템플릿을 만들 수 있는 범위: 공통(데이터 범위 전체) · 과정 목록 (F132, 판정은 서버) */
export function writableScopes(access: StaffAccess): { common: boolean; bootcamps: [string, string][] } {
  const bootcamps = new Map<string, string>();
  for (const c of access.cohorts)
    if (canManageGuildTemplate(access, c.bootcamp_id)) bootcamps.set(c.bootcamp_id, c.bootcamp_name);
  return {
    common: canManageGuildTemplate(access, null),
    bootcamps: [...bootcamps].sort((a, b) => a[1].localeCompare(b[1], "ko")),
  };
}

export function canCreateGuildTemplate(access: StaffAccess): boolean {
  const w = writableScopes(access);
  return w.common || w.bootcamps.length > 0;
}

/** 구성 검사 오류(`invalid_guild_template`)는 항목별 문장으로 나눈다 (F132: 패널 위 알림에 그대로) */
export function templateErrors(error: unknown, fallback: (e: unknown) => string): string[] {
  if (error instanceof ApiError && error.code === "invalid_guild_template") {
    const body = error.message.replace(/^[^:]*:\s*/, "");
    return body.split(" / ").filter(Boolean);
  }
  return [fallback(error)];
}

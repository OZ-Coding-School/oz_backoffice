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
export type TemplateGroup = components["schemas"]["DiscordTemplateGroup"];
export type TemplateRoleStyle = components["schemas"]["DiscordTemplateRoleStyle"];
export type TemplateRoleKind = components["schemas"]["DiscordTemplateRoleKind"];
/** 그룹 하나의 역할 설정 (G38): 없는 역할은 새 그룹 기본값 */
/** 템플릿 유형 (G36): 과정별 기본 · 그룹형 4가지 */
export type TemplateKind = NonNullable<GuildTemplateContent["kind"]>;
export type GroupKind = Exclude<TemplateKind, "BASIC">;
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

/** 권한 대상: 같은 그룹의 그룹 역할 · 역할 구분별 역할 (G36) */
export const GROUP_ROLE = "@group";
export const GROUP_KIND_PREFIX = "@group:";

/** 그룹 변수 이름 (G36): 수준별 {반 이름} · 프로젝트·스터디 {팀명} · 그룹 {그룹명} */
export const GROUP_VARIABLE: Record<GroupKind, string> = {
  LEVEL: "반 이름",
  PROJECT: "팀명",
  STUDY: "팀명",
  GROUP: "그룹명",
};

/** 그룹 역할 이름 앞말 기본값 (G36): 프로젝트 `프로젝트_` · 스터디 `스터디_` · 수준별·그룹은 없음 */
export const DEFAULT_PREFIX: Record<GroupKind, string> = {
  LEVEL: "",
  PROJECT: "프로젝트_",
  STUDY: "스터디_",
  GROUP: "",
};

/** 템플릿 유형 이름·설명 (F143·F144) */
export const TEMPLATE_KIND_LABELS: Record<TemplateKind, string> = {
  BASIC: "과정별 기본 템플릿",
  LEVEL: "수준별 학습",
  PROJECT: "프로젝트",
  STUDY: "스터디",
  GROUP: "그룹",
};
/** 그룹 템플릿 카드 설명 (F147) */
export const GROUP_KIND_HELP: Record<GroupKind, string> = {
  LEVEL: "수준별 반 운영을 위한 템플릿이에요.",
  PROJECT: "팀 프로젝트 운영을 위한 템플릿이에요.",
  STUDY: "스터디 운영을 위한 템플릿이에요.",
  GROUP: "여러 그룹 운영을 위한 템플릿이에요.",
};
export const BASIC_KIND_HELP =
  "과정-기수 운영과 베이스캠프 운영에 필요한 역할, 카테고리 및 채널이 포함된 템플릿이에요.";
/** 그룹형 템플릿의 기본 그룹 카테고리 (F146): 키로 알아보고 빼지 않는다. 이름은 고칠 수 있다 */
export const GROUP_CATEGORY_KEY = "group";
export const DEFAULT_GROUP_CATEGORY_NAME: Record<GroupKind, string> = {
  LEVEL: "{반 이름}",
  PROJECT: "프로젝트-{팀명}",
  STUDY: "스터디-{팀명}",
  GROUP: "{그룹명}",
};
export const isGroupCategory = (k: { key: string; per_group?: boolean }) =>
  k.key === GROUP_CATEGORY_KEY && !!k.per_group;

export const GROUP_KINDS: GroupKind[] = ["LEVEL", "PROJECT", "STUDY", "GROUP"];
/** [숫자로 채우기]의 뒤 글자 기본값 */
export const GROUP_VALUE_SUFFIX: Record<GroupKind, string> = { LEVEL: "반", PROJECT: "팀", STUDY: "팀", GROUP: "그룹" };

/** 그룹형이면 그룹 변수 이름, 기본 템플릿이면 null */
export function groupVariable(content: GuildTemplateContent): string | null {
  const kind = content.kind ?? "BASIC";
  return kind === "BASIC" || !content.group ? null : GROUP_VARIABLE[kind];
}

/** 그룹형 템플릿에서 그룹마다 만드는 항목을 설명하는 말 (F149): `{팀명}마다 · 예시 3개` */
export function groupRepeatLabel(content: GuildTemplateContent): string {
  const variable = groupVariable(content) ?? "그룹";
  const count = (content.group?.example_values ?? []).filter((v) => v.trim()).length;
  return `${variable}마다${count ? ` · 기본 ${count}개` : ""}`;
}

/** 그룹 역할 이름 기본값 (G37): 유형별 앞말 + 그룹 변수 (+ `_역할 구분`) */
export function defaultGroupRoleName(kind: GroupKind, roleKind?: string): string {
  const name = `${DEFAULT_PREFIX[kind]}{${GROUP_VARIABLE[kind]}}`;
  return roleKind ? `${name}_${roleKind}` : name;
}

/** 이름의 그룹 변수 자리에 그룹 값을 넣는다 (다른 변수는 그대로) */
export function fillGroupValue(text: string, variable: string, value: string): string {
  return text.replace(/\{([^{}]+)\}/g, (whole, name: string) => (name.trim() === variable ? value : whole));
}

/** 그룹마다 만드는 역할 한 줄 (F145): 권한 대상 표기(`@group`·`@group:<구분>`)·이름(그룹 변수 그대로)·모양 */
export interface GroupRoleEntry {
  ref: string;
  roleKind: string | null;
  name: string;
  style: TemplateRoleStyle;
}

/**
 * 목록·패널에 보여 줄 역할 수: 기본 템플릿은 역할 수, 그룹형은 그룹 하나에 만드는 역할 수
 * (그룹 역할 + 역할 구분). 그룹형에는 공통 역할이 없다 (G39)
 */
export function roleCount(t: { kind: TemplateKind; counts: { roles: number; role_kinds: number } }): number {
  return t.kind === "BASIC" ? t.counts.roles : 1 + t.counts.role_kinds;
}

/** 그룹 역할 → 역할 구분 순서 (서버가 펼치는 순서와 같음) */
export function groupRoleEntries(content: GuildTemplateContent): GroupRoleEntry[] {
  const group = content.group;
  const variable = groupVariable(content);
  if (!group || !variable) return [];
  return [
    {
      ref: GROUP_ROLE,
      roleKind: null,
      name: group.role_name,
      style: group.role ?? { hoist: false, mentionable: false },
    },
    ...(group.role_kinds ?? []).map((k) => ({
      ref: `${GROUP_KIND_PREFIX}${k.name}`,
      roleKind: k.name,
      name: k.role_name,
      style: k,
    })),
  ];
}

/** 채널 권한의 역할: 공통 역할(키) · @everyone · 그룹 역할 · 서버에 있는 역할 이름 */
export type OverwriteRole =
  | { kind: "template"; role: TemplateRole }
  | { kind: "everyone" }
  | { kind: "group"; roleKind: string | null }
  | { kind: "server"; name: string };

export function overwriteRole(content: GuildTemplateContent, role: string): OverwriteRole {
  if (role === EVERYONE) return { kind: "everyone" };
  if (role === GROUP_ROLE) return { kind: "group", roleKind: null };
  if (role.startsWith(GROUP_KIND_PREFIX)) return { kind: "group", roleKind: role.slice(GROUP_KIND_PREFIX.length) };
  const found = (content.roles ?? []).find((r) => r.key === role);
  return found ? { kind: "template", role: found } : { kind: "server", name: role };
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

/** 그룹 역할 도움말 (F157): 그룹 역할 설정 옆 `?` */
export function groupRoleHelp(variable: string | null): string {
  const v = variable ?? "그룹";
  return `그룹 역할은 ${v}마다 하나씩 만드는 역할이에요. 역할 구분(예: 강사)이 있으면 구분마다 역할을 하나 더 만들어요. 여기서 정한 이름 규칙과 색·표시·멘션·권한을 모든 ${v}의 역할이 그대로 따라요 — 적용할 때 더한 ${v}도 같아요.`;
}

/** 그룹형 템플릿 항목의 구분 (F160): 그룹 카테고리 / 공통 채널 … (채널이 그룹 카테고리 안이면 그룹 채널) */
export function groupScopeText(noun: "카테고리" | "채널" | "역할", mode: "group" | "inherit" | "common"): string {
  return `${mode === "common" ? "공통" : "그룹"} ${noun}`;
}

/** 구분 줄의 `?` 도움말 (F160) */
export const GROUP_SCOPE_HELP =
  "그룹 카테고리/채널은 그룹마다 생성되고, 공통 카테고리/채널은 모든 그룹이 함께 써요. 수정에서 변경할 수 없어요.";

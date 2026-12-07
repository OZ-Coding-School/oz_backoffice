import { queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import { ApiError } from "@/api/errors";
import type { components } from "@/api/schema.gen";
import type { StaffAccess, StaffCohort } from "@/features/staff/api";

import { EVERYONE, type GuildTemplateContent } from "./guild-templates";

export type Expansion = components["schemas"]["DiscordGuildTemplateExpansionResponse"];
export type ExpandedRole = components["schemas"]["DiscordExpandedRole"];
export type ExpandedChannel = components["schemas"]["DiscordExpandedChannel"];
export type ExpandedCategory = components["schemas"]["DiscordExpandedCategory"];
export type ExpandedOverwrite = components["schemas"]["DiscordExpandedOverwrite"];
type ExpansionRequest = components["schemas"]["DiscordGuildTemplateExpansionRequest"];

/** 숫자 범위는 시작 ~ 끝, 값 목록은 값들 */
export type RepeatExample = { start: number; end: number } | { values: string[] };

/**
 * 미리보기 예시 값 (F140): 예시 기수(없으면 OZ · 오즈 과정 · 1기)·물어볼 값·여러 개 만들기 값.
 * 템플릿에는 저장하지 않는다. 비어 있는 값은 지금 구성의 기본값으로 채운다.
 */
export interface PreviewExample {
  cohortId: string | null;
  variables: Record<string, string>;
  repeats: Record<string, RepeatExample>;
}

/** 예시로 고를 수 있는 기수: 과정 템플릿은 그 과정의 담당 기수, 공통은 모든 담당 기수 (최근 기수 먼저) */
export function exampleCohorts(
  access: Pick<StaffAccess, "cohorts"> | undefined,
  bootcampId: string | null | undefined,
) {
  const cohorts = (access?.cohorts ?? []).filter((c) => !bootcampId || c.bootcamp_id === bootcampId);
  return [...cohorts].sort(
    (a, b) => a.bootcamp_name.localeCompare(b.bootcamp_name, "ko") || b.cohort_number - a.cohort_number,
  );
}

export const cohortLabel = (c: Pick<StaffCohort, "bootcamp_name" | "cohort_number">) =>
  `${c.bootcamp_name} ${c.cohort_number}기`;

/** 처음 예시 기수: 과정 템플릿은 그 과정의 최근 기수, 공통은 기수 없이 */
export function initialExample(
  access: Pick<StaffAccess, "cohorts"> | undefined,
  bootcampId: string | null | undefined,
): PreviewExample {
  const latest = bootcampId
    ? exampleCohorts(access, bootcampId).reduce<StaffCohort | undefined>(
        (best, c) => (!best || c.cohort_number > best.cohort_number ? c : best),
        undefined,
      )
    : undefined;
  return { cohortId: latest?.id ?? null, variables: {}, repeats: {} };
}

/** 지금 구성에 맞춘 예시 값: 없는 값은 기본값(물어볼 값은 기본값이 없으면 이름), 없어진 값은 뺀다 */
export function exampleFor(example: PreviewExample, content: GuildTemplateContent): PreviewExample {
  const variables: Record<string, string> = {};
  for (const v of content.variables ?? []) {
    const name = v.name.trim();
    variables[name] = example.variables[name] ?? (v.default?.trim() || name);
  }
  const repeats: Record<string, RepeatExample> = {};
  for (const s of content.repeat_sets ?? []) {
    const given = example.repeats[s.key];
    if (s.kind === "LIST")
      repeats[s.key] = given && "values" in given ? given : { values: [...(s.default_values ?? [])] };
    else repeats[s.key] = given && "start" in given ? given : { start: s.default_start, end: s.default_end };
  }
  return { cohortId: example.cohortId, variables, repeats };
}

export function expansionQuery(content: GuildTemplateContent, example: PreviewExample) {
  const body: ExpansionRequest = {
    content,
    cohort_id: example.cohortId,
    variables: example.variables,
    repeats: example.repeats,
  };
  return queryOptions({
    queryKey: ["admin-discord", "guild-template-expansion", body] as const,
    queryFn: () => unwrap(api.POST("/api/v1/admin/discord/guild-template-expansions", { body })),
    staleTime: Infinity,
    retry: false,
  });
}

/** 펼치기 오류 (구성 오류·펼친 결과 오류)는 문제 목록으로, 그 밖은 한 줄 */
export function expansionProblems(error: unknown, fallback: (e: unknown) => string): string[] {
  if (error instanceof ApiError && (error.code === "invalid_template_input" || error.code === "invalid_guild_template"))
    return error.message
      .replace(/^[^:]*:\s*/, "")
      .split(" / ")
      .filter(Boolean);
  return [fallback(error)];
}

/** 예시 값 한 줄 요약: '헬스케어 7기 · 프로젝트명 헬스 앱 · 팀 1~5 · 트랙 웹, AI' */
export function exampleSummary(example: PreviewExample, content: GuildTemplateContent, cohort: string): string {
  const parts = [cohort];
  for (const [name, value] of Object.entries(example.variables)) parts.push(`${name} ${value}`);
  for (const s of content.repeat_sets ?? []) {
    const r = example.repeats[s.key];
    if (!r) continue;
    parts.push("start" in r ? `${s.label} ${r.start}~${r.end}` : `${s.label} ${r.values.join(", ") || "없음"}`);
  }
  return parts.join(" · ");
}

// ------------------------------------------------------------------ 채널을 볼 수 있는 역할

/** 채널에 실제로 걸리는 권한: 카테고리를 따르면 카테고리 권한 */
export function channelOverwrites(expansion: Expansion, channel: ExpandedChannel): ExpandedOverwrite[] {
  if (channel.sync_permissions && channel.category_id) {
    return expansion.categories.find((k) => k.id === channel.category_id)?.overwrites ?? [];
  }
  return channel.overwrites;
}

export const isPrivateChannel = (rows: readonly ExpandedOverwrite[]) =>
  rows.some((o) => o.kind === "EVERYONE" && o.view_channel === "deny");

/** 고른 채널을 볼 수 있는 펼친 역할 id: 비공개면 보기 허용인 역할만, 아니면 보기 거부가 아닌 모든 역할 */
export function rolesWhoSee(expansion: Expansion, rows: readonly ExpandedOverwrite[]): Set<string> {
  const priv = isPrivateChannel(rows);
  const view = new Map(rows.filter((o) => o.kind === "TEMPLATE").map((o) => [o.ref, o.view_channel]));
  return new Set(
    expansion.roles.filter((r) => (priv ? view.get(r.id) === "allow" : view.get(r.id) !== "deny")).map((r) => r.id),
  );
}

/** 권한 줄의 이름: 펼친 역할 이름 · @everyone · 서버에 있는 역할 이름 */
export function overwriteName(expansion: Expansion, o: ExpandedOverwrite): string {
  if (o.kind === "EVERYONE") return EVERYONE;
  if (o.kind === "TEMPLATE") return expansion.roles.find((r) => r.id === o.ref)?.name ?? o.ref;
  return o.ref;
}

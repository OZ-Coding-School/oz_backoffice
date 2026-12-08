import { infiniteQueryOptions, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import { ApiError } from "@/api/errors";
import type { components } from "@/api/schema.gen";

import { groupVariable, type GroupOverride, type GuildTemplate } from "./guild-templates";

export type ApplyRequest = components["schemas"]["DiscordTemplateApplyRequest"];
export type TemplatePlan = components["schemas"]["DiscordTemplatePlanResponse"];
export type PlanItem = components["schemas"]["DiscordPlanItem"];
export type PlanSummary = components["schemas"]["DiscordPlanSummary"];
export type TemplateApplication = components["schemas"]["DiscordTemplateApplicationResponse"];
export type TemplateApplicationDetail = components["schemas"]["DiscordTemplateApplicationDetail"];
export type AppliedItem = components["schemas"]["DiscordAppliedItem"];
export type ApplicationStatus = TemplateApplication["status"];
export type PlanAction = PlanItem["action"];

/** 적용 위저드 단계 (F135): 템플릿 → 값 입력 → 미리보기 */
export type ApplyStep = "template" | "inputs" | "preview";
export const APPLY_STEPS: ApplyStep[] = ["template", "inputs", "preview"];
export const APPLY_STEP_LABELS: Record<ApplyStep, string> = {
  template: "템플릿",
  inputs: "값 입력",
  preview: "미리보기",
};

export const MAX_ROWS = 20;
export const VALUE_LIMIT = 100;
/** 진행 중 적용은 2초마다 다시 읽는다 (계획 §진행 폴링) */
const POLL_MS = 2000;
const HISTORY_PAGE = 20;

export const applyKeys = {
  all: ["admin-discord", "guild-template-applications"] as const,
  options: (cohortId: string) => ["admin-discord", "guild-template-applications", "options", cohortId] as const,
  list: (cohortId: string) => ["admin-discord", "guild-template-applications", "list", cohortId] as const,
  detail: (id: string) => ["admin-discord", "guild-template-applications", "detail", id] as const,
};

/** 이 기수에 쓸 수 있는 템플릿: 그 과정의 템플릿 → 공통 템플릿 */
export const cohortTemplatesQuery = (cohortId: string) =>
  queryOptions({
    queryKey: applyKeys.options(cohortId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/cohorts/{cohort_id}/guild-templates", {
          params: { path: { cohort_id: cohortId } },
        }),
      ),
  });

const running = (status: ApplicationStatus | undefined) => status === "PENDING" || status === "IN_PROGRESS";

/** 기수의 적용 이력 (최근 요청 먼저, 20건씩, F135·F136). 진행 중인 적용이 있으면 2초마다 다시 읽는다 */
export const applicationsQuery = (cohortId: string) =>
  infiniteQueryOptions({
    queryKey: applyKeys.list(cohortId),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/discord/cohorts/{cohort_id}/guild-template-applications", {
          params: { path: { cohort_id: cohortId }, query: { limit: HISTORY_PAGE, offset: pageParam } },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
    refetchInterval: (q) => (q.state.data?.pages.some((p) => p.items.some((a) => running(a.status))) ? POLL_MS : false),
  });

/** 적용 상세: 입력값·항목별 결과. 끝날 때까지 2초마다 */
export const applicationQuery = (id: string) =>
  queryOptions({
    queryKey: applyKeys.detail(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/guild-template-applications/{application_id}", {
          params: { path: { application_id: id } },
        }),
      ),
    refetchInterval: (q) => (running(q.state.data?.status) ? POLL_MS : false),
  });

export function usePreviewPlan(cohortId: string) {
  return useMutation({
    mutationFn: (body: ApplyRequest) =>
      unwrap(
        api.POST("/api/v1/admin/discord/cohorts/{cohort_id}/guild-template-plans", {
          params: { path: { cohort_id: cohortId } },
          body,
        }),
      ),
  });
}

export function useStartApplication(cohortId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: ApplyRequest) =>
      unwrap(
        api.POST("/api/v1/admin/discord/cohorts/{cohort_id}/guild-template-applications", {
          params: { path: { cohort_id: cohortId } },
          body,
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: [...applyKeys.all, "list", cohortId] }),
  });
}

// ------------------------------------------------------------------ 입력

/** 화면의 입력: 사용자 변수 값, 그룹형이면 그룹 목록 (G36)과 템플릿에 없는 그룹의 역할 설정 (G38·F152) */
export interface ApplyInputs {
  variables: Record<string, string>;
  groups: string[];
  overrides: GroupOverride[];
}

/** 처음 값: 변수는 기본값, 그룹 목록은 템플릿의 예시 그룹(없으면 빈 줄 하나) */
export function emptyInputs(template: GuildTemplate): ApplyInputs {
  const content = template.content;
  const examples = content.group?.example_values ?? [];
  return {
    variables: Object.fromEntries((content.variables ?? []).map((v) => [v.name, v.default ?? ""])),
    groups: content.group ? (examples.length ? [...examples] : [""]) : [],
    overrides: [],
  };
}

/** 템플릿에 없는 그룹인가 — 그런 그룹만 적용할 때 역할을 따로 설정한다 (G38) */
export function isNewGroup(template: GuildTemplate, value: string): boolean {
  const key = value.trim();
  return !!key && !(template.content.group?.example_values ?? []).some((v) => v.trim() === key);
}

export function hasInputs(template: GuildTemplate): boolean {
  return (template.content.variables ?? []).length > 0 || !!template.content.group;
}

/** 요청 본문: 값은 앞뒤 공백을 지운다 */
export function applyBody(template: GuildTemplate, inputs: ApplyInputs): ApplyRequest {
  const content = template.content;
  return {
    template_id: template.id,
    variables: Object.fromEntries(
      (content.variables ?? []).map((v) => [v.name, (inputs.variables[v.name] ?? "").trim()]),
    ),
    groups: content.group ? inputs.groups.map((v) => v.trim()) : null,
    // 목록에 남아 있는 새 그룹의 설정만 보낸다
    group_overrides: content.group
      ? inputs.overrides.filter(
          (o) => isNewGroup(template, o.value) && inputs.groups.some((v) => v.trim() === o.value.trim()),
        )
      : [],
  };
}

/** 화면에서 먼저 알리는 입력 문제 (서버와 같은 규칙: 빈 값·개수·겹치는 값) */
export function inputProblems(template: GuildTemplate, inputs: ApplyInputs): string[] {
  const problems: string[] = [];
  for (const v of template.content.variables ?? []) {
    const value = (inputs.variables[v.name] ?? "").trim() || (v.default ?? "").trim();
    if (!value) problems.push(`'${v.name}' 값을 입력하세요.`);
  }
  const label = groupVariable(template.content);
  if (label) {
    const values = inputs.groups.map((v) => v.trim());
    if (!values.length) problems.push(`'${label}'을 하나 이상 넣으세요.`);
    if (values.length > MAX_ROWS) problems.push(`'${label}'은 ${MAX_ROWS}개까지예요.`);
    values.forEach((v, i) => {
      if (!v) problems.push(`'${label}' ${i + 1}번째 값을 입력하세요.`);
    });
    const seen = new Set<string>();
    for (const v of values.filter(Boolean)) {
      if (seen.has(v)) problems.push(`'${label}' 값 '${v}'이 겹쳐요.`);
      seen.add(v);
    }
  }
  return [...new Set(problems)];
}

/** 입력 오류(`invalid_template_input`)는 항목별 문장으로 나눈다 */
export function inputErrors(error: unknown, fallback: (e: unknown) => string): string[] {
  if (error instanceof ApiError && error.code === "invalid_template_input") {
    return error.message
      .replace(/^[^:]*:\s*/, "")
      .split(" / ")
      .filter(Boolean);
  }
  return [fallback(error)];
}

// ------------------------------------------------------------------ 표시

export const ACTION_LABELS: Record<PlanAction, string> = {
  CREATE: "생성",
  UPDATE: "변경",
  UNCHANGED: "그대로",
  CONFLICT: "충돌",
  SKIP: "건너뜀",
};
export const ACTION_ORDER: PlanAction[] = ["CREATE", "UPDATE", "UNCHANGED", "CONFLICT", "SKIP"];

export const STATUS_LABELS: Record<ApplicationStatus, string> = {
  PENDING: "대기",
  IN_PROGRESS: "진행 중",
  SUCCEEDED: "완료",
  FAILED: "실패",
};

export const ITEM_STATUS_LABELS: Record<NonNullable<AppliedItem["status"]>, string> = {
  SUCCEEDED: "성공",
  FAILED: "실패",
  SKIPPED: "건너뜀",
};

export const isRunning = running;

/** 항목 묶음: 역할(@everyone·역할 순서 포함) | 카테고리·채널 */
export function groupItems<T extends PlanItem>(items: readonly T[]): { roles: T[]; channels: T[] } {
  return {
    roles: items.filter((i) => i.kind === "ROLE" || i.kind === "EVERYONE" || i.kind === "ROLE_ORDER"),
    channels: items.filter((i) => i.kind === "CATEGORY" || i.kind === "CHANNEL"),
  };
}

// ------------------------------------------------------------------ 그룹 이름 예시 (F141·G36)

export interface GroupItemExample {
  kind: "역할" | "카테고리" | "채널";
  names: string[];
  total: number;
}

const EXAMPLE_NAMES = 3;

/**
 * 그룹마다 만드는 항목과 지금 입력한 그룹으로 만들어질 이름 앞 3개 (F141).
 * 기수 정보는 과정명·기수만 채우고(과정 코드는 적용할 때 채움), 물어볼 값은 입력 → 기본값 → 이름.
 * 그룹 역할(`{앞말}{그룹}`·역할 구분별)과 그룹마다 만드는 카테고리 안 채널도 함께 보여 준다.
 */
export function groupItemExamples(
  content: GuildTemplate["content"],
  inputs: ApplyInputs,
  system: { 과정명: string; 기수: string },
): GroupItemExample[] {
  const variable = groupVariable(content);
  const group = content.group;
  if (!variable || !group) return [];
  const base: Record<string, string> = { ...system };
  for (const v of content.variables ?? [])
    base[v.name] = inputs.variables[v.name]?.trim() || v.default?.trim() || v.name;
  const values = inputs.groups.map((v) => v.trim()).filter(Boolean);
  const take = (kind: GroupItemExample["kind"], f: (value: string) => string): GroupItemExample => ({
    kind,
    names: values.slice(0, EXAMPLE_NAMES).map(f),
    total: values.length,
  });
  const render = (name: string) => (value: string) =>
    name.replace(/\{([^{}]+)\}/g, (whole, n: string) => (n.trim() === variable ? value : (base[n.trim()] ?? whole)));
  const out: GroupItemExample[] = [take("역할", render(group.role_name))];
  for (const k of group.role_kinds ?? []) out.push(take("역할", render(k.role_name)));
  for (const category of content.categories ?? []) {
    if (category.per_group) {
      out.push(take("카테고리", render(category.name)));
      for (const ch of category.channels ?? []) out.push(take("채널", render(ch.name)));
    } else for (const ch of category.channels ?? []) if (ch.per_group) out.push(take("채널", render(ch.name)));
  }
  for (const ch of content.channels ?? []) if (ch.per_group) out.push(take("채널", render(ch.name)));
  return out;
}

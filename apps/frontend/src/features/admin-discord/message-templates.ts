import { infiniteQueryOptions, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";
import type { StaffAccess } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";

export type MessageTemplate = components["schemas"]["DiscordMessageTemplateResponse"];
export type MessageTemplateCreate = components["schemas"]["DiscordMessageTemplateCreateRequest"];
export type MessageTemplateUpdate = components["schemas"]["DiscordMessageTemplateRequest"];
export type TemplateScope = components["schemas"]["TemplateScope"];
export type TemplateCategory = components["schemas"]["MessageTemplateCategory"];
export type UserVariable = components["schemas"]["DiscordMessageVariable"];
export type VariableType = components["schemas"]["VariableType"];
export type VariableInput = components["schemas"]["VariableInput"];
export type SystemVariable = components["schemas"]["DiscordSystemVariable"];
export type VariableKind = SystemVariable["kind"];
export type MessagePreviewRequest = components["schemas"]["DiscordMessagePreviewRequest"];
export type MessagePreview = components["schemas"]["DiscordMessagePreviewResponse"];

/** 목록 필터 (주소 검색 파라미터와 같다, F122) */
export interface TemplateFilter {
  scope?: TemplateScope;
  category?: TemplateCategory;
  /** 그 과정의 과정 템플릿만 */
  bootcamp?: string;
  /** 그 기수의 기수 템플릿만 */
  cohort?: string;
  q?: string;
}

const PAGE_SIZE = 50;

export const templateKeys = {
  all: ["admin-discord", "message-templates"] as const,
  list: (f: TemplateFilter) =>
    ["admin-discord", "message-templates", "list", f.scope, f.category, f.bootcamp, f.cohort, f.q] as const,
  detail: (id: string) => ["admin-discord", "message-templates", "detail", id] as const,
  variables: () => ["admin-discord", "message-variables"] as const,
  preview: (req: MessagePreviewRequest) => ["admin-discord", "message-previews", req] as const,
};

/** 범위 (G9·G12): 공통(모든 과정) · 과정 · 기수 */
export const SCOPE_LABELS: Record<TemplateScope, string> = { ALL: "공통", BOOTCAMP: "과정", COHORT: "기수" };
export const SCOPE_ORDER: TemplateScope[] = ["ALL", "BOOTCAMP", "COHORT"];
export const SCOPE_VARIANT = { ALL: "secondary", BOOTCAMP: "violet", COHORT: "info" } as const;

/** 분류 (원본 MessageTemplateCategory) */
export const CATEGORY_LABELS: Record<TemplateCategory, string> = {
  WEEKLY_SATISFACTION: "주간 운영만족도",
  LEARNING_SATISFACTION: "학습 만족도",
  SCHEDULE_NOTICE: "일정 공지",
  ASSIGNMENT_NOTICE: "과제 공지",
  ETC: "기타",
};
export const CATEGORY_ORDER: TemplateCategory[] = [
  "SCHEDULE_NOTICE",
  "ASSIGNMENT_NOTICE",
  "WEEKLY_SATISFACTION",
  "LEARNING_SATISFACTION",
  "ETC",
];

/** 사용자 변수 유형·입력 방식 (G12) */
export const VARIABLE_TYPE_LABELS: Record<VariableType, string> = {
  TEXT: "텍스트",
  URL: "링크",
  DATE: "날짜",
  NUMBER: "숫자",
  SELECT: "선택지",
};
export const VARIABLE_TYPE_ORDER: VariableType[] = ["TEXT", "URL", "DATE", "NUMBER", "SELECT"];
export const VARIABLE_INPUT_LABELS: Record<VariableInput, string> = { TASK: "작업 공통", COHORT: "대상 기수별" };
export const VARIABLE_KIND_LABELS: Record<VariableKind, string> = {
  COHORT: "기수 정보",
  SEND_TIME: "발송 시점",
  STAFF: "담당자",
};

/** 목록 (전체 → 과정 → 기수, 각각 이름순). `counts`는 범위 필터만 뺀 범위별 건수 (G26) */
export function templatesQuery(f: TemplateFilter) {
  return infiniteQueryOptions({
    queryKey: templateKeys.list(f),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/discord/message-templates", {
          params: {
            query: {
              limit: PAGE_SIZE,
              offset: pageParam,
              ...(f.scope ? { scope: f.scope } : {}),
              ...(f.category ? { category: f.category } : {}),
              ...(f.cohort ? { cohort_id: f.cohort } : f.bootcamp ? { bootcamp_id: f.bootcamp } : {}),
              ...(f.q ? { q: f.q } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
  });
}

export const templateQuery = (id: string) =>
  queryOptions({
    queryKey: templateKeys.detail(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/discord/message-templates/{template_id}", {
          params: { path: { template_id: id } },
        }),
      ),
  });

/** 시스템 변수·날짜 형식 (본문 변수 칩) */
export const messageVariablesQuery = queryOptions({
  queryKey: templateKeys.variables(),
  queryFn: () => unwrap(api.GET("/api/v1/admin/discord/message-variables", { params: { query: {} } })),
  staleTime: 10 * 60_000,
});

/**
 * 미리보기 (G12·G27): 기수·발송 시점·사용자 변수 값으로 본문을 치환한다. 읽기만 하는 요청이라 조회로 다룬다.
 * 기수가 없으면 검사만 하고 본문은 없다.
 */
export const messagePreviewQuery = (req: MessagePreviewRequest) =>
  queryOptions({
    queryKey: templateKeys.preview(req),
    queryFn: () => unwrap(api.POST("/api/v1/admin/discord/message-previews", { body: req })),
    staleTime: 60_000,
  });

export function useCreateTemplate() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: MessageTemplateCreate) => unwrap(api.POST("/api/v1/admin/discord/message-templates", { body })),
    onSuccess: (t) => {
      client.setQueryData(templateKeys.detail(t.id), t);
      return client.invalidateQueries({ queryKey: [...templateKeys.all, "list"] });
    },
  });
}

export function useUpdateTemplate(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: MessageTemplateUpdate) =>
      unwrap(
        api.PUT("/api/v1/admin/discord/message-templates/{template_id}", {
          params: { path: { template_id: id } },
          body,
        }),
      ),
    onSuccess: (t) => {
      client.setQueryData(templateKeys.detail(id), t);
      return client.invalidateQueries({ queryKey: [...templateKeys.all, "list"] });
    },
  });
}

export function useDeleteTemplate(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.DELETE("/api/v1/admin/discord/message-templates/{template_id}", {
          params: { path: { template_id: id } },
        }),
      ),
    onSuccess: () => {
      client.removeQueries({ queryKey: templateKeys.detail(id) });
      return client.invalidateQueries({ queryKey: [...templateKeys.all, "list"] });
    },
  });
}

/** 범위 이름: '공통' · '백엔드' · '백엔드 12기' */
export function scopeTarget(t: Pick<MessageTemplate, "scope" | "bootcamp_name" | "cohort_number">): string {
  if (t.scope === "COHORT") return `${t.bootcamp_name ?? ""} ${t.cohort_number ?? ""}기`.trim();
  if (t.scope === "BOOTCAMP") return t.bootcamp_name ?? "";
  return "모든 과정";
}

const MANAGE = "discord.message_template.manage";

/**
 * 템플릿을 쓸 수 있는지 (백엔드 규칙과 같게): 기수 템플릿은 그 기수 범위, 과정 템플릿은 그 과정 범위,
 * 공통 템플릿은 데이터 범위 전체만. 화면은 버튼을 숨기는 데만 쓰고 판정은 서버가 한다.
 */
export function canManageTemplate(
  access: Pick<StaffAccess, "is_super_admin" | "permissions">,
  target: { bootcampId: string | null; cohortId: string | null },
): boolean {
  if (access.is_super_admin) return true;
  return access.permissions.some(
    (p) =>
      p.code === MANAGE &&
      (p.is_global ||
        (target.cohortId !== null &&
          (p.cohort_ids.includes(target.cohortId) ||
            (target.bootcampId !== null && p.bootcamp_ids.includes(target.bootcampId)))) ||
        (target.cohortId === null && target.bootcampId !== null && p.bootcamp_ids.includes(target.bootcampId))),
  );
}

/**
 * 본문을 글자와 `{변수}` 조각으로 나눈다 (G12 문법: `{{`·`}}`는 중괄호 글자, `{` 다음 `}`까지가 변수).
 * 표시용이라 짝이 맞지 않는 중괄호는 글자로 둔다(검사는 서버).
 */
export function splitBody(body: string): { text: string; variable: boolean }[] {
  const parts: { text: string; variable: boolean }[] = [];
  let text = "";
  for (let i = 0; i < body.length; i++) {
    const ch = body[i];
    if ((ch === "{" || ch === "}") && body[i + 1] === ch) {
      text += ch;
      i++;
      continue;
    }
    if (ch === "{") {
      const end = body.indexOf("}", i + 1);
      const inner = end > i ? body.slice(i + 1, end) : "";
      if (end > i && inner && !inner.includes("{")) {
        if (text) parts.push({ text, variable: false });
        parts.push({ text: inner, variable: true });
        text = "";
        i = end;
        continue;
      }
    }
    text += ch;
  }
  if (text) parts.push({ text, variable: false });
  return parts;
}

/** 디스코드 한국어 표기처럼: '오늘 오후 3:42' · '어제 오전 9:05' · '2026. 12. 5. 오후 3:42' */
export function discordTimestamp(at: Date | string, now: Date = new Date()): string {
  const day = formatKst(at, "yyyy-MM-dd");
  const today = formatKst(now, "yyyy-MM-dd");
  const yesterday = formatKst(now.getTime() - 86_400_000, "yyyy-MM-dd");
  const time = formatKst(at, "a h:mm");
  if (day === today) return `오늘 ${time}`;
  if (day === yesterday) return `어제 ${time}`;
  return `${formatKst(at, "yyyy. M. d.")} ${time}`;
}

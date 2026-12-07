import type {
  GuildTemplate,
  GuildTemplateContent,
  TemplateCategory,
  TemplateChannel,
  TemplateOverwrite,
  TemplateRepeatSet,
  TemplateRole,
} from "./guild-templates";

/** 편집 중인 템플릿 (F132): 저장 전까지 화면에만 있고 [저장]으로 통째로 보낸다 */
export interface GuildTemplateDraft {
  name: string;
  description: string;
  /** 범위: 과정 id · 공통(null) · 아직 고르지 않음(undefined, 추가 때만) */
  bootcampId: string | null | undefined;
  content: GuildTemplateContent;
}

export const NAME_LIMIT = 50;
export const DESCRIPTION_LIMIT = 300;
export const MAX_VARIABLES = 10;
export const MAX_REPEAT_SETS = 10;
export const MAX_REPEAT_VARIABLES = 5;
export const MAX_REPEAT = 20;
export const VARIABLE_NAME_LIMIT = 20;
export const VALUE_LIMIT = 100;
export const REPEAT_LABEL_LIMIT = 30;
/** 시스템 변수와 반복 번호 (사용자 변수·기준 변수 이름으로 쓸 수 없다) */
export const RESERVED_NAMES = ["과정 코드", "과정명", "기수", "번호"];

const overwrites = (rows: readonly TemplateOverwrite[] | undefined): TemplateOverwrite[] =>
  (rows ?? []).map((o) => ({ role: o.role, view_channel: o.view_channel, send_messages: o.send_messages }));

const channel = (c: TemplateChannel): TemplateChannel => ({
  type: c.type,
  name: c.name,
  topic: c.topic ?? null,
  sync_permissions: c.sync_permissions,
  overwrites: overwrites(c.overwrites),
  repeat: c.repeat ?? null,
});

/** 선택 값 칸을 모두 채운 구성 (편집·변경 비교가 같은 모양을 쓰게) */
export function normalizeContent(c: GuildTemplateContent): GuildTemplateContent {
  return {
    variables: (c.variables ?? []).map((v) => ({ name: v.name, default: v.default ?? null })),
    repeat_sets: (c.repeat_sets ?? []).map((s): TemplateRepeatSet => ({
      key: s.key,
      label: s.label,
      input: s.input,
      default_count: s.default_count,
      variables: [...(s.variables ?? [])],
    })),
    roles: (c.roles ?? []).map((r): TemplateRole => ({
      key: r.key,
      name: r.name,
      color: r.color ?? null,
      hoist: r.hoist,
      mentionable: r.mentionable,
      permissions: [...(r.permissions ?? [])],
      repeat: r.repeat ?? null,
    })),
    everyone_permissions: c.everyone_permissions ? [...c.everyone_permissions] : null,
    categories: (c.categories ?? []).map((k): TemplateCategory => ({
      key: k.key,
      name: k.name,
      overwrites: overwrites(k.overwrites),
      channels: (k.channels ?? []).map(channel),
      repeat: k.repeat ?? null,
    })),
    channels: (c.channels ?? []).map(channel),
  };
}

export const EMPTY_CONTENT: GuildTemplateContent = normalizeContent({});

export function draftOf(t: GuildTemplate): GuildTemplateDraft {
  return {
    name: t.name,
    description: t.description ?? "",
    bootcampId: t.bootcamp_id,
    content: normalizeContent(t.content),
  };
}

/** 복제 (F132): 같은 구성 · 이름 '… 사본'. 범위는 그 범위에 쓸 수 있을 때만 그대로 */
export function copyDraft(t: GuildTemplate, canUseScope: boolean): GuildTemplateDraft {
  return {
    ...draftOf(t),
    name: `${t.name} 사본`.slice(0, NAME_LIMIT),
    bootcampId: canUseScope ? t.bootcamp_id : undefined,
  };
}

export function sameDraft(a: GuildTemplateDraft, b: GuildTemplateDraft): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** 새 키 (백엔드 형식 `^[a-z][a-z0-9_]{0,29}$`) */
export function newKey(prefix: string, taken: Iterable<string>): string {
  const used = new Set(taken);
  for (let i = 1; ; i++) {
    const key = `${prefix}_${i}`;
    if (!used.has(key)) return key;
  }
}

/**
 * 저장 전 화면 확인 (F132: 나머지는 서버가 검사하고 그 오류를 그대로 보여 준다).
 * 빈 이름·같은 이름처럼 칸에서 바로 고칠 수 있는 것만 본다.
 */
export function draftProblems(d: GuildTemplateDraft, creating: boolean): string[] {
  const problems: string[] = [];
  if (!d.name.trim()) problems.push("템플릿 이름을 입력하세요.");
  if (creating && d.bootcampId === undefined) problems.push("범위(과정 또는 공통)를 고르세요.");
  const variables = (d.content.variables ?? []).map((v) => v.name.trim());
  if (variables.some((n) => !n)) problems.push("사용자 변수 이름을 입력하세요.");
  if (new Set(variables).size !== variables.length) problems.push("같은 이름의 사용자 변수가 있어요.");
  if (variables.some((n) => RESERVED_NAMES.includes(n)))
    problems.push("사용자 변수 이름에 과정 코드·과정명·기수·번호는 쓸 수 없어요.");
  for (const s of d.content.repeat_sets ?? []) {
    if (!s.label.trim()) problems.push("반복 기준 이름을 입력하세요.");
    if (s.input === "NAMES" && !(s.variables ?? []).length)
      problems.push(`반복 기준 '${s.label || "이름 없음"}': 목록 적용에는 기준 변수가 하나 이상 필요해요.`);
  }
  return [...new Set(problems)];
}

/** 저장 요청의 구성: 이름·기본값 앞뒤 공백을 지운다 */
export function contentForSave(c: GuildTemplateContent): GuildTemplateContent {
  const n = normalizeContent(c);
  return {
    ...n,
    variables: (n.variables ?? []).map((v) => ({ name: v.name.trim(), default: v.default?.trim() || null })),
    repeat_sets: (n.repeat_sets ?? []).map((s) => ({
      ...s,
      label: s.label.trim(),
      variables: s.input === "NAMES" ? (s.variables ?? []).map((v) => v.trim()) : [],
    })),
  };
}

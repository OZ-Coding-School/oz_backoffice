import type {
  GuildTemplate,
  GuildTemplateContent,
  TemplateCategory,
  TemplateChannel,
  TemplateGroup,
  TemplateOverwrite,
  TemplateRole,
  TemplateRoleStyle,
} from "./guild-templates";
import { GROUP_KIND_PREFIX, GROUP_ROLE, groupVariable } from "./guild-templates";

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
export const MAX_GROUPS = 20;
export const VARIABLE_NAME_LIMIT = 20;
export const VALUE_LIMIT = 100;
export const ITEM_NAME_LIMIT = 100;
export const MAX_ROLES = 50;
export const MAX_CATEGORIES = 20;
export const MAX_CHANNELS = 100;
export const MAX_CHANNELS_PER_CATEGORY = 50;
export const MAX_OVERWRITES = 20;
export const TOPIC_LIMIT = 1024;
/** 적용할 때 기수 값으로 바뀌는 시스템 변수 */
export const SYSTEM_VARIABLES = ["과정 코드", "과정명", "기수"];
/** 사용자 변수 이름으로 쓸 수 없는 이름 */
export const RESERVED_NAMES = SYSTEM_VARIABLES;
/** 새 역할의 기본 권한 (원본 편집기와 같음) */
export const NEW_ROLE_PERMISSIONS = ["VIEW_CHANNEL", "SEND_MESSAGES"] as const;

const overwrites = (rows: readonly TemplateOverwrite[] | undefined): TemplateOverwrite[] =>
  (rows ?? []).map((o) => ({ role: o.role, view_channel: o.view_channel, send_messages: o.send_messages }));

const style = (r: TemplateRoleStyle | null | undefined): TemplateRoleStyle => ({
  color: r?.color ?? null,
  hoist: r?.hoist ?? false,
  mentionable: r?.mentionable ?? false,
  permissions: [...(r?.permissions ?? [])],
});

const channel = (c: TemplateChannel): TemplateChannel => ({
  type: c.type,
  name: c.name,
  topic: c.topic ?? null,
  sync_permissions: c.sync_permissions,
  overwrites: overwrites(c.overwrites),
  per_group: c.per_group ?? false,
});

const group = (g: TemplateGroup | null | undefined): TemplateGroup | null =>
  g
    ? {
        prefix: g.prefix ?? "",
        example_values: [...(g.example_values ?? [])],
        role: style(g.role),
        role_kinds: (g.role_kinds ?? []).map((k) => ({ name: k.name, ...style(k) })),
      }
    : null;

/** 선택 값 칸을 모두 채운 구성 (편집·변경 비교가 같은 모양을 쓰게) */
export function normalizeContent(c: GuildTemplateContent): GuildTemplateContent {
  return {
    kind: c.kind ?? "BASIC",
    variables: (c.variables ?? []).map((v) => ({ name: v.name, default: v.default ?? null })),
    group: group(c.group),
    roles: (c.roles ?? []).map((r): TemplateRole => ({ key: r.key, name: r.name, ...style(r) })),
    everyone_permissions: c.everyone_permissions ? [...c.everyone_permissions] : null,
    categories: (c.categories ?? []).map((k): TemplateCategory => ({
      key: k.key,
      name: k.name,
      overwrites: overwrites(k.overwrites),
      channels: (k.channels ?? []).map(channel),
      per_group: k.per_group ?? false,
    })),
    channels: (c.channels ?? []).map(channel),
  };
}

export const EMPTY_CONTENT: GuildTemplateContent = normalizeContent({ kind: "BASIC" });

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

/** 이름에 쓴 변수 이름들 (`{기수}` → 기수) */
export function usedVariables(text: string): string[] {
  return [...text.matchAll(/\{([^{}]+)\}/g)].map((m) => (m[1] ?? "").trim());
}

/** 그 항목 이름에 쓸 수 있는 변수: 시스템·사용자 변수, 그룹마다 만드는 항목이면 그룹 변수 (G36) */
export function variableNames(content: GuildTemplateContent, perGroup: boolean): string[] {
  const names = [...SYSTEM_VARIABLES, ...(content.variables ?? []).map((v) => v.name.trim()).filter(Boolean)];
  const variable = groupVariable(content);
  if (perGroup && variable) names.push(variable);
  return [...new Set(names)];
}

/** 이름 칸 확인: 빈 이름, 쓸 수 없는 변수, 그룹마다 만드는 항목인데 그룹 변수가 없음 */
export function nameProblems(
  content: GuildTemplateContent,
  name: string,
  perGroup: boolean,
  /** 그룹마다 만드는 카테고리 안 채널은 이름이 같아도 된다 (카테고리를 따라 만들어짐) */
  needsGroupVariable = true,
): string[] {
  const problems: string[] = [];
  if (!name.trim()) problems.push("이름을 입력하세요.");
  const allowed = new Set(variableNames(content, perGroup));
  const used = usedVariables(name);
  const unknown = [...new Set(used.filter((v) => !allowed.has(v)))];
  if (unknown.length) problems.push(`쓸 수 없는 변수가 있어요: ${unknown.map((v) => `{${v}}`).join(" ")}`);
  const variable = groupVariable(content);
  if (perGroup && needsGroupVariable && variable && name.trim() && !used.includes(variable))
    problems.push(`그룹마다 만드는 항목은 이름에 {${variable}}이(가) 있어야 해요.`);
  return problems;
}

/** 쓸 수 없는 변수 (주제처럼 빈 값이 되는 칸) */
export function unknownVariables(content: GuildTemplateContent, text: string, perGroup: boolean): string[] {
  const allowed = new Set(variableNames(content, perGroup));
  return [...new Set(usedVariables(text).filter((v) => !allowed.has(v)))];
}

/** 권한 줄 확인: 서버 역할 이름에는 변수 금지, 그룹 역할은 그룹마다 만드는 항목에만 (G36) */
export function overwriteProblems(
  content: GuildTemplateContent,
  rows: readonly TemplateOverwrite[] | undefined,
  perGroup: boolean,
): string[] {
  const roles = new Set((content.roles ?? []).map((r) => r.key));
  const kinds = new Set((content.group?.role_kinds ?? []).map((k) => k.name));
  const problems: string[] = [];
  for (const o of rows ?? []) {
    if (o.role === "@everyone" || roles.has(o.role)) continue;
    if (o.role === GROUP_ROLE || o.role.startsWith(GROUP_KIND_PREFIX)) {
      if (!perGroup || !content.group)
        problems.push("그룹 역할은 그룹마다 만드는 카테고리·채널 권한에만 쓸 수 있어요.");
      else if (o.role !== GROUP_ROLE && !kinds.has(o.role.slice(GROUP_KIND_PREFIX.length)))
        problems.push(`없는 역할 구분이에요: ${o.role.slice(GROUP_KIND_PREFIX.length)}`);
    } else if (/[{}]/.test(o.role)) {
      problems.push(`서버 역할 이름 '${o.role}'에는 변수를 쓸 수 없어요.`);
    }
  }
  return problems;
}

/** 그룹마다 만드는 항목인지 (그룹형 템플릿에서만) */
export const perGroupOf = (content: GuildTemplateContent, item: { per_group?: boolean } | null | undefined) =>
  !!content.group && !!item?.per_group;

/** 그 역할을 쓰는 카테고리·채널 권한 줄 수 */
export function roleUsage(content: GuildTemplateContent, roleKey: string): number {
  const count = (rows: readonly TemplateOverwrite[] | undefined) =>
    (rows ?? []).filter((o) => o.role === roleKey).length;
  return (
    (content.channels ?? []).reduce((n, ch) => n + count(ch.overwrites), 0) +
    (content.categories ?? []).reduce(
      (n, k) => n + count(k.overwrites) + (k.channels ?? []).reduce((m, ch) => m + count(ch.overwrites), 0),
      0,
    )
  );
}

/** 역할을 지우고 그 역할의 카테고리·채널 권한 줄도 지운다 (원본 편집기와 같음) */
export function removeRole(content: GuildTemplateContent, roleKey: string): GuildTemplateContent {
  const strip = (rows: readonly TemplateOverwrite[] | undefined) => (rows ?? []).filter((o) => o.role !== roleKey);
  const stripChannel = (ch: TemplateChannel): TemplateChannel => ({ ...ch, overwrites: strip(ch.overwrites) });
  return {
    ...content,
    roles: (content.roles ?? []).filter((r) => r.key !== roleKey),
    channels: (content.channels ?? []).map(stripChannel),
    categories: (content.categories ?? []).map((k) => ({
      ...k,
      overwrites: strip(k.overwrites),
      channels: (k.channels ?? []).map(stripChannel),
    })),
  };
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
    problems.push("사용자 변수 이름에 과정 코드·과정명·기수는 쓸 수 없어요.");
  (d.content.roles ?? []).forEach((r, i) => {
    for (const p of nameProblems(d.content, r.name, false))
      problems.push(`역할 ${i + 1}번째(${r.name.trim() || "이름 없음"}): ${p}`);
  });
  const c = d.content;
  const channelProblems = (ch: TemplateChannel, loc: string, category: TemplateCategory | null) => {
    const inherited = perGroupOf(c, category);
    const perGroup = inherited || perGroupOf(c, ch);
    const label = `${loc}(${ch.name.trim() || "이름 없음"})`;
    for (const p of nameProblems(c, ch.name, perGroup, !inherited)) problems.push(`${label}: ${p}`);
    if (ch.type === "TEXT" && ch.topic) {
      const unknown = unknownVariables(c, ch.topic, perGroup);
      if (unknown.length)
        problems.push(`${label}: 주제에 쓸 수 없는 변수가 있어요: ${unknown.map((v) => `{${v}}`).join(" ")}`);
    }
    if (!(category && ch.sync_permissions))
      for (const p of overwriteProblems(c, ch.overwrites, perGroup)) problems.push(`${label}: ${p}`);
    if (inherited && ch.per_group)
      problems.push(`${label}: 그룹마다 만드는 카테고리 안 채널은 카테고리를 따라 만들어져요.`);
  };
  (c.channels ?? []).forEach((ch, i) => channelProblems(ch, `카테고리 밖 채널 ${i + 1}번째`, null));
  (c.categories ?? []).forEach((k, i) => {
    const label = `카테고리 ${i + 1}번째(${k.name.trim() || "이름 없음"})`;
    const perGroup = perGroupOf(c, k);
    for (const p of nameProblems(c, k.name, perGroup)) problems.push(`${label}: ${p}`);
    for (const p of overwriteProblems(c, k.overwrites, perGroup)) problems.push(`${label}: ${p}`);
    (k.channels ?? []).forEach((ch, j) => channelProblems(ch, `${label} 채널 ${j + 1}번째`, k));
  });
  return [...new Set(problems)];
}

/** 저장할 채널: 이름·주제 정리, 음성은 주제 없음, 카테고리 밖이면 동기화 없음, 동기화면 권한 줄 없음 */
function channelForSave(ch: TemplateChannel, inCategory: boolean): TemplateChannel {
  const sync = inCategory && ch.sync_permissions;
  return {
    ...ch,
    name: ch.name.trim(),
    topic: ch.type === "TEXT" ? ch.topic?.trim() || null : null,
    sync_permissions: sync,
    overwrites: sync ? [] : (ch.overwrites ?? []),
  };
}

/** 저장 요청의 구성: 이름·기본값 앞뒤 공백을 지운다 */
export function contentForSave(c: GuildTemplateContent): GuildTemplateContent {
  const n = normalizeContent(c);
  return {
    ...n,
    variables: (n.variables ?? []).map((v) => ({ name: v.name.trim(), default: v.default?.trim() || null })),
    group: n.group
      ? {
          ...n.group,
          example_values: (n.group.example_values ?? []).map((v) => v.trim()),
          role_kinds: (n.group.role_kinds ?? []).map((k) => ({ ...k, name: k.name.trim() })),
        }
      : null,
    roles: (n.roles ?? []).map((r) => ({ ...r, name: r.name.trim() })),
    channels: (n.channels ?? []).map((ch) => channelForSave(ch, false)),
    categories: (n.categories ?? []).map((k) => ({
      ...k,
      name: k.name.trim(),
      channels: (k.channels ?? []).map((ch) => channelForSave(ch, true)),
    })),
  };
}

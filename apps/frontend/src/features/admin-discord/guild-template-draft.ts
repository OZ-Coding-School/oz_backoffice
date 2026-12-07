import type {
  GuildTemplate,
  GuildTemplateContent,
  TemplateCategory,
  TemplateChannel,
  TemplateOverwrite,
  TemplateOwnRole,
  TemplateRepeatSet,
  TemplateRole,
} from "./guild-templates";
import { ownRoles, repeatSetsOf, repeatVariable, type ItemRepeats } from "./guild-templates";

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
export const MAX_REPEAT = 20;
export const VARIABLE_NAME_LIMIT = 20;
export const VALUE_LIMIT = 100;
export const REPEAT_LABEL_LIMIT = 20;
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

const ownRole = (r: TemplateOwnRole | null | undefined): TemplateOwnRole | null =>
  r
    ? {
        key: r.key,
        name: r.name,
        color: r.color ?? null,
        hoist: r.hoist,
        mentionable: r.mentionable,
        permissions: [...(r.permissions ?? [])],
      }
    : null;

const channel = (c: TemplateChannel): TemplateChannel => ({
  type: c.type,
  name: c.name,
  topic: c.topic ?? null,
  sync_permissions: c.sync_permissions,
  overwrites: overwrites(c.overwrites),
  range_repeat: c.range_repeat ?? null,
  list_repeat: c.list_repeat ?? null,
  own_role: ownRole(c.own_role),
});

/** 선택 값 칸을 모두 채운 구성 (편집·변경 비교가 같은 모양을 쓰게) */
export function normalizeContent(c: GuildTemplateContent): GuildTemplateContent {
  return {
    variables: (c.variables ?? []).map((v) => ({ name: v.name, default: v.default ?? null })),
    repeat_sets: (c.repeat_sets ?? []).map((s): TemplateRepeatSet => ({
      key: s.key,
      label: s.label,
      kind: s.kind,
      default_start: s.default_start,
      default_end: s.default_end,
      default_values: [...(s.default_values ?? [])],
    })),
    roles: (c.roles ?? []).map((r): TemplateRole => ({
      key: r.key,
      name: r.name,
      color: r.color ?? null,
      hoist: r.hoist,
      mentionable: r.mentionable,
      permissions: [...(r.permissions ?? [])],
      range_repeat: r.range_repeat ?? null,
      list_repeat: r.list_repeat ?? null,
    })),
    everyone_permissions: c.everyone_permissions ? [...c.everyone_permissions] : null,
    categories: (c.categories ?? []).map((k): TemplateCategory => ({
      key: k.key,
      name: k.name,
      overwrites: overwrites(k.overwrites),
      channels: (k.channels ?? []).map(channel),
      range_repeat: k.range_repeat ?? null,
      list_repeat: k.list_repeat ?? null,
      own_role: ownRole(k.own_role),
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

/** 이름에 쓴 변수 이름들 (`{기수}` → 기수) */
export function usedVariables(text: string): string[] {
  return [...text.matchAll(/\{([^{}]+)\}/g)].map((m) => (m[1] ?? "").trim());
}

/** 그 항목 이름에 쓸 수 있는 변수: 시스템·사용자 변수, 여러 개 만드는 항목이면 그 반복 값 (G31) */
export function variableNames(content: GuildTemplateContent, repeats: ItemRepeats | null | undefined): string[] {
  const names = [...SYSTEM_VARIABLES, ...(content.variables ?? []).map((v) => v.name.trim()).filter(Boolean)];
  names.push(...repeatSetsOf(content, repeats).map(repeatVariable));
  return [...new Set(names)];
}

/** 이름 칸 확인: 빈 이름, 쓸 수 없는 변수, 여러 개 만드는 항목인데 반복 값이 없음 */
export function nameProblems(
  content: GuildTemplateContent,
  name: string,
  repeats: ItemRepeats | null | undefined,
  /** 여러 개 만드는 카테고리 안 채널은 이름이 같아도 된다 (카테고리를 따라 만들어짐) */
  needsRepeatVariable = true,
): string[] {
  const problems: string[] = [];
  if (!name.trim()) problems.push("이름을 입력하세요.");
  const allowed = new Set(variableNames(content, repeats));
  const used = usedVariables(name);
  const unknown = [...new Set(used.filter((v) => !allowed.has(v)))];
  if (unknown.length) problems.push(`쓸 수 없는 변수가 있어요: ${unknown.map((v) => `{${v}}`).join(" ")}`);
  if (needsRepeatVariable && name.trim()) {
    const missing = repeatSetsOf(content, repeats)
      .map(repeatVariable)
      .filter((v) => !used.includes(v));
    if (missing.length)
      problems.push(`여러 개 만드는 항목은 이름에 ${missing.map((v) => `{${v}}`).join(" ")}이(가) 있어야 해요.`);
  }
  return problems;
}

/** 쓸 수 없는 변수 (주제처럼 빈 값이 되는 칸) */
export function unknownVariables(
  content: GuildTemplateContent,
  text: string,
  repeats: ItemRepeats | null | undefined,
): string[] {
  const allowed = new Set(variableNames(content, repeats));
  return [...new Set(usedVariables(text).filter((v) => !allowed.has(v)))];
}

const repeated = (x: ItemRepeats | null | undefined) => !!(x?.range_repeat || x?.list_repeat);

/** 권한 줄 확인: 서버 역할 이름에는 변수 금지, 여러 개 만드는 역할·다른 항목의 전용 역할은 못 씀 (G31) */
export function overwriteProblems(
  content: GuildTemplateContent,
  rows: readonly TemplateOverwrite[] | undefined,
  own: readonly string[] = [],
): string[] {
  const roles = content.roles ?? [];
  const owned = new Set(ownRoles(content).map((r) => r.key));
  const problems: string[] = [];
  for (const o of rows ?? []) {
    if (o.role === "@everyone" || own.includes(o.role)) continue;
    const role = roles.find((r) => r.key === o.role);
    if (role) {
      if (repeated(role)) problems.push(`여러 개 만드는 역할 '${role.name}'은 카테고리·채널 권한에 쓸 수 없어요.`);
    } else if (owned.has(o.role)) {
      problems.push("다른 항목의 전용 역할은 권한에 쓸 수 없어요.");
    } else if (/[{}]/.test(o.role)) {
      problems.push(`서버 역할 이름 '${o.role}'에는 변수를 쓸 수 없어요.`);
    }
  }
  return problems;
}

/** 이 항목의 권한 줄에 고를 수 있는 템플릿 역할: 하나씩 만드는 역할 (+ 전용 역할은 따로) */
export function overwriteRoleOptions(content: GuildTemplateContent): TemplateRole[] {
  return (content.roles ?? []).filter((r) => !repeated(r));
}

/** 항목(또는 상위 카테고리)의 전용 역할 키 */
export function ownKeys(...items: ({ own_role?: TemplateOwnRole | null } | null | undefined)[]): string[] {
  return items.flatMap((x) => (x?.own_role ? [x.own_role.key] : []));
}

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
  for (const s of d.content.repeat_sets ?? []) if (!s.label.trim()) problems.push("여러 개 만들기 이름을 입력하세요.");
  (d.content.roles ?? []).forEach((r, i) => {
    for (const p of nameProblems(d.content, r.name, r))
      problems.push(`역할 ${i + 1}번째(${r.name.trim() || "이름 없음"}): ${p}`);
  });
  const c = d.content;
  const channelProblems = (ch: TemplateChannel, loc: string, category: TemplateCategory | null) => {
    const inherited = repeated(category);
    const context = inherited ? category : ch;
    const label = `${loc}(${ch.name.trim() || "이름 없음"})`;
    for (const p of nameProblems(c, ch.name, context, !inherited)) problems.push(`${label}: ${p}`);
    if (ch.type === "TEXT" && ch.topic) {
      const unknown = unknownVariables(c, ch.topic, context);
      if (unknown.length)
        problems.push(`${label}: 주제에 쓸 수 없는 변수가 있어요: ${unknown.map((v) => `{${v}}`).join(" ")}`);
    }
    if (!(category && ch.sync_permissions))
      for (const p of overwriteProblems(c, ch.overwrites, inherited ? ownKeys(category) : ownKeys(ch)))
        problems.push(`${label}: ${p}`);
    if (inherited && ch.own_role)
      problems.push(`${label}: 여러 개 만드는 카테고리 안 채널은 카테고리의 전용 역할을 써요.`);
    else ownRoleProblems(ch, label);
  };
  // 전용 역할 (F139): 여러 개 만드는 항목에만, 이름에는 항목의 반복 값
  const ownRoleProblems = (item: ItemRepeats & { own_role?: TemplateOwnRole | null }, label: string) => {
    if (!item.own_role) return;
    if (!repeated(item)) problems.push(`${label}: 전용 역할은 여러 개 만드는 항목에만 둘 수 있어요.`);
    else for (const p of nameProblems(c, item.own_role.name, item)) problems.push(`${label} 전용 역할: ${p}`);
  };
  (c.channels ?? []).forEach((ch, i) => channelProblems(ch, `카테고리 밖 채널 ${i + 1}번째`, null));
  (c.categories ?? []).forEach((k, i) => {
    const label = `카테고리 ${i + 1}번째(${k.name.trim() || "이름 없음"})`;
    for (const p of nameProblems(c, k.name, k)) problems.push(`${label}: ${p}`);
    if (repeated(k) && (k.channels ?? []).some(repeated))
      problems.push(`${label}: 여러 개 만드는 카테고리 안 채널은 카테고리를 따라 만들어져요.`);
    for (const p of overwriteProblems(c, k.overwrites, ownKeys(k))) problems.push(`${label}: ${p}`);
    ownRoleProblems(k, label);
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
    repeat_sets: (n.repeat_sets ?? []).map((s) => ({
      ...s,
      label: s.label.trim(),
      default_values: s.kind === "LIST" ? (s.default_values ?? []).map((v) => v.trim()) : [],
    })),
    roles: (n.roles ?? []).map((r) => ({ ...r, name: r.name.trim() })),
    channels: (n.channels ?? []).map((ch) => channelForSave(ch, false)),
    categories: (n.categories ?? []).map((k) => ({
      ...k,
      name: k.name.trim(),
      channels: (k.channels ?? []).map((ch) => channelForSave(ch, true)),
    })),
  };
}

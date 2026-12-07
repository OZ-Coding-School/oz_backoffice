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
export const ITEM_NAME_LIMIT = 100;
export const MAX_ROLES = 50;
export const MAX_CATEGORIES = 20;
export const MAX_CHANNELS = 100;
export const MAX_CHANNELS_PER_CATEGORY = 50;
export const MAX_OVERWRITES = 20;
export const TOPIC_LIMIT = 1024;
/** 적용할 때 기수 값으로 바뀌는 시스템 변수 */
export const SYSTEM_VARIABLES = ["과정 코드", "과정명", "기수"];
/** 반복 항목의 번호 변수 */
export const REPEAT_NUMBER = "번호";
/** 시스템 변수와 반복 번호 (사용자 변수·기준 변수 이름으로 쓸 수 없다) */
export const RESERVED_NAMES = [...SYSTEM_VARIABLES, REPEAT_NUMBER];
export const INPUT_OPTIONS = [
  { value: "COUNT", label: "개수 반복" },
  { value: "NAMES", label: "목록 적용" },
] as const;
/** 새 역할의 기본 권한 (원본 편집기와 같음) */
export const NEW_ROLE_PERMISSIONS = ["VIEW_CHANNEL", "SEND_MESSAGES"] as const;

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

/** 이름에 쓴 변수 이름들 (`{기수}` → 기수) */
export function usedVariables(text: string): string[] {
  return [...text.matchAll(/\{([^{}]+)\}/g)].map((m) => (m[1] ?? "").trim());
}

/** 그 항목 이름에 쓸 수 있는 변수: 시스템·사용자 변수, 반복 항목이면 {번호}와 그 기준 변수 */
export function variableNames(content: GuildTemplateContent, repeatKey: string | null | undefined): string[] {
  const names = [...SYSTEM_VARIABLES, ...(content.variables ?? []).map((v) => v.name.trim()).filter(Boolean)];
  const set = (content.repeat_sets ?? []).find((s) => s.key === repeatKey);
  if (set) names.push(REPEAT_NUMBER, ...(set.input === "NAMES" ? (set.variables ?? []) : []));
  return [...new Set(names)];
}

/** 이름 칸 확인: 빈 이름, 쓸 수 없는 변수, 반복 항목인데 반복 변수가 없음 */
export function nameProblems(
  content: GuildTemplateContent,
  name: string,
  repeatKey: string | null | undefined,
  /** 반복 카테고리 안 채널은 이름이 같아도 된다 (카테고리와 함께 반복) */
  needsRepeatVariable = true,
): string[] {
  const problems: string[] = [];
  if (!name.trim()) problems.push("이름을 입력하세요.");
  const allowed = new Set(variableNames(content, repeatKey));
  const unknown = [...new Set(usedVariables(name).filter((v) => !allowed.has(v)))];
  if (unknown.length) problems.push(`쓸 수 없는 변수가 있어요: ${unknown.map((v) => `{${v}}`).join(" ")}`);
  const set = (content.repeat_sets ?? []).find((s) => s.key === repeatKey);
  if (set && needsRepeatVariable) {
    const repeatNames = new Set([REPEAT_NUMBER, ...(set.input === "NAMES" ? (set.variables ?? []) : [])]);
    if (name.trim() && !usedVariables(name).some((v) => repeatNames.has(v)))
      problems.push("반복 항목은 이름에 반복 변수({번호} 또는 기준 변수)가 있어야 해요.");
  }
  return problems;
}

/** 쓸 수 없는 변수 (주제처럼 빈 값이 되는 칸) */
export function unknownVariables(
  content: GuildTemplateContent,
  text: string,
  repeatKey: string | null | undefined,
): string[] {
  const allowed = new Set(variableNames(content, repeatKey));
  return [...new Set(usedVariables(text).filter((v) => !allowed.has(v)))];
}

/** 권한 줄 확인: 서버 역할 이름에는 변수 금지, 반복 역할은 같은 반복 기준 항목에서만 */
export function overwriteProblems(
  content: GuildTemplateContent,
  rows: readonly TemplateOverwrite[] | undefined,
  repeatKey: string | null | undefined,
): string[] {
  const roles = content.roles ?? [];
  const problems: string[] = [];
  for (const o of rows ?? []) {
    if (o.role === "@everyone") continue;
    const role = roles.find((r) => r.key === o.role);
    if (!role) {
      if (/[{}]/.test(o.role)) problems.push(`서버 역할 이름 '${o.role}'에는 변수를 쓸 수 없어요.`);
    } else if (role.repeat && role.repeat !== (repeatKey ?? null)) {
      problems.push(`반복 역할 '${role.name}'은 같은 반복 기준 항목에서만 권한을 줄 수 있어요.`);
    }
  }
  return problems;
}

/** 이 항목의 권한 줄에 고를 수 있는 템플릿 역할: 반복 없는 역할 + 같은 반복 기준 역할 */
export function overwriteRoleOptions(
  content: GuildTemplateContent,
  repeatKey: string | null | undefined,
): TemplateRole[] {
  return (content.roles ?? []).filter((r) => !r.repeat || r.repeat === repeatKey);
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
    problems.push("사용자 변수 이름에 과정 코드·과정명·기수·번호는 쓸 수 없어요.");
  for (const s of d.content.repeat_sets ?? []) {
    if (!s.label.trim()) problems.push("반복 기준 이름을 입력하세요.");
    if (s.input === "NAMES" && !(s.variables ?? []).length)
      problems.push(`반복 기준 '${s.label || "이름 없음"}': 목록 적용에는 기준 변수가 하나 이상 필요해요.`);
  }
  (d.content.roles ?? []).forEach((r, i) => {
    for (const p of nameProblems(d.content, r.name, r.repeat))
      problems.push(`역할 ${i + 1}번째(${r.name.trim() || "이름 없음"}): ${p}`);
  });
  const c = d.content;
  const channelProblems = (ch: TemplateChannel, loc: string, category: TemplateCategory | null) => {
    const context = category?.repeat ?? ch.repeat;
    const label = `${loc}(${ch.name.trim() || "이름 없음"})`;
    for (const p of nameProblems(c, ch.name, context, !category?.repeat)) problems.push(`${label}: ${p}`);
    if (ch.type === "TEXT" && ch.topic) {
      const unknown = unknownVariables(c, ch.topic, context);
      if (unknown.length)
        problems.push(`${label}: 주제에 쓸 수 없는 변수가 있어요: ${unknown.map((v) => `{${v}}`).join(" ")}`);
    }
    if (!(category && ch.sync_permissions))
      for (const p of overwriteProblems(c, ch.overwrites, context)) problems.push(`${label}: ${p}`);
  };
  (c.channels ?? []).forEach((ch, i) => channelProblems(ch, `카테고리 밖 채널 ${i + 1}번째`, null));
  (c.categories ?? []).forEach((k, i) => {
    const label = `카테고리 ${i + 1}번째(${k.name.trim() || "이름 없음"})`;
    for (const p of nameProblems(c, k.name, k.repeat)) problems.push(`${label}: ${p}`);
    if (k.repeat && (k.channels ?? []).some((ch) => ch.repeat))
      problems.push(`${label}: 반복 카테고리 안 채널은 따로 반복할 수 없어요. 채널의 반복을 끄세요.`);
    for (const p of overwriteProblems(c, k.overwrites, k.repeat)) problems.push(`${label}: ${p}`);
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
      variables: s.input === "NAMES" ? (s.variables ?? []).map((v) => v.trim()) : [],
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

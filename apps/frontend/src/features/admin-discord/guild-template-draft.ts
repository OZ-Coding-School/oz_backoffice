import type {
  GroupOverride,
  GuildTemplate,
  GuildTemplateContent,
  TemplateCategory,
  TemplateChannel,
  TemplateGroup,
  TemplateOverwrite,
  TemplateRole,
  TemplateRoleStyle,
} from "./guild-templates";
import type { TemplateKind } from "./guild-templates";
import {
  DEFAULT_GROUP_CATEGORY_NAME,
  defaultGroupRoleName,
  EVERYONE,
  GROUP_CATEGORY_KEY,
  GROUP_KIND_PREFIX,
  GROUP_ROLE,
  groupRoleEntries,
  groupVariable,
  isGroupCategory,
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
export const ROLE_KIND_LIMIT = 20;
export const MAX_ROLE_KINDS = 10;
/** 그룹 정보 단계의 문제 문장 머리 (단계별로 나눌 때 쓴다) */
export const GROUP_PROBLEM = "그룹 정보";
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
        role_name: g.role_name ?? "",
        example_values: [...(g.example_values ?? [])],
        role: style(g.role),
        role_kinds: (g.role_kinds ?? []).map((k) => ({ name: k.name, role_name: k.role_name ?? "", ...style(k) })),
        overrides: (g.overrides ?? []).map((o) => ({
          value: o.value,
          role: o.role ? style(o.role) : null,
          role_kinds: (o.role_kinds ?? []).map((k) => ({ name: k.name, ...style(k) })),
        })),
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
 * 유형 바꾸기 (F144, 추가·복제 때만): 기본 템플릿이면 그룹 정보를 빼고, 그룹형이면 그룹 정보를 두되
 * 앞말이 이전 유형의 기본값 그대로면 새 유형의 기본값으로 바꾼다.
 * 그룹형은 공통 역할·@everyone 권한을 두지 않으므로 빼고, 그 역할을 쓰던 권한 줄도 지운다 (G39).
 */
export function withKind(content: GuildTemplateContent, kind: TemplateKind): GuildTemplateContent {
  if (kind === "BASIC") {
    // 기본 그룹 카테고리는 그룹형에만 있다 (F146)
    const categories = (content.categories ?? []).filter((k) => !isGroupCategory(k));
    const plain = <T extends { per_group?: boolean }>(x: T): T => ({ ...x, per_group: false });
    const strip = (rows: readonly TemplateOverwrite[] | undefined) =>
      (rows ?? []).filter((o) => o.role !== GROUP_ROLE && !o.role.startsWith(GROUP_KIND_PREFIX));
    return {
      ...content,
      kind,
      group: null,
      channels: (content.channels ?? []).map((ch) => ({ ...plain(ch), overwrites: strip(ch.overwrites) })),
      categories: categories.map((k) => ({
        ...plain(k),
        overwrites: strip(k.overwrites),
        channels: (k.channels ?? []).map((ch) => ({ ...plain(ch), overwrites: strip(ch.overwrites) })),
      })),
    };
  }
  const previous = content.kind && content.kind !== "BASIC" ? content.kind : null;
  const g = content.group;
  const bare = (content.roles ?? []).reduce((c, r) => removeRole(c, r.key), content);
  // 그룹 역할 이름이 이전 유형의 기본값 그대로면 새 유형의 기본값으로 (G37)
  const follow = (name: string, roleKind?: string) =>
    previous && name === defaultGroupRoleName(previous, roleKind) ? defaultGroupRoleName(kind, roleKind) : name;
  // 기본 그룹 카테고리 이름이 이전 유형의 기본값 그대로면 새 유형의 기본값으로
  const renamed = (bare.categories ?? []).map((k) =>
    isGroupCategory(k) && previous && k.name === DEFAULT_GROUP_CATEGORY_NAME[previous]
      ? { ...k, name: DEFAULT_GROUP_CATEGORY_NAME[kind] }
      : k,
  );
  return withGroupCategory({
    ...bare,
    everyone_permissions: null,
    categories: renamed,
    kind,
    group: g
      ? {
          ...g,
          role_name: follow(g.role_name),
          role_kinds: (g.role_kinds ?? []).map((k) => ({ ...k, role_name: follow(k.role_name, k.name) })),
        }
      : {
          role_name: defaultGroupRoleName(kind),
          example_values: [""],
          role: style(null),
          role_kinds: [],
        },
  });
}

/** 공통 항목 먼저, 그룹마다 항목은 뒤로 (F149). 각 묶음 안의 순서는 그대로 */
function groupLast<T extends { per_group?: boolean }>(items: readonly T[]): T[] {
  return [...items.filter((x) => !x.per_group), ...items.filter((x) => !!x.per_group)];
}

/**
 * 그룹형 템플릿의 순서 (F149): 공통 카테고리 다음에 그룹마다 카테고리, 카테고리 밖·공통 카테고리 안에서도
 * 공통 채널 다음에 그룹마다 채널. 그룹형이 아니면 그대로.
 */
export function orderByGroup(content: GuildTemplateContent): GuildTemplateContent {
  if (!content.group) return content;
  return {
    ...content,
    channels: groupLast(content.channels ?? []),
    categories: groupLast(content.categories ?? []).map((k) =>
      k.per_group ? k : { ...k, channels: groupLast(k.channels ?? []) },
    ),
  };
}

/** 공통 항목은 그룹마다 항목 앞(공통 묶음 끝)에, 그룹마다 항목은 맨 끝에 넣을 자리 (F149) */
export function groupInsertIndex(items: readonly { per_group?: boolean }[], perGroup: boolean): number {
  if (perGroup) return items.length;
  const first = items.findIndex((x) => !!x.per_group);
  return first < 0 ? items.length : first;
}

/**
 * 그룹형 템플릿에 기본 그룹 카테고리가 없으면 그룹마다 카테고리 맨 앞에 넣고 순서를 맞춘다 (F146·F149):
 * 이름은 유형별 기본값, 비공개(@everyone 보기 거부) + 같은 그룹의 그룹 역할 보기 허용.
 * 키 'group'이 다른 용도로 쓰이면 넣지 않는다.
 */
export function withGroupCategory(content: GuildTemplateContent): GuildTemplateContent {
  const kind = content.kind ?? "BASIC";
  const categories = content.categories ?? [];
  if (kind === "BASIC" || !content.group) return content;
  if (categories.some((k) => k.key === GROUP_CATEGORY_KEY)) return orderByGroup(content);
  const category: TemplateCategory = {
    key: GROUP_CATEGORY_KEY,
    name: DEFAULT_GROUP_CATEGORY_NAME[kind],
    overwrites: [
      { role: EVERYONE, view_channel: "deny", send_messages: "inherit" },
      { role: GROUP_ROLE, view_channel: "allow", send_messages: "inherit" },
    ],
    channels: [],
    per_group: true,
  };
  // 맨 앞에 넣고 순서를 맞추면 그룹마다 카테고리의 맨 앞이 된다
  return orderByGroup({ ...content, categories: [category, ...categories] });
}

/** [숫자로 채우기] (F143): 시작~끝 번호에 앞뒤 글자를 붙인 목록 */
export function numberedValues(start: number, end: number, before: string, after: string): string[] {
  if (!Number.isInteger(start) || !Number.isInteger(end) || start > end) return [];
  return Array.from({ length: end - start + 1 }, (_, i) => `${before}${start + i}${after}`);
}

/** 그룹 정보 단계 확인 (서버와 같은 규칙): 예시 그룹 1~20개·빈 값·겹침, 앞말, 역할 구분 */
export function groupProblems(content: GuildTemplateContent): string[] {
  const g = content.group;
  if (!g) return [];
  const label = groupVariable(content) ?? "그룹";
  const problems: string[] = [];
  const values = (g.example_values ?? []).map((v) => v.trim());
  if (!values.length) problems.push(`예시 ${label}을 하나 이상 넣으세요.`);
  if (values.length > MAX_GROUPS) problems.push(`예시 ${label}은 ${MAX_GROUPS}개까지예요.`);
  values.forEach((v, i) => {
    if (!v) problems.push(`예시 ${label} ${i + 1}번째 값을 입력하세요.`);
    else if (v.length > VALUE_LIMIT) problems.push(`예시 ${label} ${i + 1}번째 값은 ${VALUE_LIMIT}자까지예요.`);
  });
  const seen = new Set<string>();
  for (const v of values.filter(Boolean)) {
    if (seen.has(v)) problems.push(`예시 ${label} 값 '${v}'이 겹쳐요.`);
    seen.add(v);
  }
  const kinds = (g.role_kinds ?? []).map((k) => k.name.trim());
  if (kinds.length > MAX_ROLE_KINDS) problems.push(`역할 구분은 ${MAX_ROLE_KINDS}개까지예요.`);
  kinds.forEach((k, i) => {
    if (!k) problems.push(`역할 구분 ${i + 1}번째 이름을 입력하세요.`);
    else if (k.length > ROLE_KIND_LIMIT) problems.push(`역할 구분 '${k}'은 ${ROLE_KIND_LIMIT}자까지예요.`);
    if (/[{}]/.test(k)) problems.push(`역할 구분 '${k}'에는 { } 를 쓸 수 없어요.`);
  });
  if (new Set(kinds.filter(Boolean)).size !== kinds.filter(Boolean).length)
    problems.push("같은 이름의 역할 구분이 있어요.");
  return problems.map((p) => `${GROUP_PROBLEM}: ${p}`);
}

/**
 * 저장 전 화면 확인 (F132: 나머지는 서버가 검사하고 그 오류를 그대로 보여 준다).
 * 빈 이름·같은 이름처럼 칸에서 바로 고칠 수 있는 것만 본다.
 */
export function draftProblems(d: GuildTemplateDraft, creating: boolean): string[] {
  const problems: string[] = [];
  if (!d.name.trim()) problems.push("템플릿 이름을 입력하세요.");
  if (creating && d.bootcampId === undefined) problems.push("범위(과정 또는 공통)를 고르세요.");
  problems.push(...groupProblems(d.content));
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
  // 그룹 역할 이름 (G37): 그룹 변수 필수
  for (const g of groupRoleEntries(c))
    for (const p of nameProblems(c, g.name, true))
      problems.push(`그룹 역할(${g.name.trim() || (g.roleKind ? `${g.roleKind} 역할` : "이름 없음")}): ${p}`);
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
          overrides: (n.group.overrides ?? []).map((o) => ({
            ...o,
            value: o.value.trim(),
            role_kinds: (o.role_kinds ?? []).map((k) => ({ ...k, name: k.name.trim() })),
          })),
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

// ------------------------------------------------------------------ 그룹별 역할 설정 (G38·F151)

/** 그 그룹에 따로 둔 역할 설정 (없으면 새 그룹 기본값을 따른다). roleKind가 null이면 그룹 역할 */
export function groupOverrideStyle(
  content: GuildTemplateContent,
  value: string,
  roleKind: string | null,
): TemplateRoleStyle | null {
  const o = (content.group?.overrides ?? []).find((x) => x.value.trim() === value.trim());
  if (!o) return null;
  if (roleKind === null) return o.role ? style(o.role) : null;
  const k = (o.role_kinds ?? []).find((x) => x.name.trim() === roleKind.trim());
  return k ? style(k) : null;
}

/** 그 그룹 역할의 설정을 따로 두거나(style) 기본값으로 되돌린다(null). 빈 설정 묶음은 지운다 */
export function withGroupOverride(
  content: GuildTemplateContent,
  value: string,
  roleKind: string | null,
  next: TemplateRoleStyle | null,
): GuildTemplateContent {
  const g = content.group;
  if (!g) return content;
  const key = value.trim();
  const list = g.overrides ?? [];
  const found = list.find((x) => x.value.trim() === key) ?? { value: key, role: null, role_kinds: [] };
  const kinds = (found.role_kinds ?? []).filter((k) => roleKind === null || k.name.trim() !== roleKind.trim());
  const updated: GroupOverride =
    roleKind === null
      ? { ...found, role: next ? style(next) : null }
      : { ...found, role_kinds: next ? [...kinds, { name: roleKind, ...style(next) }] : kinds };
  const empty = !updated.role && (updated.role_kinds ?? []).length === 0;
  const rest = list.filter((x) => x.value.trim() !== key);
  const overrides = empty
    ? rest
    : list.some((x) => x.value.trim() === key)
      ? list.map((x) => (x.value.trim() === key ? updated : x))
      : [...list, updated];
  return { ...content, group: { ...g, overrides } };
}

/**
 * 목록이 바뀔 때 이름 따라가기: 길이가 같으면(이름 고침) 같은 자리의 새 이름으로,
 * 길이가 다르면(더하기·빼기·통째로 바꾸기) 남아 있는 이름만 그대로. 없어지면 undefined
 */
function followName(name: string, before: readonly string[], after: readonly string[]): string | undefined {
  const key = name.trim();
  if (before.length === after.length) {
    const i = before.findIndex((v) => v.trim() === key);
    return i < 0 ? undefined : after[i]?.trim() || undefined;
  }
  return after.some((v) => v.trim() === key) ? key : undefined;
}

/** 예시 그룹 값이 바뀌면 그 그룹의 따로 둔 설정이 따라가고, 빠진 그룹·빈 값의 설정은 지운다 (G38) */
export function remapOverrideValues(
  overrides: readonly GroupOverride[],
  before: readonly string[],
  after: readonly string[],
): GroupOverride[] {
  return overrides.flatMap((o) => {
    const value = followName(o.value, before, after);
    return value ? [{ ...o, value }] : [];
  });
}

/** 역할 구분 이름이 바뀌면 그 설정이 따라가고, 빠진 역할 구분의 설정은 지운다 (G38) */
export function remapOverrideKinds(
  overrides: readonly GroupOverride[],
  before: readonly string[],
  after: readonly string[],
): GroupOverride[] {
  return overrides
    .map((o) => ({
      ...o,
      role_kinds: (o.role_kinds ?? []).flatMap((k) => {
        const name = followName(k.name, before, after);
        return name ? [{ ...k, name }] : [];
      }),
    }))
    .filter((o) => o.role || o.role_kinds.length);
}

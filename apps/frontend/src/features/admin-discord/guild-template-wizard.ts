import { createContext, useContext } from "react";

import type { StaffAccess } from "@/features/staff/api";

import {
  draftProblems,
  NEW_ROLE_PERMISSIONS,
  newKey,
  RESERVED_NAMES,
  REPEAT_LABEL_LIMIT,
  VARIABLE_NAME_LIMIT,
  MAX_REPEAT,
  VALUE_LIMIT,
  usedVariables,
  type GuildTemplateDraft,
} from "./guild-template-draft";
import {
  EVERYONE,
  ownRoles,
  repeatSetsOf,
  repeatUsage,
  repeatVariable,
  type GuildTemplateContent,
  type ItemRepeats,
  type TemplateCategory,
  type TemplateChannel,
  type TemplateOverwrite,
  type TemplateOwnRole,
  type TemplateRepeatSet,
} from "./guild-templates";

/** 등록·수정 위저드 단계 (F137·F138): 기본 정보 → 역할 → 카테고리·채널 → 미리보기 */
export type TemplateStep = "info" | "roles" | "channels" | "preview";
export const TEMPLATE_STEPS: TemplateStep[] = ["info", "roles", "channels", "preview"];
export const TEMPLATE_STEP_LABELS: Record<TemplateStep, string> = {
  info: "기본 정보",
  roles: "역할",
  channels: "카테고리·채널",
  preview: "미리보기",
};

const isInfo = (p: string) => p.startsWith("템플릿 이름") || p.startsWith("범위");
const isChannel = (p: string) => p.startsWith("카테고리");

/** 단계마다 [다음] 전에 확인하는 문제 (저장 전 확인 `draftProblems`를 단계별로 나눈 것) */
export function stepProblems(step: TemplateStep, draft: GuildTemplateDraft, creating: boolean): string[] {
  const all = draftProblems(draft, creating);
  if (step === "info") return all.filter(isInfo);
  if (step === "roles") return all.filter((p) => !isInfo(p) && !isChannel(p));
  if (step === "channels") return all.filter(isChannel);
  return all;
}

// ------------------------------------------------------------------ 이름·주제 글자 다루기

/** 구성의 모든 이름·주제 글자를 바꾼다 (변수 이름 바꾸기에 쓴다) */
function mapTexts(content: GuildTemplateContent, f: (text: string) => string): GuildTemplateContent {
  const own = <T extends { own_role?: { name: string } | null }>(x: T): T =>
    x.own_role ? { ...x, own_role: { ...x.own_role, name: f(x.own_role.name) } } : x;
  const channel = (ch: TemplateChannel): TemplateChannel =>
    own({ ...ch, name: f(ch.name), topic: ch.topic ? f(ch.topic) : (ch.topic ?? null) });
  return {
    ...content,
    roles: (content.roles ?? []).map((r) => ({ ...r, name: f(r.name) })),
    channels: (content.channels ?? []).map(channel),
    categories: (content.categories ?? []).map((k): TemplateCategory =>
      own({ ...k, name: f(k.name), channels: (k.channels ?? []).map(channel) }),
    ),
  };
}

const replaceVariable = (text: string, from: string, to: string) =>
  text.replace(/\{([^{}]+)\}/g, (whole, name: string) => (name.trim() === from ? `{${to}}` : whole));

/** 구성의 모든 이름·주제 글자 */
function allTexts(content: GuildTemplateContent): string[] {
  const texts: string[] = [];
  mapTexts(content, (t) => {
    texts.push(t);
    return t;
  });
  return texts;
}

/** 사용자 변수 이름 바꾸기: 모든 이름·주제의 `{예전}`도 함께 (F138) */
export function renameVariable(content: GuildTemplateContent, from: string, to: string): GuildTemplateContent {
  const next = from === to ? content : mapTexts(content, (t) => replaceVariable(t, from, to));
  return { ...next, variables: (content.variables ?? []).map((v) => (v.name === from ? { ...v, name: to } : v)) };
}

/** 여러 개 만들기 고치기: 이름이 바뀌면 모든 이름·주제의 반복 값도 함께 (G31) */
export function updateRepeatSet(content: GuildTemplateContent, next: TemplateRepeatSet): GuildTemplateContent {
  const before = (content.repeat_sets ?? []).find((s) => s.key === next.key);
  const from = before ? repeatVariable(before) : null;
  const to = repeatVariable(next);
  const renamed = from && from !== to ? mapTexts(content, (t) => replaceVariable(t, from, to)) : content;
  return {
    ...renamed,
    repeat_sets: before
      ? (content.repeat_sets ?? []).map((s) => (s.key === next.key ? next : s))
      : [...(content.repeat_sets ?? []), next],
  };
}

/** 아무 데서도 쓰지 않는 사용자 변수·여러 개 만들기를 뺀다 ([생성]·[저장] 때, F138) */
export function pruneUnused(content: GuildTemplateContent): GuildTemplateContent {
  const used = new Set(allTexts(content).flatMap(usedVariables));
  return {
    ...content,
    variables: (content.variables ?? []).filter((v) => used.has(v.name.trim())),
    repeat_sets: (content.repeat_sets ?? []).filter((s) => repeatUsage(content, s.key) > 0),
  };
}

const tidy = (text: string) => text.replace(/\s{2,}/g, " ").trim();

/**
 * 항목에 여러 개 만들기를 걸거나 푼다 (F138). 걸면 이름에 반복 값이 없을 때만 끝에 넣고,
 * 풀거나 바꾸면 예전 반복 값을 이름에서 뺀다.
 */
export function setItemRepeat<T extends ItemRepeats & { name: string }>(
  content: GuildTemplateContent,
  item: T,
  kind: "RANGE" | "LIST",
  key: string | null,
): T {
  const field = kind === "RANGE" ? "range_repeat" : "list_repeat";
  const sets = content.repeat_sets ?? [];
  const before = sets.find((s) => s.key === item[field]);
  const after = sets.find((s) => s.key === key);
  let name = item.name;
  if (before && before.key !== after?.key) name = tidy(name.split(`{${repeatVariable(before)}}`).join(""));
  if (after && !usedVariables(name).includes(repeatVariable(after)))
    name = name.trim() ? `${name.trim()} {${repeatVariable(after)}}` : `{${repeatVariable(after)}}`;
  return { ...item, [field]: key, name };
}

// ------------------------------------------------------------------ 전용 역할 (F139)

/** 전용 역할을 둘 수 있는 항목: 카테고리 · 채널 (카테고리면 안쪽 채널 권한도 함께 다룬다) */
type OwnItem = ItemRepeats & {
  name: string;
  overwrites?: TemplateOverwrite[];
  own_role?: TemplateOwnRole | null;
  sync_permissions?: boolean;
  channels?: TemplateChannel[];
};

const withoutRole = (rows: TemplateOverwrite[] | undefined, role: string) =>
  (rows ?? []).filter((o) => o.role !== role);

/**
 * '항목마다 전용 역할도 만들기' 켜기·끄기 (F139). 켜면 이름을 항목 이름으로 미리 채우고
 * 항목 권한에 @everyone 보기 거부 + 전용 역할 보기·보내기 허용을 넣는다(카테고리를 따르던 채널은 따르기를 끈다).
 * 끄면 전용 역할과 그 권한 줄(카테고리면 안쪽 채널 것까지)을 뺀다.
 */
export function setOwnRole<T extends OwnItem>(content: GuildTemplateContent, item: T, on: boolean): T {
  if (!on) {
    const key = item.own_role?.key;
    if (!key) return item;
    const next: T = { ...item, own_role: null, overwrites: withoutRole(item.overwrites, key) };
    if (item.channels)
      next.channels = item.channels.map((ch) => ({ ...ch, overwrites: withoutRole(ch.overwrites, key) }));
    return next;
  }
  if (item.own_role) return item;
  const key = newKey("own", [...(content.roles ?? []).map((r) => r.key), ...ownRoles(content).map((r) => r.key)]);
  const name =
    item.name.trim() ||
    repeatSetsOf(content, item)
      .map((s) => `{${repeatVariable(s)}}`)
      .join(" ");
  const rows = item.sync_permissions ? [] : (item.overwrites ?? []);
  const everyone = rows.find((o) => o.role === EVERYONE);
  return {
    ...item,
    ...(item.sync_permissions ? { sync_permissions: false } : {}),
    own_role: { key, name, color: null, hoist: false, mentionable: false, permissions: [...NEW_ROLE_PERMISSIONS] },
    overwrites: [
      { role: EVERYONE, view_channel: "deny", send_messages: everyone?.send_messages ?? "inherit" },
      ...rows.filter((o) => o.role !== EVERYONE),
      { role: key, view_channel: "allow", send_messages: "allow" },
    ],
  };
}

/**
 * 항목의 여러 개 만들기가 바뀌면 전용 역할 이름의 반복 값도 같이 넣고 뺀다 (F139).
 * 여러 개 만들기가 모두 풀리면 전용 역할을 뺀다(확인은 화면에서).
 */
export function followRepeats<T extends OwnItem>(content: GuildTemplateContent, before: T, after: T): T {
  if (!after.own_role) return after;
  if (!after.range_repeat && !after.list_repeat) return setOwnRole(content, after, false);
  let role = { name: after.own_role.name, range_repeat: before.range_repeat, list_repeat: before.list_repeat };
  if ((before.range_repeat ?? null) !== (after.range_repeat ?? null))
    role = setItemRepeat(content, role, "RANGE", after.range_repeat ?? null);
  if ((before.list_repeat ?? null) !== (after.list_repeat ?? null))
    role = setItemRepeat(content, role, "LIST", after.list_repeat ?? null);
  return { ...after, own_role: { ...after.own_role, name: role.name } };
}

// ------------------------------------------------------------------ 사용자 변수·여러 개 만들기 확인

/** 이름·반복 값으로 이미 쓰는 이름들 (그 자신은 뺀다) */
function takenNames(content: GuildTemplateContent, except: { variable?: string; set?: string }): Set<string> {
  return new Set([
    ...RESERVED_NAMES,
    ...(content.variables ?? []).map((v) => v.name.trim()).filter((n) => n !== except.variable),
    ...(content.repeat_sets ?? []).filter((s) => s.key !== except.set).map(repeatVariable),
  ]);
}

/** 사용자 변수 이름 확인 (새로 만들기·고치기) */
export function variableNameProblem(content: GuildTemplateContent, name: string, except?: string): string | null {
  const n = name.trim();
  if (!n) return "이름을 입력하세요.";
  if (n.length > VARIABLE_NAME_LIMIT) return `이름은 ${VARIABLE_NAME_LIMIT}자까지예요.`;
  if (/[{}]/.test(n)) return "이름에 { } 는 쓸 수 없어요.";
  if (RESERVED_NAMES.includes(n)) return "과정 코드·과정명·기수는 기수 정보 값이라 쓸 수 없어요.";
  if (takenNames(content, { ...(except ? { variable: except } : {}) }).has(n)) return "이미 있는 이름이에요.";
  return null;
}

/** 여러 개 만들기 확인 (새로 만들기·고치기) */
export function repeatSetProblems(content: GuildTemplateContent, set: TemplateRepeatSet): string[] {
  const problems: string[] = [];
  const label = set.label.trim();
  if (!label) problems.push("이름을 입력하세요.");
  else if (label.length > REPEAT_LABEL_LIMIT) problems.push(`이름은 ${REPEAT_LABEL_LIMIT}자까지예요.`);
  else if (/[{}]/.test(label)) problems.push("이름에 { } 는 쓸 수 없어요.");
  else if (takenNames(content, { set: set.key }).has(repeatVariable({ ...set, label })))
    problems.push(`{${repeatVariable({ ...set, label })}}은(는) 이미 있는 이름이에요.`);
  if (set.kind === "RANGE") {
    const { default_start: start, default_end: end } = set;
    if (![start, end].every(Number.isInteger) || start < 1 || end > 999 || start > end)
      problems.push("번호는 1~999 안에서 시작 ≤ 끝이에요.");
    else if (end - start + 1 > MAX_REPEAT) problems.push(`한 번에 ${MAX_REPEAT}개까지예요.`);
  } else {
    const values = (set.default_values ?? []).map((v) => v.trim());
    if (values.length === 0) problems.push("값을 하나 이상 넣으세요.");
    if (values.length > MAX_REPEAT) problems.push(`값은 ${MAX_REPEAT}개까지예요.`);
    if (values.some((v) => !v)) problems.push("빈 값이 있어요.");
    if (values.some((v) => v.length > VALUE_LIMIT)) problems.push(`값은 ${VALUE_LIMIT}자까지예요.`);
    if (new Set(values.filter(Boolean)).size !== values.filter(Boolean).length) problems.push("겹치는 값이 있어요.");
  }
  return problems;
}

// ------------------------------------------------------------------ 예시 결과

/** 예시 값 (F138): 고른 과정의 최근 기수 과정명·기수, 과정 코드는 고정 예시 */
export interface ExampleSystem {
  "과정 코드": string;
  과정명: string;
  기수: string;
}

export const FALLBACK_EXAMPLE: ExampleSystem = { "과정 코드": "OZ", 과정명: "오즈 과정", 기수: "1기" };

export function exampleSystem(
  access: Pick<StaffAccess, "cohorts"> | undefined,
  bootcampId: string | null | undefined,
): ExampleSystem {
  if (!access || !bootcampId) return FALLBACK_EXAMPLE;
  const cohorts = access.cohorts.filter((c) => c.bootcamp_id === bootcampId);
  const latest = cohorts.reduce<(typeof cohorts)[number] | undefined>(
    (best, c) => (!best || c.cohort_number > best.cohort_number ? c : best),
    undefined,
  );
  return latest
    ? { "과정 코드": FALLBACK_EXAMPLE["과정 코드"], 과정명: latest.bootcamp_name, 기수: `${latest.cohort_number}기` }
    : FALLBACK_EXAMPLE;
}

const EXAMPLE_SHOWN = 3;

function repeatValues(set: TemplateRepeatSet): string[] {
  if (set.kind === "LIST") return (set.default_values ?? []).map((v) => v.trim()).filter(Boolean);
  const out: string[] = [];
  for (let n = set.default_start; n <= set.default_end && out.length < 999; n++) out.push(String(n));
  return out;
}

/**
 * 이름 칸 아래 예시 결과 (F138): 시스템 변수는 예시 기수, 사용자 변수는 기본값(없으면 이름),
 * 여러 개 만들기는 기본 범위·목록 조합 앞 3개. 쓸 수 없는 변수는 `{이름}` 그대로.
 */
export function exampleNames(
  text: string,
  content: GuildTemplateContent,
  repeats: ItemRepeats | null | undefined,
  system: ExampleSystem,
): { names: string[]; total: number } {
  const base: Record<string, string> = { ...system };
  for (const v of content.variables ?? []) base[v.name.trim()] = v.default?.trim() || v.name.trim();
  const sets = repeatSetsOf(content, repeats);
  // 값 목록이 바깥 (펼치는 순서와 같다)
  let combos: Record<string, string>[] = [{}];
  for (const s of sets) {
    const values = repeatValues(s);
    combos = combos.flatMap((c) => values.map((v) => ({ ...c, [repeatVariable(s)]: v })));
  }
  const render = (values: Record<string, string>) =>
    text.replace(/\{([^{}]+)\}/g, (whole, name: string) => values[name.trim()] ?? base[name.trim()] ?? whole);
  return { names: combos.slice(0, EXAMPLE_SHOWN).map(render), total: combos.length };
}

/** 여러 개 만들기 한 줄 설명: '숫자 범위 1 ~ 5' · '값 목록 웹, AI' */
export function repeatSummary(s: TemplateRepeatSet): string {
  return s.kind === "RANGE"
    ? `숫자 범위 ${s.default_start} ~ ${s.default_end}`
    : `값 목록 ${(s.default_values ?? []).join(", ") || "없음"}`;
}

// ------------------------------------------------------------------ 편집 컨텍스트

/** 위저드가 단계 편집기에 내려 주는 구성·예시 값 (F138) */
export interface TemplateEditing {
  content: GuildTemplateContent;
  /** 값 또는 지금 구성을 받아 고치는 함수 (같은 이벤트에서 여러 번 고칠 때) */
  setContent: (next: GuildTemplateContent | ((current: GuildTemplateContent) => GuildTemplateContent)) => void;
  /** 예시 결과에 쓰는 기수 값 */
  system: ExampleSystem;
}

export const TemplateEditingContext = createContext<TemplateEditing | null>(null);

export function useTemplateEditing(): TemplateEditing {
  const value = useContext(TemplateEditingContext);
  if (!value) throw new Error("TemplateEditingContext 안에서만 쓸 수 있어요");
  return value;
}

import { createContext, useContext } from "react";

import type { StaffAccess } from "@/features/staff/api";

import {
  draftProblems,
  GROUP_PROBLEM,
  RESERVED_NAMES,
  VARIABLE_NAME_LIMIT,
  usedVariables,
  type GuildTemplateDraft,
} from "./guild-template-draft";
import {
  groupVariable,
  type GuildTemplateContent,
  type TemplateCategory,
  type TemplateChannel,
} from "./guild-templates";

/**
 * 등록·수정 위저드 단계 (F137·F143·F144): 기본은 기본 정보 → 역할 → 카테고리·채널 → 미리보기,
 * 그룹형은 기본 정보 다음에 그룹 정보.
 */
export type TemplateStep = "info" | "group" | "roles" | "channels" | "preview";
export const TEMPLATE_STEPS: TemplateStep[] = ["info", "group", "roles", "channels", "preview"];
export const TEMPLATE_STEP_LABELS: Record<TemplateStep, string> = {
  info: "기본 정보",
  group: "그룹 정보",
  roles: "역할",
  channels: "카테고리·채널",
  preview: "미리보기",
};

/** 이 구성의 단계: 기본 템플릿은 그룹 정보 없이 */
export const stepsFor = (content: GuildTemplateContent): TemplateStep[] =>
  content.group ? TEMPLATE_STEPS : TEMPLATE_STEPS.filter((s) => s !== "group");

const isInfo = (p: string) => p.startsWith("템플릿 이름") || p.startsWith("범위");
const isGroup = (p: string) => p.startsWith(GROUP_PROBLEM);
const isChannel = (p: string) => p.startsWith("카테고리");

/** 단계마다 [다음] 전에 확인하는 문제 (저장 전 확인 `draftProblems`를 단계별로 나눈 것) */
export function stepProblems(step: TemplateStep, draft: GuildTemplateDraft, creating: boolean): string[] {
  const all = draftProblems(draft, creating);
  if (step === "info") return all.filter(isInfo);
  if (step === "group") return all.filter(isGroup);
  if (step === "roles") return all.filter((p) => !isInfo(p) && !isGroup(p) && !isChannel(p));
  if (step === "channels") return all.filter(isChannel);
  return all;
}

// ------------------------------------------------------------------ 이름·주제 글자 다루기

/** 구성의 모든 이름·주제 글자를 바꾼다 (변수 이름 바꾸기에 쓴다) */
function mapTexts(content: GuildTemplateContent, f: (text: string) => string): GuildTemplateContent {
  const channel = (ch: TemplateChannel): TemplateChannel => ({
    ...ch,
    name: f(ch.name),
    topic: ch.topic ? f(ch.topic) : (ch.topic ?? null),
  });
  return {
    ...content,
    roles: (content.roles ?? []).map((r) => ({ ...r, name: f(r.name) })),
    group: content.group
      ? {
          ...content.group,
          role_name: f(content.group.role_name),
          role_kinds: (content.group.role_kinds ?? []).map((k) => ({ ...k, role_name: f(k.role_name) })),
        }
      : (content.group ?? null),
    channels: (content.channels ?? []).map(channel),
    categories: (content.categories ?? []).map((k): TemplateCategory => ({
      ...k,
      name: f(k.name),
      channels: (k.channels ?? []).map(channel),
    })),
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

/** 아무 데서도 쓰지 않는 사용자 변수를 뺀다 ([생성]·[저장] 때, F138) */
export function pruneUnused(content: GuildTemplateContent): GuildTemplateContent {
  const used = new Set(allTexts(content).flatMap(usedVariables));
  return { ...content, variables: (content.variables ?? []).filter((v) => used.has(v.name.trim())) };
}

/** 이름으로 이미 쓰는 이름들 (그 자신은 뺀다) */
function takenNames(content: GuildTemplateContent, except?: string): Set<string> {
  const variable = groupVariable(content);
  return new Set([
    ...RESERVED_NAMES,
    ...(variable ? [variable, "역할"] : []),
    ...(content.variables ?? []).map((v) => v.name.trim()).filter((n) => n !== except),
  ]);
}

/** 사용자 변수 이름 확인 (새로 만들기·고치기) */
export function variableNameProblem(content: GuildTemplateContent, name: string, except?: string): string | null {
  const n = name.trim();
  if (!n) return "이름을 입력하세요.";
  if (n.length > VARIABLE_NAME_LIMIT) return `이름은 ${VARIABLE_NAME_LIMIT}자까지예요.`;
  if (/[{}]/.test(n)) return "이름에 { } 는 쓸 수 없어요.";
  if (RESERVED_NAMES.includes(n)) return "과정 코드·과정명·기수는 기수 정보 값이라 쓸 수 없어요.";
  if (takenNames(content, except).has(n)) return "이미 있는 이름이에요.";
  return null;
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

/**
 * 이름 칸 아래 예시 결과 (F138): 시스템 변수는 예시 기수, 사용자 변수는 기본값(없으면 이름),
 * 그룹마다 만드는 항목은 예시 그룹 앞 3개. 쓸 수 없는 변수는 `{이름}` 그대로.
 */
export function exampleNames(
  text: string,
  content: GuildTemplateContent,
  perGroup: boolean,
  system: ExampleSystem,
): { names: string[]; total: number } {
  const base: Record<string, string> = { ...system };
  for (const v of content.variables ?? []) base[v.name.trim()] = v.default?.trim() || v.name.trim();
  const variable = groupVariable(content);
  const groups = (content.group?.example_values ?? []).map((v) => v.trim()).filter(Boolean);
  const combos: Record<string, string>[] = perGroup && variable ? groups.map((g) => ({ [variable]: g })) : [{}];
  const render = (values: Record<string, string>) =>
    text.replace(/\{([^{}]+)\}/g, (whole, name: string) => values[name.trim()] ?? base[name.trim()] ?? whole);
  return { names: combos.slice(0, EXAMPLE_SHOWN).map(render), total: combos.length };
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

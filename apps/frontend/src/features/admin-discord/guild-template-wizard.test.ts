import type { StaffAccess } from "@/features/staff/api";

import {
  draftProblems,
  groupInsertIndex,
  groupOverrideStyle,
  normalizeContent,
  numberedValues,
  orderByGroup,
  remapOverrideKinds,
  remapOverrideValues,
  withGroupCategory,
  withGroupOverride,
  withKind,
} from "./guild-template-draft";
import {
  exampleNames,
  exampleSystem,
  FALLBACK_EXAMPLE,
  pruneUnused,
  renameVariable,
  stepProblems,
  stepsFor,
  variableNameProblem,
} from "./guild-template-wizard";
import { defaultGroupRoleName, fillGroupValue, type GuildTemplateContent } from "./guild-templates";

const CONTENT: GuildTemplateContent = normalizeContent({
  kind: "BASIC",
  variables: [
    { name: "프로젝트", default: "헬스 앱" },
    { name: "안 씀", default: null },
  ],
  roles: [{ key: "r", name: "{기수} {프로젝트} 운영진", hoist: false, mentionable: false }],
  categories: [
    {
      key: "c",
      name: "{프로젝트}",
      per_group: false,
      channels: [
        { type: "TEXT", name: "회의", topic: "{프로젝트} · {기수}", sync_permissions: true, per_group: false },
      ],
    },
  ],
});

const PROJECT: GuildTemplateContent = normalizeContent({
  ...CONTENT,
  kind: "PROJECT",
  group: { role_name: "프로젝트_{팀명}", example_values: ["1팀", "2팀", "3팀", "4팀"], role_kinds: [] },
});

describe("서버 템플릿 위저드 도우미 (F138·G36)", () => {
  it("사용자 변수 이름을 바꾸면 이름·주제의 값도 바뀐다", () => {
    const next = renameVariable(CONTENT, "프로젝트", "주제");
    expect(next.variables?.map((v) => v.name)).toEqual(["주제", "안 씀"]);
    expect(next.roles?.[0]?.name).toBe("{기수} {주제} 운영진");
    const category = next.categories?.[0];
    expect(category?.name).toBe("{주제}");
    expect(category?.channels?.[0]?.topic).toBe("{주제} · {기수}");
  });

  it("아무 데서도 쓰지 않는 사용자 변수는 저장 때 뺀다", () => {
    expect(pruneUnused(CONTENT).variables?.map((v) => v.name)).toEqual(["프로젝트"]);
  });

  it("예시 결과: 그룹마다 만드는 항목은 예시 그룹 앞 3개와 전체 개수, 기본값 없는 사용자 변수는 이름", () => {
    const content = normalizeContent({ ...PROJECT, variables: [{ name: "트랙명", default: null }] });
    expect(exampleNames("{기수} {트랙명} {팀명}", content, true, FALLBACK_EXAMPLE)).toEqual({
      names: ["1기 트랙명 1팀", "1기 트랙명 2팀", "1기 트랙명 3팀"],
      total: 4,
    });
    // 그룹마다 만들지 않으면 그룹 변수는 그대로
    expect(exampleNames("{팀명} {과정 코드}", content, false, FALLBACK_EXAMPLE)).toEqual({
      names: ["{팀명} OZ"],
      total: 1,
    });
  });

  it("예시 기수는 고른 과정의 가장 최근 기수, 없으면 고정 예시", () => {
    const cohort = (n: number) => ({
      id: `c${n}`,
      bootcamp_id: "b",
      bootcamp_name: "백엔드",
      cohort_number: n,
      start_date: "2026-01-01",
      end_date: "2026-06-30",
      status: "ONGOING" as const,
    });
    const access: Pick<StaffAccess, "cohorts"> = { cohorts: [cohort(11), cohort(12)] };
    expect(exampleSystem(access, "b")).toEqual({ "과정 코드": "OZ", 과정명: "백엔드", 기수: "12기" });
    expect(exampleSystem(access, "other")).toEqual(FALLBACK_EXAMPLE);
    expect(exampleSystem(access, null)).toEqual(FALLBACK_EXAMPLE);
  });

  it("사용자 변수 이름 확인: 기수 정보·이미 있는 이름·그룹 변수·역할·괄호", () => {
    expect(variableNameProblem(CONTENT, "기수")).toBe("과정 코드·과정명·기수는 기수 정보 값이라 쓸 수 없어요.");
    expect(variableNameProblem(CONTENT, "프로젝트")).toBe("이미 있는 이름이에요.");
    expect(variableNameProblem(CONTENT, "프로젝트", "프로젝트")).toBeNull();
    expect(variableNameProblem(CONTENT, "{a}")).toBe("이름에 { } 는 쓸 수 없어요.");
    expect(variableNameProblem(CONTENT, "팀명")).toBeNull();
    expect(variableNameProblem(PROJECT, "팀명")).toBe("이미 있는 이름이에요.");
    expect(variableNameProblem(PROJECT, "역할")).toBe("이미 있는 이름이에요.");
  });

  it("유형 바꾸기: 그룹형이면 기본 역할 이름·빈 예시 하나, 그룹형끼리는 기본 이름만 따라가고, 기본이면 그룹을 뺀다 (F144)", () => {
    const project = withKind(CONTENT, "PROJECT");
    expect(project.group).toEqual({
      role_name: "프로젝트_{팀명}",
      example_values: [""],
      role: { color: null, hoist: false, mentionable: false, permissions: [] },
      role_kinds: [],
    });
    expect(stepsFor(project)).toEqual(["info", "group", "roles", "channels", "preview"]);
    // 그룹형은 공통 역할·@everyone 권한을 두지 않는다 — 그 역할을 쓰던 권한 줄도 함께 빠진다 (G39)
    const withStaff = normalizeContent({
      ...CONTENT,
      everyone_permissions: ["VIEW_CHANNEL"],
      categories: [
        {
          key: "c",
          name: "공지",
          overwrites: [{ role: "r", view_channel: "allow", send_messages: "inherit" }],
          channels: [],
          per_group: false,
        },
      ],
    });
    const stripped = withKind(withStaff, "LEVEL");
    expect(stripped.roles).toEqual([]);
    expect(stripped.everyone_permissions).toBeNull();
    expect(stripped.categories?.find((k) => k.key === "c")?.overwrites).toEqual([]);
    const leader = {
      ...project,
      group: {
        ...project.group!,
        role_kinds: [
          { name: "리더", role_name: "프로젝트_{팀명}_리더", color: null, hoist: false, mentionable: false },
        ],
      },
    };
    expect(withKind(leader, "STUDY").group).toMatchObject({
      role_name: "스터디_{팀명}",
      role_kinds: [{ name: "리더", role_name: "스터디_{팀명}_리더" }],
    });
    const custom = { ...project, group: { ...project.group!, role_name: "P-{팀명}", example_values: ["A"] } };
    expect(withKind(custom, "LEVEL").group).toMatchObject({ role_name: "P-{팀명}", example_values: ["A"] });
    const grouped = normalizeContent({
      ...project,
      categories: [
        {
          key: "t",
          name: "{팀명}",
          per_group: true,
          overwrites: [
            { role: "@group", view_channel: "allow", send_messages: "allow" },
            { role: "r", view_channel: "allow", send_messages: "inherit" },
          ],
          channels: [],
        },
      ],
    });
    const basic = withKind(grouped, "BASIC");
    expect(basic.group).toBeNull();
    expect(basic.categories?.[0]).toMatchObject({
      per_group: false,
      overwrites: [{ role: "r", view_channel: "allow", send_messages: "inherit" }],
    });
    expect(stepsFor(basic)).toEqual(["info", "roles", "channels", "preview"]);
  });

  it("기본 그룹 카테고리: 그룹형이면 그룹마다 카테고리 맨 앞에 유형별 이름으로, 유형을 바꾸면 기본 이름만 따라가고, 기본이면 뺀다 (F146·F149)", () => {
    const names = (c: GuildTemplateContent) => (c.categories ?? []).map((k) => [k.key, k.name, k.per_group]);
    const groupCat = (c: GuildTemplateContent) => names(c).find(([key]) => key === "group");
    const project = withKind(CONTENT, "PROJECT");
    // 공통 카테고리 다음, 그룹마다 카테고리 맨 앞
    expect(names(project).at(-1)).toEqual(["group", "프로젝트-{팀명}", true]);
    expect(names(project).slice(0, -1)).toEqual(names(CONTENT));
    expect(project.categories?.at(-1)?.overwrites).toEqual([
      { role: "@everyone", view_channel: "deny", send_messages: "inherit" },
      { role: "@group", view_channel: "allow", send_messages: "inherit" },
    ]);
    expect(groupCat(withKind(project, "LEVEL"))).toEqual(["group", "{반 이름}", true]);
    expect(groupCat(withKind(project, "STUDY"))).toEqual(["group", "스터디-{팀명}", true]);
    const renamed = {
      ...project,
      categories: (project.categories ?? []).map((k) => (k.key === "group" ? { ...k, name: "{팀명} 방" } : k)),
    };
    expect(groupCat(withKind(renamed, "GROUP"))).toEqual(["group", "{팀명} 방", true]);
    expect(names(withKind(project, "BASIC"))).toEqual(names(CONTENT));
    // 이미 있으면 그대로, 기본 템플릿에는 넣지 않는다
    expect(withGroupCategory(project)).toEqual(project);
    expect(withGroupCategory(CONTENT)).toBe(CONTENT);
  });

  it("그룹형 순서 (F149): 공통 다음에 그룹마다, 묶음 안 순서는 그대로, 넣을 자리", () => {
    const ch = (name: string, per_group = false) => ({
      type: "TEXT" as const,
      name,
      topic: null,
      sync_permissions: false,
      overwrites: [],
      per_group,
    });
    const cat = (key: string, per_group: boolean, channels = [] as ReturnType<typeof ch>[]) => ({
      key,
      name: key,
      overwrites: [],
      channels,
      per_group,
    });
    const project = withKind(CONTENT, "PROJECT");
    const mixed: GuildTemplateContent = {
      ...project,
      channels: [ch("g1", true), ch("c1"), ch("c2")],
      categories: [cat("ga", true), cat("ca", false, [ch("x", true), ch("y")]), cat("gb", true), cat("cb", false)],
    };
    const ordered = orderByGroup(mixed);
    expect(ordered.channels?.map((c) => c.name)).toEqual(["c1", "c2", "g1"]);
    expect(ordered.categories?.map((k) => k.key)).toEqual(["ca", "cb", "ga", "gb"]);
    expect(ordered.categories?.[0]?.channels?.map((c) => c.name)).toEqual(["y", "x"]);
    expect(orderByGroup(CONTENT)).toBe(CONTENT);
    expect(groupInsertIndex(ordered.channels ?? [], false)).toBe(2);
    expect(groupInsertIndex(ordered.channels ?? [], true)).toBe(3);
    expect(groupInsertIndex([], false)).toBe(0);
  });

  it("그룹 역할 기본 이름 (G37): 유형별 앞말 + 그룹 변수 + _역할 구분, 그룹 값 채우기", () => {
    expect(defaultGroupRoleName("PROJECT")).toBe("프로젝트_{팀명}");
    expect(defaultGroupRoleName("LEVEL", "강사")).toBe("{반 이름}_강사");
    expect(fillGroupValue("{기수} {팀명}_리더", "팀명", "1팀")).toBe("{기수} 1팀_리더");
  });

  it("숫자로 채우기: 시작 ~ 끝에 앞뒤 글자, 시작이 끝보다 크면 빈 목록", () => {
    expect(numberedValues(1, 3, "", "팀")).toEqual(["1팀", "2팀", "3팀"]);
    expect(numberedValues(9, 10, "A-", "")).toEqual(["A-9", "A-10"]);
    expect(numberedValues(3, 1, "", "")).toEqual([]);
  });

  it("그룹 정보 단계 확인: 빈 값·겹침·20개·역할 구분", () => {
    const draft = (group: Partial<NonNullable<GuildTemplateContent["group"]>>) => ({
      name: "t",
      description: "",
      bootcampId: null,
      content: { ...PROJECT, group: { ...PROJECT.group!, ...group } },
    });
    expect(stepProblems("group", draft({}), true)).toEqual([]);
    expect(stepProblems("group", draft({ example_values: ["", "A", "A"] }), true)).toEqual([
      "그룹 정보: 예시 팀명 1번째 값을 입력하세요.",
      "그룹 정보: 예시 팀명 값 'A'이 겹쳐요.",
    ]);
    expect(stepProblems("group", draft({ example_values: [] }), true)).toEqual([
      "그룹 정보: 예시 팀명을 하나 이상 넣으세요.",
    ]);
    expect(stepProblems("group", draft({ example_values: numberedValues(1, 21, "", "팀") }), true)).toEqual([
      "그룹 정보: 예시 팀명은 20개까지예요.",
    ]);
    const kind = (name: string) => ({
      name,
      role_name: `{팀명}_${name}`,
      color: null,
      hoist: false,
      mentionable: false,
      permissions: [],
    });
    expect(stepProblems("group", draft({ role_kinds: [kind(""), kind("리더"), kind("리더")] }), true)).toEqual([
      "그룹 정보: 역할 구분 1번째 이름을 입력하세요.",
      "그룹 정보: 같은 이름의 역할 구분이 있어요.",
    ]);
    // 그룹 정보 문제는 다른 단계에 나오지 않는다
    expect(stepProblems("roles", draft({ example_values: [] }), true)).toEqual([]);
    expect(draftProblems(draft({ example_values: [] }), true)).toContain("그룹 정보: 예시 팀명을 하나 이상 넣으세요.");
  });

  it("그룹별 역할 설정 (G38): 따로 두기·되돌리기, 값·역할 구분 이름이 바뀌면 따라가고 빠지면 지운다", () => {
    const red = { color: "#ff0000", hoist: false, mentionable: false, permissions: [] };
    const project = withKind(CONTENT, "PROJECT");
    const group = { ...project.group!, example_values: ["1팀", "2팀"], role_kinds: [] };
    const base = { ...project, group };
    const one = withGroupOverride(base, "1팀", null, red);
    const both = withGroupOverride(one, "1팀", "리더", red);
    expect(groupOverrideStyle(both, "1팀", null)).toEqual(red);
    expect(groupOverrideStyle(both, "1팀", "리더")).toEqual(red);
    expect(groupOverrideStyle(both, "2팀", null)).toBeNull();
    // 모두 되돌리면 그 그룹 묶음이 빠진다
    const back = withGroupOverride(withGroupOverride(both, "1팀", null, null), "1팀", "리더", null);
    expect(back.group?.overrides).toEqual([]);

    const overrides = both.group?.overrides ?? [];
    // 이름 고침(길이 같음)은 같은 자리로, 빼면 남은 이름만
    expect(remapOverrideValues(overrides, ["1팀", "2팀"], ["A팀", "2팀"]).map((o) => o.value)).toEqual(["A팀"]);
    expect(remapOverrideValues(overrides, ["1팀", "2팀"], ["2팀"])).toEqual([]);
    expect(remapOverrideValues(overrides, ["1팀", "2팀"], ["0팀", "1팀", "2팀"]).map((o) => o.value)).toEqual(["1팀"]);
    expect(remapOverrideKinds(overrides, ["리더"], ["팀장"])[0]?.role_kinds?.map((k) => k.name)).toEqual(["팀장"]);
    expect(remapOverrideKinds(overrides, ["리더"], [])[0]?.role_kinds).toEqual([]);
  });
});

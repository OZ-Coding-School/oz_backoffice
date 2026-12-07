import type { StaffAccess } from "@/features/staff/api";

import { normalizeContent } from "./guild-template-draft";
import {
  exampleNames,
  exampleSystem,
  FALLBACK_EXAMPLE,
  followRepeats,
  pruneUnused,
  renameVariable,
  repeatSetProblems,
  setItemRepeat,
  setOwnRole,
  updateRepeatSet,
  variableNameProblem,
} from "./guild-template-wizard";
import {
  ownRoles,
  type GuildTemplateContent,
  type TemplateCategory,
  type TemplateChannel,
  type TemplateRepeatSet,
} from "./guild-templates";

const TEAM: TemplateRepeatSet = { key: "team", label: "팀", kind: "RANGE", default_start: 1, default_end: 5 };
const TRACK: TemplateRepeatSet = {
  key: "track",
  label: "트랙",
  kind: "LIST",
  default_start: 1,
  default_end: 1,
  default_values: ["웹", "AI"],
};

const CONTENT: GuildTemplateContent = normalizeContent({
  variables: [
    { name: "프로젝트", default: "헬스 앱" },
    { name: "안 씀", default: null },
  ],
  repeat_sets: [TEAM, TRACK, { ...TEAM, key: "unused", label: "반" }],
  roles: [
    {
      key: "r",
      name: "{기수} {트랙} {팀 번호}팀",
      hoist: false,
      mentionable: false,
      range_repeat: "team",
      list_repeat: "track",
    },
  ],
  categories: [
    {
      key: "c",
      name: "{프로젝트}",
      own_role: { key: "own", name: "{프로젝트} 담당", hoist: false, mentionable: false },
      channels: [{ type: "TEXT", name: "회의", topic: "{프로젝트} · {기수}", sync_permissions: true }],
    },
  ],
});

describe("서버 템플릿 위저드 도우미 (F138)", () => {
  it("물어볼 값 이름을 바꾸면 이름·주제·전용 역할 이름의 값도 바뀐다", () => {
    const next = renameVariable(CONTENT, "프로젝트", "주제");
    expect(next.variables?.map((v) => v.name)).toEqual(["주제", "안 씀"]);
    const category = next.categories?.[0];
    expect(category?.name).toBe("{주제}");
    expect(category?.own_role?.name).toBe("{주제} 담당");
    expect(category?.channels?.[0]?.topic).toBe("{주제} · {기수}");
  });

  it("여러 개 만들기 이름을 바꾸면 반복 값도 바뀐다 (숫자 범위는 '이름 번호')", () => {
    const next = updateRepeatSet(CONTENT, { ...TEAM, label: "조" });
    expect(next.roles?.[0]?.name).toBe("{기수} {트랙} {조 번호}팀");
    expect(next.repeat_sets?.find((s) => s.key === "team")?.label).toBe("조");
  });

  it("아무 데서도 쓰지 않는 물어볼 값·여러 개 만들기는 저장 때 뺀다", () => {
    const pruned = pruneUnused(CONTENT);
    expect(pruned.variables?.map((v) => v.name)).toEqual(["프로젝트"]);
    expect(pruned.repeat_sets?.map((s) => s.key)).toEqual(["team", "track"]);
  });

  it("여러 개 만들기를 걸면 이름 끝에 반복 값을 넣고(이미 있으면 그대로), 풀면 뺀다", () => {
    const content = normalizeContent({ repeat_sets: [TEAM, TRACK] });
    const role = { name: "멘토", range_repeat: null, list_repeat: null };
    const ranged = setItemRepeat(content, role, "RANGE", "team");
    expect(ranged).toEqual({ name: "멘토 {팀 번호}", range_repeat: "team", list_repeat: null });
    expect(setItemRepeat(content, { ...role, name: "{팀 번호}팀" }, "RANGE", "team").name).toBe("{팀 번호}팀");
    expect(setItemRepeat(content, { ...role, name: "" }, "LIST", "track").name).toBe("{트랙}");
    expect(setItemRepeat(content, ranged, "RANGE", null)).toEqual(role);
  });

  it("예시 결과: 값 목록 × 숫자 범위 조합 앞 3개와 전체 개수, 기본값 없는 물어볼 값은 이름", () => {
    const content = normalizeContent({ ...CONTENT, variables: [{ name: "트랙명", default: null }] });
    const example = exampleNames("{기수} {트랙명} {트랙}-{팀 번호}", content, CONTENT.roles?.[0], FALLBACK_EXAMPLE);
    expect(example).toEqual({ names: ["1기 트랙명 웹-1", "1기 트랙명 웹-2", "1기 트랙명 웹-3"], total: 10 });
    expect(exampleNames("{없음} {과정 코드}", content, null, FALLBACK_EXAMPLE).names).toEqual(["{없음} OZ"]);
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

  it("물어볼 값·여러 개 만들기 이름 확인: 기수 정보·이미 있는 이름·괄호", () => {
    expect(variableNameProblem(CONTENT, "기수")).toBe("과정 코드·과정명·기수는 기수 정보 값이라 쓸 수 없어요.");
    expect(variableNameProblem(CONTENT, "트랙")).toBe("이미 있는 이름이에요.");
    expect(variableNameProblem(CONTENT, "프로젝트", "프로젝트")).toBeNull();
    expect(variableNameProblem(CONTENT, "{a}")).toBe("이름에 { } 는 쓸 수 없어요.");
    expect(repeatSetProblems(CONTENT, { ...TEAM, key: "new", label: "팀" })).toEqual([
      "{팀 번호}은(는) 이미 있는 이름이에요.",
    ]);
    expect(repeatSetProblems(CONTENT, { ...TEAM, key: "new", label: "조", default_end: 21 })).toEqual([
      "한 번에 20개까지예요.",
    ]);
    expect(repeatSetProblems(CONTENT, { ...TRACK, key: "new", label: "반", default_values: ["A", "A", ""] })).toEqual([
      "빈 값이 있어요.",
      "겹치는 값이 있어요.",
    ]);
  });

  it("전용 역할 켜기: 이름은 항목 이름, 따르기를 끄고 비공개 + 허용 권한 / 끄기: 안쪽 채널 권한까지 뺀다 (F139)", () => {
    const content = normalizeContent({
      repeat_sets: [TEAM],
      roles: [{ key: "own_1", name: "x", hoist: false, mentionable: false }],
    });
    const channel: TemplateChannel = {
      type: "TEXT",
      name: "회의 {팀 번호}",
      sync_permissions: true,
      range_repeat: "team",
    };
    const on = setOwnRole(content, channel, true);
    expect(on.own_role).toMatchObject({ key: "own_2", name: "회의 {팀 번호}" });
    expect(on.sync_permissions).toBe(false);
    expect(on.overwrites).toEqual([
      { role: "@everyone", view_channel: "deny", send_messages: "inherit" },
      { role: "own_2", view_channel: "allow", send_messages: "allow" },
    ]);
    const category: TemplateCategory = {
      key: "c",
      name: "",
      range_repeat: "team",
      own_role: { key: "own", name: "{팀 번호}", hoist: false, mentionable: false },
      overwrites: [{ role: "own", view_channel: "allow", send_messages: "allow" }],
      channels: [
        {
          ...channel,
          overwrites: [{ role: "own", view_channel: "allow", send_messages: "inherit" }],
        },
      ],
    };
    const off = setOwnRole(content, category, false);
    expect(off.own_role).toBeNull();
    expect(off.overwrites).toEqual([]);
    expect(off.channels?.[0]?.overwrites).toEqual([]);
    // 이름이 비었으면 반복 값으로 채운다
    expect(setOwnRole<TemplateCategory>(content, { ...category, own_role: null }, true).own_role?.name).toBe(
      "{팀 번호}",
    );
  });

  it("여러 개 만들기를 바꾸면 전용 역할 이름의 반복 값도 따라가고, 모두 풀면 전용 역할을 뺀다", () => {
    const channel: TemplateChannel = { type: "TEXT", name: "{팀 번호}", sync_permissions: false, range_repeat: "team" };
    const before = setOwnRole(CONTENT, channel, true);
    const listed = setItemRepeat(CONTENT, before, "LIST", "track");
    expect(followRepeats(CONTENT, before, listed).own_role?.name).toBe("{팀 번호} {트랙}");
    const cleared = setItemRepeat(CONTENT, before, "RANGE", null);
    expect(followRepeats(CONTENT, before, cleared).own_role).toBeNull();
  });

  it("하나만 만드는 카테고리 안 채널의 전용 역할도 전용 역할 목록에 든다", () => {
    const own = { key: "q", name: "{트랙} 질문", hoist: false, mentionable: false };
    const content = normalizeContent({
      ...CONTENT,
      categories: [
        {
          key: "s",
          name: "스터디",
          channels: [{ type: "TEXT", name: "{트랙}", sync_permissions: false, list_repeat: "track", own_role: own }],
        },
      ],
    });
    expect(ownRoles(content).map((r) => r.key)).toEqual(["q"]);
  });
});

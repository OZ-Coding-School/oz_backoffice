import type { StaffAccess } from "@/features/staff/api";

import { normalizeContent } from "./guild-template-draft";
import {
  exampleNames,
  exampleSystem,
  FALLBACK_EXAMPLE,
  pruneUnused,
  renameVariable,
  variableNameProblem,
} from "./guild-template-wizard";
import type { GuildTemplateContent } from "./guild-templates";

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
  group: { prefix: "프로젝트_", example_values: ["1팀", "2팀", "3팀", "4팀"], role_kinds: [] },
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
});

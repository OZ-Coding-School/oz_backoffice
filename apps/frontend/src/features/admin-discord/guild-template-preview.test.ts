import { describe, expect, it } from "vitest";

import type { StaffCohort } from "@/features/staff/api";

import {
  exampleFor,
  expansionProblems,
  initialExample,
  rolesWhoSee,
  type Expansion,
  type ExpandedOverwrite,
} from "./guild-template-preview";
import type { GuildTemplateContent } from "./guild-templates";
import { ApiError } from "@/api/errors";

const cohort = (id: string, bootcamp: string, n: number) =>
  // 테스트 경계: 예시 기수에 필요한 칸만 채운다
  ({ id, bootcamp_id: bootcamp, bootcamp_name: bootcamp, cohort_number: n }) as StaffCohort;

describe("미리보기 예시 값 (F140)", () => {
  const access = { cohorts: [cohort("a11", "A", 11), cohort("a12", "A", 12), cohort("b3", "B", 3)] };

  it("과정 템플릿은 그 과정의 최근 기수, 공통은 기수 없이 시작한다", () => {
    expect(initialExample(access, "A").cohortId).toBe("a12");
    expect(initialExample(access, null).cohortId).toBeNull();
    expect(initialExample(access, "C").cohortId).toBeNull();
  });

  it("없는 값은 기본값(물어볼 값은 없으면 이름)으로 채우고 없어진 값은 뺀다", () => {
    // 테스트 경계: 예시 값 계산에 쓰는 칸만 채운 구성
    const content = {
      variables: [
        { name: "트랙", default: "" },
        { name: "프로젝트", default: "헬스 앱" },
      ],
      repeat_sets: [
        { key: "team", kind: "RANGE", label: "팀", default_start: 1, default_end: 5 },
        { key: "track", kind: "LIST", label: "트랙", default_values: ["웹", "AI"] },
      ],
    } as unknown as GuildTemplateContent;
    const shown = exampleFor(
      { cohortId: null, variables: { 트랙: "웹", 옛값: "x" }, repeats: { team: { start: 2, end: 3 } } },
      content,
    );
    expect(shown.variables).toEqual({ 트랙: "웹", 프로젝트: "헬스 앱" });
    expect(shown.repeats).toEqual({ team: { start: 2, end: 3 }, track: { values: ["웹", "AI"] } });
  });

  it("펼치기 오류 메시지는 ' / '로 나눠 문제 목록으로 만든다", () => {
    const error = new ApiError(422, "invalid_template_input", "펼친 결과가 올바르지 않습니다: 가 / 나");
    expect(expansionProblems(error, () => "x")).toEqual(["가", "나"]);
    expect(expansionProblems(new Error("boom"), () => "다시 시도")).toEqual(["다시 시도"]);
  });
});

describe("채널을 볼 수 있는 역할", () => {
  // 테스트 경계: 역할 id만 쓰는 펼친 결과
  const expansion = { roles: [{ id: "r1" }, { id: "r2" }, { id: "r3" }] } as Expansion;
  const ow = (kind: ExpandedOverwrite["kind"], ref: string, view: ExpandedOverwrite["view_channel"]) =>
    ({ kind, ref, view_channel: view, send_messages: "inherit" }) as ExpandedOverwrite;

  it("비공개 채널은 보기 허용인 역할만 본다", () => {
    expect(rolesWhoSee(expansion, [ow("EVERYONE", "", "deny"), ow("TEMPLATE", "r2", "allow")])).toEqual(
      new Set(["r2"]),
    );
  });

  it("공개 채널은 보기 거부가 아닌 모든 역할이 본다", () => {
    expect(rolesWhoSee(expansion, [ow("TEMPLATE", "r3", "deny")])).toEqual(new Set(["r1", "r2"]));
  });
});

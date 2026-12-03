import { describe, expect, it } from "vitest";

import type { DiscordGuild } from "./api";
import {
  addDays,
  dateExample,
  dateFormatError,
  dateToken,
  defaultGuild,
  formatDate,
  mentionError,
  mentionToken,
  offsetError,
} from "./body-helpers";

describe("dateToken", () => {
  it("기본 형식이면 형식을 붙이지 않고, 다른 형식은 ':' 뒤에", () => {
    expect(dateToken("개강일", "M월 D일", { mode: "none" })).toBe("{개강일}");
    expect(dateToken("개강일", "M/D(요일)", { mode: "none" })).toBe("{개강일:M/D(요일)}");
  });
  it("계산은 이름 뒤에 +N주·-N일", () => {
    expect(dateToken("개강일", "M/D(요일)", { mode: "offset", sign: "+", n: 2, unit: "주" })).toBe(
      "{개강일+2주:M/D(요일)}",
    );
    expect(dateToken("마감일", "M월 D일", { mode: "offset", sign: "-", n: 3, unit: "일" })).toBe("{마감일-3일}");
  });
  it("D-day는 형식 없이", () => {
    expect(dateToken("종강일", "YYYY.MM.DD", { mode: "dday" })).toBe("{D-day:종강일}");
  });
});

describe("formatDate (백엔드 format_date와 같다)", () => {
  it("연·월·일·요일 토큰", () => {
    expect(formatDate("2026-03-02")).toBe("3월 2일");
    expect(formatDate("2026-03-02", "M/D(요일)")).toBe("3/2(월)");
    expect(formatDate("2026-03-02", "YYYY.MM.DD 요일요일")).toBe("2026.03.02 월요일");
    expect(formatDate("2026-12-06", "YY-M-D 요일")).toBe("26-12-6 일");
  });
  it("토큰이 아닌 글자는 그대로", () => {
    expect(formatDate("2026-03-02", "[M]")).toBe("[3]");
  });
});

describe("addDays·dateExample", () => {
  it("달·해를 넘어 계산한다", () => {
    expect(addDays("2026-12-25", 14)).toBe("2027-01-08");
    expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
  });
  it("예시는 기준 날짜로 계산한 결과", () => {
    expect(dateExample("2026-12-03", "M/D(요일)", { mode: "offset", sign: "+", n: 2, unit: "주" })).toBe("12/17(목)");
    expect(dateExample("2026-12-03", "", { mode: "none" })).toBe("12월 3일");
  });
});

describe("입력 확인", () => {
  it("형식은 비거나 중괄호가 있으면 안 된다", () => {
    expect(dateFormatError(" ")).toBe("형식을 입력하세요.");
    expect(dateFormatError("M}D")).toBe("형식에는 중괄호를 쓸 수 없어요.");
    expect(dateFormatError("M.D")).toBeNull();
  });
  it("계산 수는 1~999", () => {
    expect(offsetError({ mode: "offset", sign: "+", n: 0, unit: "일" })).not.toBeNull();
    expect(offsetError({ mode: "offset", sign: "+", n: 1000, unit: "일" })).not.toBeNull();
    expect(offsetError({ mode: "offset", sign: "+", n: 1.5, unit: "일" })).not.toBeNull();
    expect(offsetError({ mode: "offset", sign: "+", n: 999, unit: "주" })).toBeNull();
    expect(offsetError({ mode: "none" })).toBeNull();
  });
  it("멘션 이름", () => {
    expect(mentionError("")).not.toBeNull();
    expect(mentionError("a{b")).not.toBeNull();
    expect(mentionToken("role", " AH 3기 ")).toBe("{@역할:AH 3기}");
    expect(mentionToken("channel", "공지")).toBe("{#채널:공지}");
  });
});

describe("defaultGuild", () => {
  const g = (id: string, cohort: DiscordGuild["cohort"]): DiscordGuild => ({
    id,
    name: id,
    icon_url: null,
    approximate_member_count: null,
    approximate_presence_count: null,
    guild_type: cohort ? "COHORT" : "ALUMNI",
    cohort,
  });
  const alumni = g("alumni", null);
  const be11 = g("be11", { id: "c11", bootcamp_id: "be", bootcamp_name: "백엔드", cohort_number: 11 });
  const be12 = g("be12", { id: "c12", bootcamp_id: "be", bootcamp_name: "백엔드", cohort_number: 12 });
  const fe1 = g("fe1", { id: "f1", bootcamp_id: "fe", bootcamp_name: "프론트", cohort_number: 1 });
  const all = [alumni, fe1, be11, be12];
  it("템플릿 기수의 서버 → 같은 과정 최근 기수 → 첫 기수 서버", () => {
    expect(defaultGuild(all, "c11", null)?.id).toBe("be11");
    expect(defaultGuild(all, null, "be")?.id).toBe("be12");
    expect(defaultGuild(all, null, null)?.id).toBe("fe1");
    expect(defaultGuild([alumni], null, null)?.id).toBe("alumni");
    expect(defaultGuild([], null, null)).toBeUndefined();
  });
});

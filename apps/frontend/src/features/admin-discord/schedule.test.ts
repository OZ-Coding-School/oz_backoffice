import { describe, expect, it } from "vitest";

import { DEFAULT_PICK, fromCron, nextRuns, pickError, toCron, type RepeatPick } from "./schedule";

const pick = (p: Partial<RepeatPick>): RepeatPick => ({ ...DEFAULT_PICK, ...p });

describe("toCron · fromCron", () => {
  it.each([
    [pick({ kind: "daily", time: "10:00" }), "0 10 * * *"],
    [pick({ kind: "weekdays", time: "09:30" }), "30 9 * * 1-5"],
    [pick({ kind: "weekend", time: "18:05" }), "5 18 * * 0,6"],
    [pick({ kind: "days", days: [5, 1, 3], time: "00:00" }), "0 0 * * 1,3,5"],
    [pick({ kind: "monthly", date: 15, time: "23:59" }), "59 23 15 * *"],
  ])("%o ↔ %s", (p, cron) => {
    expect(toCron(p)).toBe(cron);
    expect(fromCron(cron)).toEqual(p.kind === "days" ? { ...p, days: [1, 3, 5] } : p);
  });

  it("다른 표기도 같은 고르기로 읽는다", () => {
    expect(fromCron("0 9 * * MON-FRI")?.kind).toBe("weekdays");
    expect(fromCron("0 9 * * 6,7")?.kind).toBe("weekend");
    expect(fromCron("0 9 * * 0-6")?.kind).toBe("daily");
    expect(fromCron("0 9 * * 5")).toEqual(pick({ kind: "days", days: [5], time: "09:00" }));
  });

  it.each(["*/10 * * * *", "0 9,13 * * *", "0 9 1 1 *", "0 9 1 * 1", "0 9-18 * * *", "0 24 * * *", "", null])(
    "고를 수 없는 일정 %s은 null",
    (cron) => {
      expect(fromCron(cron)).toBeNull();
    },
  );
});

describe("pickError", () => {
  it("요일 고르기는 요일이 하나 이상, 시각은 HH:mm", () => {
    expect(pickError(pick({ kind: "days", days: [] }))).toBe("요일을 하나 이상 고르세요.");
    expect(pickError(pick({ time: "" }))).toBe("시각을 고르세요.");
    expect(pickError(pick({ time: "24:00" }))).toBe("시각을 고르세요.");
    expect(pickError(pick({}))).toBeNull();
  });
});

describe("nextRuns (한국 시간)", () => {
  // 2026-12-04(금) 11:00 KST
  const now = Date.parse("2026-12-04T11:00:00+09:00");

  it("매일: 오늘 시각이 지났으면 내일부터", () => {
    expect(nextRuns(pick({ time: "10:00" }), now)).toEqual([
      "2026-12-05T10:00:00+09:00",
      "2026-12-06T10:00:00+09:00",
      "2026-12-07T10:00:00+09:00",
    ]);
    expect(nextRuns(pick({ time: "11:00" }), now, 1)).toEqual(["2026-12-05T11:00:00+09:00"]);
    expect(nextRuns(pick({ time: "11:01" }), now, 1)).toEqual(["2026-12-04T11:01:00+09:00"]);
  });

  it("평일 · 주말 · 요일", () => {
    expect(nextRuns(pick({ kind: "weekdays", time: "09:00" }), now, 2)).toEqual([
      "2026-12-07T09:00:00+09:00",
      "2026-12-08T09:00:00+09:00",
    ]);
    expect(nextRuns(pick({ kind: "weekend", time: "09:00" }), now, 2)).toEqual([
      "2026-12-05T09:00:00+09:00",
      "2026-12-06T09:00:00+09:00",
    ]);
    expect(nextRuns(pick({ kind: "days", days: [3], time: "09:00" }), now, 1)).toEqual(["2026-12-09T09:00:00+09:00"]);
  });

  it("매월 31일은 31일이 있는 달만, 자정 전후 한국 날짜 기준", () => {
    expect(nextRuns(pick({ kind: "monthly", date: 31, time: "00:30" }), now, 3)).toEqual([
      "2026-12-31T00:30:00+09:00",
      "2027-01-31T00:30:00+09:00",
      "2027-03-31T00:30:00+09:00",
    ]);
  });

  it("고른 값이 모자라면 빈 목록", () => {
    expect(nextRuns(pick({ kind: "days", days: [] }), now)).toEqual([]);
  });
});

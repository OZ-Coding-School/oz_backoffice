import { dayOfWeek, dayTone, SATURDAY_TEXT, SUNDAY_TEXT, weekdayTone } from "./calendar-tone";

describe("달력 날짜 색: 토 파랑, 일·공휴일 빨강", () => {
  it("요일을 KST 날짜 키로 구한다", () => {
    expect(dayOfWeek("2026-12-05")).toBe(6); // 토
    expect(dayOfWeek("2026-12-06")).toBe(0); // 일
    expect(dayOfWeek("2026-12-07")).toBe(1); // 월
  });

  it("토요일은 파랑, 일요일은 빨강, 평일은 기본색(null), 평일 공휴일은 빨강", () => {
    expect(dayTone("2026-12-05")).toBe(SATURDAY_TEXT);
    expect(dayTone("2026-12-06")).toBe(SUNDAY_TEXT);
    expect(dayTone("2026-12-07")).toBeNull();
    expect(dayTone("2026-12-25", true)).toBe(SUNDAY_TEXT); // 성탄절(금)
    expect(dayTone("2026-12-05", true)).toBe(SUNDAY_TEXT); // 토요일 공휴일도 빨강
  });

  it("요일 머리: 0(일) 빨강, 6(토) 파랑", () => {
    expect(weekdayTone(0)).toBe(SUNDAY_TEXT);
    expect(weekdayTone(6)).toBe(SATURDAY_TEXT);
    expect(weekdayTone(3)).toBeNull();
  });
});

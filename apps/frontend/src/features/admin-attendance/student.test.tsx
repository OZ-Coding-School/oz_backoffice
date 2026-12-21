import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl, errorBody } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import {
  CORRECTION_CODES,
  calendarWeeks,
  checkActions,
  codesLabel,
  codesVariant,
  monthOf,
  shiftDay,
  shiftMonth,
  toggleCode,
} from "./student";
import type { History, HistoryDetail, MonthDay, StudentDay, StudentMonth } from "./student-api";

const ADMIN = makeMe({ name: "김운영", account_type: "STAFF", is_super_admin: false });
const SID = "0193d5c0-0000-7000-8000-000000000001";
const H1 = "0193d5c0-0000-7000-8000-0000000000a1";
const H2 = "0193d5c0-0000-7000-8000-0000000000a2";
const URL = `/admin/attendance/students/${SID}?cohort=c8&date=2026-12-17`;

const ACCESS: StaffAccess = {
  is_super_admin: false,
  position: null,
  permissions: [
    { code: "attendance.monitor.read", is_global: true, bootcamp_ids: [], cohort_ids: [] },
    { code: "attendance.roster.manage", is_global: true, bootcamp_ids: [], cohort_ids: [] },
  ],
  cohorts: [
    {
      id: "c8",
      bootcamp_id: "b1",
      bootcamp_name: "프로덕트 디자인",
      cohort_number: 8,
      start_date: "2026-11-01",
      end_date: "2027-04-30",
      status: "ONGOING",
    },
  ],
};

function monthDays(): MonthDay[] {
  return Array.from({ length: 31 }, (_, i) => {
    const date = `2026-12-${String(i + 1).padStart(2, "0")}`;
    const wd = new Date(`${date}T00:00:00Z`).getUTCDay();
    const classDay = wd !== 0 && wd !== 6 && date !== "2026-12-25";
    return {
      date,
      class_day: classDay,
      no_class_reason: date === "2026-12-25" ? "public_holiday" : classDay ? null : "not_class_day",
      holiday_name: date === "2026-12-25" ? "기독탄신일" : null,
      hrd:
        classDay && date < "2026-12-18"
          ? {
              status_code: date === "2026-12-17" ? "02" : "01",
              status_name: date === "2026-12-17" ? "지각" : "출석",
              entry_time: "10:05",
              exit_time: "18:52",
            }
          : null,
      pending_checks: date === "2026-12-17" ? 1 : 0,
      correction: date === "2026-12-16" ? "PENDING" : null,
    };
  });
}

function month(viewer = { can_check: true, can_correct: false }): StudentMonth {
  return {
    student: {
      student_id: SID,
      name: "이도윤",
      status: "ENROLLED",
      zep_nickname: "PD_08_이도윤",
      zep_nickname_source: "auto",
      zep_nickname_changed_at: null,
      duplicate_name: false,
      discord_user_id: "123456789012345678",
      paused_from: null,
      paused_until: null,
      pause_reason: null,
      hrd_trainee_id: "TR001",
      monitored: true,
      excluded_reason: null,
      month_break_warnings: 2,
    },
    month: "2026-12",
    today: "2026-12-18",
    days: monthDays(),
    summary: {
      class_days: 22,
      class_days_elapsed: 14,
      hrd: [
        { code: "01", name: "출석", count: 12 },
        { code: "02", name: "지각", count: 1 },
      ],
      pending_total: 3,
      pending_today: 0,
      break_warnings: 2,
      break_average_minutes: 43,
      break_max_minutes: 65,
      break_limit_minutes: 80,
      corrections_pending: 1,
      corrections_reflected: 0,
    },
    viewer,
  };
}

const DAY: StudentDay = {
  date: "2026-12-17",
  class_day: true,
  no_class_reason: null,
  holiday_name: null,
  schedule: {
    watch_start: "09:00",
    start: "10:00",
    zep_late_from: "10:11",
    late_entry_from: "10:11",
    lunch_start: "11:50",
    lunch_end: "12:50",
    end: "18:50",
    normal_checkout_from: "18:40",
    checkout_deadline: "19:50",
  },
  hrd: { status_code: "02", status_name: "지각", entry_time: "10:05", exit_time: "18:52" },
  hrd_fetched_at: "2026-12-17T10:00:00Z",
  zep_entered_at: "2026-12-17T00:58:00Z",
  ready_at: "2026-12-17T01:02:00Z",
  break_minutes: 65,
  break_limit_minutes: 80,
  break_count: 2,
  segments: [
    { kind: "ZEP_ONLINE", start: "2026-12-17T00:58:00Z", end: "2026-12-17T05:00:00Z" },
    { kind: "ZEP_ONLINE", start: "2026-12-17T05:30:00Z", end: "2026-12-17T09:52:00Z" },
    { kind: "CAMERA_ON", start: "2026-12-17T01:02:00Z", end: "2026-12-17T05:00:00Z" },
    { kind: "ZEP_EXIT", start: "2026-12-17T05:00:00Z", end: "2026-12-17T05:30:00Z" },
  ],
  breaks: [
    {
      id: "b1",
      kind: "ZEP_EXIT",
      started_at: "2026-12-17T05:00:00Z",
      ended_at: "2026-12-17T05:30:00Z",
      minutes: 30,
      counted: false,
      over_minutes: 10,
      warning_seq: null,
      warning_canceled: false,
      histories: [{ id: H1, type: "EXIT_OVER_LIMIT", occurred_at: "2026-12-17T05:21:00Z" }],
    },
  ],
};

function history(extra: Partial<History> = {}): History {
  return {
    id: H1,
    student_id: SID,
    student_name: "이도윤",
    attend_date: "2026-12-17",
    type: "EXIT_OVER_LIMIT",
    occurred_at: "2026-12-17T05:21:00Z",
    message_text: null,
    interval: {
      id: "b1",
      kind: "ZEP_EXIT",
      started_at: "2026-12-17T05:00:00Z",
      ended_at: "2026-12-17T05:30:00Z",
      minutes: 30,
      over_limit_seq: null,
      counted_as_break: false,
      warning_canceled: false,
    },
    needs_check: true,
    check_status: "PENDING",
    check_result: null,
    checked_by_id: null,
    checked_by_name: null,
    checked_at: null,
    memo: null,
    correction_id: null,
    ...extra,
  };
}

const HISTORIES: History[] = [
  history({
    id: H2,
    type: "FIRST_ENTRY",
    occurred_at: "2026-12-17T00:58:00Z",
    interval: null,
    needs_check: false,
    check_status: null,
  }),
  history(),
];

function mockApi({ viewer, failMonth = false }: { viewer?: StudentMonth["viewer"]; failMonth?: boolean } = {}) {
  const posted: { check?: unknown; correction?: unknown } = {};
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(ACCESS)),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}"), () =>
      failMonth ? HttpResponse.json(errorBody("internal_error"), { status: 500 }) : HttpResponse.json(month(viewer)),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}"), () =>
      HttpResponse.json(DAY),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/histories"), () =>
      HttpResponse.json({
        items: [...HISTORIES].reverse(),
        counts: { pending: 1, done: 0, reference: 1 },
        next_cursor: null,
      }),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/histories/{history_id}"), ({ params }) => {
      const h = HISTORIES.find((x) => x.id === params.history_id)!;
      return HttpResponse.json({ ...h, process: [] } satisfies HistoryDetail);
    }),
    http.post(
      apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/histories/{history_id}/check"),
      async ({ request }) => {
        posted.check = await request.json();
        return HttpResponse.json({ ...history(), check_status: "DONE", check_result: "BREAK_TREATED", process: [] });
      },
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/corrections"), () =>
      HttpResponse.json({ items: [], next_cursor: null }),
    ),
    http.post(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/corrections"), async ({ request }) => {
      posted.correction = await request.json();
      return HttpResponse.json(errorBody("attendance_correction_manager_only"), { status: 403 });
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/students/{student_id}"), () =>
      HttpResponse.json(errorBody("forbidden"), { status: 403 }),
    ),
  );
  return posted;
}

beforeEach(() => {
  resetAuth();
  mockSignedIn(ADMIN);
});

describe("출결 > 수강생 출결 상세 (FA-4)", () => {
  it("수강생 정보·달력·이달 요약·고른 날 기록을 보여 준다", async () => {
    mockApi();
    renderRoute(URL);

    expect(await screen.findByRole("heading", { name: "이도윤" })).toBeInTheDocument();
    const info = screen.getByRole("region", { name: "수강생 정보" });
    expect(info).toHaveTextContent("PD_08_이도윤");
    expect(info).toHaveTextContent("TR001");
    expect(within(info).getByRole("button", { name: "수정" })).toBeInTheDocument();

    const calendar = screen.getByRole("region", { name: "달력" });
    expect(within(calendar).getByRole("link", { name: "12월 17일" })).toHaveAttribute("aria-current", "date");
    expect(within(calendar).getByText("기독탄신일")).toBeInTheDocument();
    expect(within(calendar).getByText("정정 반영 대기")).toBeInTheDocument();
    expect(within(calendar).getByText("확인 1")).toBeInTheDocument();

    const summary = screen.getByRole("region", { name: "이달 요약" });
    expect(summary).toHaveTextContent("14 / 22일");
    expect(summary).toHaveTextContent("평균 43분");
    expect(summary).toHaveTextContent("반영 대기 1 · 반영됨 0");

    const day = screen.getByRole("region", { name: "고른 날" });
    expect(within(day).getByRole("heading", { name: "12월 17일 (목)" })).toBeInTheDocument();
    expect(await within(day).findByText("입실 10:05 · 퇴실 18:52")).toBeInTheDocument();
    expect(day).toHaveTextContent("65 / 80분 · 2회");
    const rows = await within(day).findAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent("최초 입실");
    expect(rows[2]).toHaveTextContent("ZEP 퇴실 제한 초과");
    expect(rows[2]).toHaveTextContent("확인 필요");
  });

  it("확인 필요만 거르고 휴식 기록 탭을 본다", async () => {
    mockApi();
    const user = userEvent.setup();
    renderRoute(URL);
    const day = await screen.findByRole("region", { name: "고른 날" });
    await within(day).findByText("최초 입실");

    await user.click(within(day).getByRole("radio", { name: "확인 필요" }));
    await waitFor(() => expect(within(day).queryByText("최초 입실")).not.toBeInTheDocument());

    await user.click(within(day).getByRole("tab", { name: /휴식 기록/ }));
    expect(await within(day).findByText("휴식에 넣지 않음 · 1회 제한 10분 초과")).toBeInTheDocument();
  });

  it("조교는 휴식으로 처리하고 경고 1회를 붙인다 (출결 정정 완료는 보이지 않음)", async () => {
    const posted = mockApi();
    const user = userEvent.setup();
    renderRoute(`${URL}&history=${H1}`);

    const panel = await screen.findByRole("dialog");
    expect(await within(panel).findByRole("radio", { name: /휴식으로 처리/ })).toBeInTheDocument();
    expect(within(panel).queryByRole("radio", { name: /출결 정정 완료/ })).not.toBeInTheDocument();

    await user.click(within(panel).getByRole("radio", { name: /휴식으로 처리/ }));
    expect(panel).toHaveTextContent("휴식으로 처리하면 95분 → 하루 휴식 초과");
    await user.click(within(panel).getByRole("switch", { name: "경고 1회" }));
    await user.click(within(panel).getByRole("button", { name: "처리하기" }));
    expect(within(panel).getByRole("alert")).toHaveTextContent("사유를 적어 주세요.");

    await user.type(within(panel).getByRole("textbox", { name: "사유" }), "개인 사정 통화");
    await user.click(within(panel).getByRole("button", { name: "처리하기" }));
    await waitFor(() => expect(posted.check).toEqual({ action: "BREAK", warning: true, memo: "개인 사정 통화" }));
  });

  it("운영매니저는 출결 정정 완료를 고르고 오류를 그대로 보여 준다", async () => {
    const posted = mockApi({ viewer: { can_check: true, can_correct: true } });
    const user = userEvent.setup();
    renderRoute(`${URL}&history=${H1}`);

    const panel = await screen.findByRole("dialog");
    await user.click(await within(panel).findByRole("radio", { name: /출결 정정 완료/ }));
    const codes = within(panel).getByRole("group", { name: "요청 출결" });
    const pick = (name: string) => user.click(within(codes).getByRole("button", { name }));
    const pressed = () =>
      within(codes)
        .getAllByRole("button", { pressed: true })
        .map((b) => b.textContent);
    // 지각·외출·조퇴는 함께, 출석·결석은 혼자만
    await pick("조퇴");
    await pick("지각");
    expect(pressed()).toEqual(["지각", "조퇴"]);
    await pick("출석");
    expect(pressed()).toEqual(["출석"]);
    await pick("지각");
    await pick("조퇴");
    expect(pressed()).toEqual(["지각", "조퇴"]);
    expect(within(panel).queryByRole("textbox", { name: "요청 퇴실 시각" })).not.toBeInTheDocument();
    expect(within(panel).queryByRole("textbox", { name: "운영진 메모" })).not.toBeInTheDocument();
    await user.type(within(panel).getByRole("textbox", { name: "사유" }), "병원 진료");
    expect(panel).toHaveTextContent("수강생에게 출결 정정 DM이 가요");
    await user.click(within(panel).getByRole("button", { name: "출결 정정 남기기" }));

    expect(await within(panel).findByRole("alert")).toHaveTextContent("출결 정정은 과정 운영매니저만 할 수 있어요.");
    expect(posted.correction).toEqual({
      history_ids: [H1],
      requested_codes: ["03", "05"],
      reason: "병원 진료",
    });
  });

  it("불러오지 못하면 다시 시도를 보여 준다", async () => {
    mockApi({ failMonth: true });
    renderRoute(URL);
    expect(await screen.findByRole("button", { name: /다시 시도/ }, { timeout: 3000 })).toBeInTheDocument();
  });
});

describe("수강생 출결 상세 도우미", () => {
  it("요청 출결은 HRD 코드대로, 출석·결석은 혼자만 고른다", () => {
    expect(CORRECTION_CODES.map((c) => `${c.value} ${c.label}`)).toEqual([
      "01 출석",
      "02 결석",
      "03 지각",
      "04 외출",
      "05 조퇴",
    ]);
    expect(toggleCode([], "05")).toEqual(["05"]);
    expect(toggleCode(["05"], "03")).toEqual(["03", "05"]);
    expect(toggleCode(["03", "05"], "05")).toEqual(["03"]);
    expect(toggleCode(["03"], "03")).toEqual([]);
    expect(toggleCode(["03", "04"], "02")).toEqual(["02"]);
    expect(toggleCode(["02"], "02")).toEqual(["02"]);
    expect(toggleCode(["01"], "04")).toEqual(["04"]);
    expect(codesLabel(["03", "04", "05"])).toBe("지각·외출·조퇴");
    expect(codesVariant(["01"])).toBe("success");
    expect(codesVariant(["02"])).toBe("destructive");
    expect(codesVariant(["03", "05"])).toBe("warning");
  });

  it("처리 선택지는 유형과 구간에 따른다", () => {
    expect(checkActions(history())).toEqual(["NO_ACTION", "BREAK"]);
    expect(checkActions(history({ interval: { ...history().interval!, ended_at: null } }))).toEqual(["NO_ACTION"]);
    expect(
      checkActions(history({ type: "BREAK_OVER_LIMIT", interval: { ...history().interval!, kind: "CAMERA_OFF" } })),
    ).toEqual(["NO_ACTION", "CANCEL_WARNING"]);
    expect(checkActions(history({ type: "NO_CHECKOUT", interval: null }))).toEqual(["NO_ACTION"]);
  });

  it("달·날 이동과 달력 칸", () => {
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
    expect(shiftDay("2026-12-31", 1)).toBe("2027-01-01");
    expect(monthOf({ date: "2026-11-03" })).toBe("2026-11");
    expect(monthOf({ month: "2026-10", date: "2026-11-03" })).toBe("2026-10");
    expect(monthOf({})).toBeUndefined();
    const weeks = calendarWeeks(monthDays());
    expect(weeks[0]?.slice(0, 2)).toEqual([null, null]);
    expect(weeks[0]?.[2]?.date).toBe("2026-12-01");
    expect(weeks.every((w) => w.length === 7)).toBe(true);
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl, errorBody } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import { calendarWeeks, monthOf, shiftDay, shiftMonth } from "./student";
import type { History, MonthDay, StudentDay, StudentMonth } from "./student-api";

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
      pending_warnings: date === "2026-12-17" ? 1 : 0,
      note_count: 0,
    };
  });
}

function month(viewer = { can_check: true }, today = "2026-12-18"): StudentMonth {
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
    today,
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
    start: "10:00",
    entry_deadline: "10:10",
    qr_check: "10:05",
    zep_check: "10:11",
    late_entry_from: "10:11",
    lunch_start: "11:50",
    lunch_end: "12:50",
    end: "18:50",
    normal_checkout_from: "18:40",
    end_summary: "18:51",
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
      end_reason: "RETURNED",
      overflow_minutes: 0,
      over_minutes: 10,
      warning_decision: "PENDING",
      warning_reason: null,
      decided_by_name: null,
      decided_at: null,
      overflow_started_at: null,
      monthly_warning_count: null,
      dm_sent_at: null,
      histories: [{ id: H1, type: "BREAK_OVER_LIMIT", occurred_at: "2026-12-17T05:21:00Z" }],
    },
  ],
  notes: [],
};

function history(extra: Partial<History> = {}): History {
  return {
    id: H1,
    student_id: SID,
    student_name: "이도윤",
    attend_date: "2026-12-17",
    type: "BREAK_OVER_LIMIT",
    group: "ALERT",
    occurred_at: "2026-12-17T05:21:00Z",
    message_text: null,
    interval: {
      id: "b1",
      kind: "ZEP_EXIT",
      started_at: "2026-12-17T05:00:00Z",
      ended_at: "2026-12-17T05:30:00Z",
      end_reason: "RETURNED",
      minutes: 30,
      overflow_minutes: 0,
      over_limit_at: "2026-12-17T05:21:00Z",
      warning_decision: "PENDING",
    },
    ...extra,
  };
}

const HISTORIES: History[] = [
  history({
    id: H2,
    type: "ZEP_ENTER",
    group: "RECORD",
    occurred_at: "2026-12-17T00:58:00Z",
    interval: null,
  }),
  history(),
];

function mockApi({
  viewer,
  failMonth = false,
  today,
  day = DAY,
}: { viewer?: StudentMonth["viewer"]; failMonth?: boolean; today?: string; day?: StudentDay } = {}) {
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(ACCESS)),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}"), () =>
      failMonth
        ? HttpResponse.json(errorBody("internal_error"), { status: 500 })
        : HttpResponse.json(month(viewer, today)),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}"), () =>
      HttpResponse.json(day),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/histories"), () =>
      HttpResponse.json({
        items: [...HISTORIES].reverse(),
        counts: { record: 1, entry_check: 0, alert: 1, correction: 0 },
        next_cursor: null,
      }),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/histories/{history_id}"), ({ params }) => {
      const h = HISTORIES.find((x) => x.id === params.history_id)!;
      return HttpResponse.json(h);
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/students/{student_id}"), () =>
      HttpResponse.json(errorBody("forbidden"), { status: 403 }),
    ),
  );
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
    expect(within(calendar).getByText("경고 결정 1")).toBeInTheDocument();

    const summary = screen.getByRole("region", { name: "이달 요약" });
    expect(summary).toHaveTextContent("14 / 22일");
    expect(summary).toHaveTextContent("평균 43분");

    const day = screen.getByRole("region", { name: "고른 날" });
    expect(within(day).getByRole("heading", { name: "12월 17일 (목)" })).toBeInTheDocument();
    expect(await within(day).findByText("입실 10:05 · 퇴실 18:52")).toBeInTheDocument();
    expect(day).toHaveTextContent("65 / 80분 · 2회");
    const rows = await within(day).findAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent("ZEP 입장");
    expect(rows[1]).toHaveTextContent("기록");
    expect(rows[2]).toHaveTextContent("1회 휴식 제한 초과");
    expect(rows[2]).toHaveTextContent("경고 결정 대기");
    expect(rows[2]).toHaveTextContent("알림");
  });

  it("기록을 빼고 보고 휴식 기록 탭을 본다", async () => {
    mockApi();
    const user = userEvent.setup();
    renderRoute(URL);
    const day = await screen.findByRole("region", { name: "고른 날" });
    expect(await within(day).findAllByRole("row")).toHaveLength(3);

    await user.click(within(day).getByRole("radio", { name: "기록 제외" }));
    await waitFor(() => expect(within(day).getAllByRole("row")).toHaveLength(2));
    expect(within(day).queryByText("ZEP 입장")).not.toBeInTheDocument();

    await user.click(within(day).getByRole("tab", { name: /휴식 기록/ }));
    expect(await within(day).findByText("1회 휴식 제한 초과 · 경고 결정 대기")).toBeInTheDocument();
    expect(day).toHaveTextContent("· 2회 · 불참 0분 · 점심·수업 외 시간은 빼요");
  });

  it("그날의 경고 결정: 제재 없음은 사유를 적어야 결정한다 (T93)", async () => {
    let body: unknown = null;
    mockApi({ today: "2026-12-17" });
    server.use(
      http.post(
        apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/breaks/{break_id}/warning"),
        async ({ request }) => {
          body = await request.json();
          return HttpResponse.json({
            break_id: "b1",
            decision: "NO_SANCTION",
            reason: "카메라 늦게 켬",
            decided_at: "2026-12-17T06:00:00Z",
            monthly_warnings: 2,
            outing_target: false,
          });
        },
      ),
    );
    const user = userEvent.setup();
    renderRoute(`${URL}&tab=breaks&break=b1`);
    const panel = await screen.findByRole("dialog");
    expect(within(panel).getByText("1회 휴식 제한 초과")).toBeInTheDocument();
    expect(panel).toHaveTextContent("경고 처리하면 3회 → 외출 처리 대상");
    const submit = within(panel).getByRole("button", { name: "결정" });
    expect(submit).toBeDisabled();

    await user.click(within(panel).getByRole("radio", { name: /제재 없음/ }));
    expect(submit).toBeDisabled();
    await user.type(within(panel).getByLabelText("사유 (필수)"), "카메라 늦게 켬");
    await user.click(submit);
    await waitFor(() => expect(body).toEqual({ decision: "NO_SANCTION", reason: "카메라 늦게 켬" }));
  });

  it("경고 처리는 사유 없이 결정하고, 이미 결정했으면 409 문구를 보여 준다", async () => {
    mockApi({ today: "2026-12-17" });
    server.use(
      http.post(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/breaks/{break_id}/warning"), () =>
        HttpResponse.json(errorBody("warning_already_decided"), { status: 409 }),
      ),
    );
    const user = userEvent.setup();
    renderRoute(`${URL}&tab=breaks&break=b1`);
    const panel = await screen.findByRole("dialog");
    await user.click(within(panel).getByRole("radio", { name: /경고 처리/ }));
    expect(within(panel).queryByLabelText("사유 (필수)")).not.toBeInTheDocument();
    await user.click(within(panel).getByRole("button", { name: "결정" }));
    expect(await within(panel).findByRole("alert")).toBeInTheDocument();
  });

  it("지난 날·결정한 휴식은 보기만 한다", async () => {
    const decided: StudentDay = {
      ...DAY,
      breaks: DAY.breaks.map((b) => ({
        ...b,
        warning_decision: "WARNED" as const,
        warning_reason: "1회 휴식 제한 초과로 경고",
        decided_by_name: "김조교",
        decided_at: "2026-12-17T06:00:00Z",
        monthly_warning_count: 2,
      })),
    };
    mockApi({ day: decided });
    const user = userEvent.setup();
    renderRoute(`${URL}&tab=breaks`);
    const day = await screen.findByRole("region", { name: "고른 날" });
    expect(await within(day).findByText("1회 휴식 제한 초과 · 경고 1회 부여(월 누적 2회)")).toBeInTheDocument();
    await user.click(within(day).getByRole("button", { name: /휴식 경고 결정 열기/ }));
    const panel = await screen.findByRole("dialog");
    expect(panel).toHaveTextContent("2회째 경고");
    expect(panel).toHaveTextContent("김조교");
    expect(within(panel).queryByRole("radio")).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "결정" })).not.toBeInTheDocument();
  });

  it("메모: 남기고, 내 메모만 수정·삭제할 수 있다", async () => {
    let created: unknown = null;
    const withNotes: StudentDay = {
      ...DAY,
      notes: [
        {
          id: "n1",
          body: "DM으로 확인함",
          author_id: "u1",
          author_name: "김운영",
          created_at: "2026-12-17T05:45:00Z",
          updated_at: "2026-12-17T05:45:00Z",
          mine: true,
        },
        {
          id: "n2",
          body: "전날 미퇴실 공유 받음",
          author_id: "u2",
          author_name: "박매니저",
          created_at: "2026-12-17T07:10:00Z",
          updated_at: "2026-12-17T07:10:00Z",
          mine: false,
        },
      ],
    };
    mockApi({ day: withNotes });
    server.use(
      http.post(
        apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}/notes"),
        async ({ request }) => {
          created = await request.json();
          return HttpResponse.json(withNotes.notes[0]!, { status: 201 });
        },
      ),
    );
    const user = userEvent.setup();
    renderRoute(`${URL}&tab=notes`);
    const list = await screen.findByRole("list", { name: "메모" });
    const items = within(list).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("내 메모");
    expect(within(items[0]!).getByRole("button", { name: "수정" })).toBeInTheDocument();
    expect(within(items[1]!).queryByRole("button", { name: "수정" })).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("새 메모"), "오후 다시 확인");
    expect(screen.getByText("8 / 1,000")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "메모 남기기" }));
    await waitFor(() => expect(created).toEqual({ body: "오후 다시 확인" }));
  });

  it("조회 권한만 있으면 메모를 쓰지 못한다", async () => {
    mockApi({ viewer: { can_check: false } });
    renderRoute(`${URL}&tab=notes`);
    expect(await screen.findByText("이 날의 메모가 없어요")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "메모 남기기" })).not.toBeInTheDocument();
  });

  it("히스토리 패널은 보기만 한다 (처리 버튼 없음, T82)", async () => {
    mockApi();
    renderRoute(`${URL}&history=${H1}`);
    const panel = await screen.findByRole("dialog");
    expect(await within(panel).findByText("휴식 (ZEP 퇴장)")).toBeInTheDocument();
    expect(within(panel).queryByRole("radio")).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "처리하기" })).not.toBeInTheDocument();
  });

  it("불러오지 못하면 다시 시도를 보여 준다", async () => {
    mockApi({ failMonth: true });
    renderRoute(URL);
    expect(await screen.findByRole("button", { name: /다시 시도/ }, { timeout: 3000 })).toBeInTheDocument();
  });
});

describe("수강생 출결 상세 도우미", () => {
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

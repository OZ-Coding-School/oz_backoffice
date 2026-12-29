import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl, errorBody } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import {
  calendarWeeks,
  historyContent,
  monthOf,
  shiftDay,
  shiftMonth,
  vacationRange,
  vacationShortRange,
} from "./student";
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
      vacation: false,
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
      upcoming_vacation: null,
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
      vacation_days: 0,
    },
    viewer,
  };
}

const DAY: StudentDay = {
  date: "2026-12-17",
  class_day: true,
  no_class_reason: null,
  holiday_name: null,
  vacation: null,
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
      returned_by: "ZEP_REENTRY",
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
    occurred_at: "2026-12-17T05:21:00Z",
    message_text: null,
    warning_order: null,
    check: "WARNING_DECISION",
    deliveries: [],
    interval: {
      id: "b1",
      kind: "ZEP_EXIT",
      started_at: "2026-12-17T05:00:00Z",
      ended_at: "2026-12-17T05:30:00Z",
      end_reason: "RETURNED",
      returned_by: "ZEP_REENTRY",
      minutes: 30,
      overflow_minutes: 0,
      over_limit_at: "2026-12-17T05:21:00Z",
      warning_decision: "PENDING",
    },
    ...extra,
  };
}

const H3 = "0193d5c0-0000-7000-8000-0000000000a3";

/** 1일 휴식 제한 초과: Slack 전송 완료(저장된 메시지) · DM 전송 실패(본문 있음) */
const DAILY = history({
  id: H3,
  type: "DAILY_BREAK_OVER",
  check: null,
  occurred_at: "2026-12-17T07:42:00Z",
  interval: null,
  deliveries: [
    {
      kind: "HISTORY_ALERT",
      notice: "DAILY_BREAK_OVER",
      status: "SENT",
      sent_at: "2026-12-17T07:42:10Z",
      slack: {
        text: "1일 휴식 제한 초과 알림",
        blocks: [{ type: "section", text: { type: "mrkdwn", text: "*1일 휴식 제한 초과 알림*  <@U1>" } }],
        color: "#f59e0b",
        mention_names: { U1: "김조교" },
      },
      dm_content: null,
    },
    {
      kind: "STUDENT_DM",
      notice: "DAILY_BREAK_OVER",
      status: "FAILED",
      sent_at: null,
      slack: null,
      dm_content: "**[1일 휴식 제한 초과 안내]**\n이도윤 님, 오늘 휴식 시간을 모두 썼어요.",
    },
  ],
});

const HISTORIES: History[] = [
  history({
    id: H2,
    type: "ZEP_ENTERED",
    check: null,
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
  histories = HISTORIES,
}: {
  viewer?: StudentMonth["viewer"];
  failMonth?: boolean;
  today?: string;
  day?: StudentDay;
  histories?: History[];
} = {}) {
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
        items: [...histories].reverse(),
        next_cursor: null,
      }),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/histories/{history_id}"), ({ params }) => {
      const h = histories.find((x) => x.id === params.history_id)!;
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
    expect(rows[1]).toHaveTextContent("ZEP 입실 완료");
    expect(rows[2]).toHaveTextContent("1회 휴식 제한 초과");
    expect(rows[2]).toHaveTextContent("경고 결정 대기");
  });

  it("확인 필요만 보고 휴식 기록 탭을 본다", async () => {
    mockApi();
    const user = userEvent.setup();
    renderRoute(URL);
    const day = await screen.findByRole("region", { name: "고른 날" });
    expect(await within(day).findAllByRole("row")).toHaveLength(3);

    await user.click(within(day).getByRole("radio", { name: "확인 필요" }));
    await waitFor(() => expect(within(day).getAllByRole("row")).toHaveLength(2));
    expect(within(day).queryByText("ZEP 입실 완료")).not.toBeInTheDocument();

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

  it("히스토리 표: 유형·내용·알림·확인 필요, 1회 초과 행은 경고 결정 패널 (F172)", async () => {
    mockApi({ histories: [...HISTORIES, DAILY] });
    const user = userEvent.setup();
    renderRoute(URL);
    const day = await screen.findByRole("region", { name: "고른 날" });
    const rows = await within(day).findAllByRole("row");
    expect(rows).toHaveLength(4);
    expect(rows[2]).toHaveTextContent("결정 대기 · 이번 달 경고 2회");
    expect(rows[3]).toHaveTextContent("하루 휴식 80분 넘음 · 이때부터 훈련 불참");
    expect(rows[3]).toHaveTextContent("Slack 전송 완료");
    expect(rows[3]).toHaveTextContent("DM 전송 실패");

    await user.click(within(day).getByRole("button", { name: "1회 휴식 제한 초과 14:21 열기" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("경고 결정");
  });

  it("히스토리 패널: 히스토리 정보와 보낸 알림을 Slack·Discord 메시지 모양으로 보여 준다 (T96)", async () => {
    mockApi({ histories: [...HISTORIES, DAILY] });
    renderRoute(`${URL}&history=${H3}`);
    const panel = await screen.findByRole("dialog");
    expect(await within(panel).findByText("하루 휴식 누계가 80분을 넘은 때")).toBeInTheDocument();
    const slack = within(panel).getByRole("article", { name: "Slack 1일 휴식 초과" });
    expect(within(slack).getByText("전송 완료")).toBeInTheDocument();
    expect(within(slack).getByText("@김조교")).toBeInTheDocument();
    const dm = within(panel).getByRole("article", { name: "DM 1일 휴식 초과" });
    expect(within(dm).getByText("전송 실패")).toBeInTheDocument();
    expect(within(dm).getByText("[1일 휴식 제한 초과 안내]")).toBeInTheDocument();
    expect(within(dm).getByText(/수강생의 Discord 연결을 확인해 주세요/)).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "처리하기" })).not.toBeInTheDocument();
  });

  it("승인된 휴가: 달력 칩·휴가 사용·자동 감시 제외·일자 요약 안내 (V18)", async () => {
    const period = { request_id: "v1", start_date: "2026-12-17", end_date: "2026-12-18", days: 2 };
    mockApi({
      day: {
        ...DAY,
        vacation: { ...period, reason: "병원 진료", decided_at: "2026-12-15T05:20:00Z", decided_by_name: "김매니저" },
      },
      histories: [],
    });
    const body = month();
    server.use(
      http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}"), () =>
        HttpResponse.json({
          ...body,
          student: { ...body.student, upcoming_vacation: period },
          days: body.days.map((d) =>
            d.date === "2026-12-17" || d.date === "2026-12-18" ? { ...d, vacation: true } : d,
          ),
          summary: { ...body.summary, vacation_days: 2 },
        }),
      ),
    );
    renderRoute(URL);

    const info = await screen.findByRole("region", { name: "수강생 정보" });
    expect(info).toHaveTextContent("없음 · 휴가 12/17~12/18 자동 감시 제외");
    const calendar = screen.getByRole("region", { name: "달력" });
    expect(within(within(calendar).getByRole("link", { name: "12월 18일" })).getByText("휴가")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "이달 요약" })).toHaveTextContent("휴가 사용2일");

    const banner = await screen.findByRole("region", { name: "승인된 휴가" });
    expect(banner).toHaveTextContent("감시 제외");
    expect(banner).toHaveTextContent("기간12/17(목) ~ 12/18(금) · 2일");
    expect(banner).toHaveTextContent("사유병원 진료");
    expect(banner).toHaveTextContent("승인12/15(화) 14:20 · 김매니저");
    const day = screen.getByRole("region", { name: "고른 날" });
    expect(day).toHaveTextContent("휴가 · ZEP 기록을 판정하지 않음");
    expect(day).toHaveTextContent("감시 제외라 계산하지 않음");
    expect(await within(day).findByText("이날은 휴가로 감시 제외라 히스토리가 없어요.")).toBeInTheDocument();
  });

  it("불러오지 못하면 다시 시도를 보여 준다", async () => {
    mockApi({ failMonth: true });
    renderRoute(URL);
    expect(await screen.findByRole("button", { name: /다시 시도/ }, { timeout: 3000 })).toBeInTheDocument();
  });
});

describe("수강생 출결 상세 도우미", () => {
  it("휴가 기간 문구", () => {
    const one = { request_id: "v", start_date: "2026-12-22", end_date: "2026-12-22", days: 1 };
    expect(vacationShortRange(one)).toBe("12/22");
    expect(vacationRange(one)).toBe("12/22(화) · 1일");
    const two = { ...one, end_date: "2026-12-23", days: 2 };
    expect(vacationShortRange(two)).toBe("12/22~12/23");
    expect(vacationRange(two)).toBe("12/22(화) ~ 12/23(수) · 2일");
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

describe("히스토리 내용 문구 (F172 피드백)", () => {
  const base: History = {
    id: "h",
    student_id: "s",
    student_name: "이도윤",
    attend_date: "2026-12-17",
    type: "BREAK_START",
    occurred_at: "2026-12-17T05:00:00Z",
    message_text: null,
    warning_order: null,
    check: null,
    deliveries: [],
    interval: {
      id: "b1",
      kind: "ZEP_EXIT",
      started_at: "2026-12-17T05:00:00Z",
      ended_at: "2026-12-17T05:30:00Z",
      end_reason: "RETURNED",
      returned_by: "ZEP_REENTRY",
      minutes: 30,
      overflow_minutes: 0,
      over_limit_at: null,
      warning_decision: null,
    },
  };
  const iv = base.interval!;

  it("휴식 시작·종료는 원인으로 인한 문구", () => {
    expect(historyContent(base).main).toBe("ZEP 중도퇴실로 인한 휴식 시작");
    expect(historyContent({ ...base, interval: { ...iv, kind: "CAMERA_OFF" } }).main).toBe(
      "ZEP 카메라 꺼짐으로 인한 휴식 시작",
    );
    expect(historyContent({ ...base, type: "BREAK_END" })).toEqual({
      main: "ZEP 재입실로 인한 휴식 종료",
      rest: "30분",
    });
    expect(
      historyContent({
        ...base,
        type: "BREAK_END",
        interval: { ...iv, returned_by: "CAMERA_ON", overflow_minutes: 5 },
      }),
    ).toEqual({ main: "ZEP 카메라 켜짐으로 인한 휴식 종료", rest: "30분 · 불참 5분" });
    expect(
      historyContent({
        ...base,
        type: "BREAK_END",
        interval: { ...iv, returned_by: null, end_reason: "CLASS_END" },
      }).main,
    ).toBe("수업 종료로 인한 휴식 종료");
  });

  it("ZEP·HRD 문구는 앞말 없이 한 덩어리 (F172 피드백)", () => {
    expect(historyContent({ ...base, type: "ZEP_ENTERED", interval: null }).main).toBe("오늘 ZEP 최초 입실");
    expect(historyContent({ ...base, type: "READY", interval: null }).main).toBe(
      "오늘 ZEP 최초 입실 후 카메라 켜기 완료",
    );
    expect(
      historyContent({ ...base, type: "HRD_ENTERED", occurred_at: "2026-12-17T00:56:00Z", interval: null }),
    ).toEqual({
      main: "HRD-Net 입실 09:56",
      rest: null,
    });
  });
});

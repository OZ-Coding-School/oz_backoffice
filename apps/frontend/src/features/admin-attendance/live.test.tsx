import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl, errorBody } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { AttendanceLive, LiveStudent } from "./api";
import { TodayCard } from "./components/today-card";
import { hrdDetail, statusDetail } from "./live";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });

const ACCESS: StaffAccess = {
  is_super_admin: false,
  position: null,
  permissions: [{ code: "attendance.monitor.read", is_global: true, bootcamp_ids: [], cohort_ids: [] }],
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

const NOTES = {
  month_break_warnings: 0,
  pending_checks: 0,
  outing_target: false,
  absence_target: false,
  no_checkout: false,
  nickname_missing: false,
  duplicate_name: false,
  discord_missing: false,
  hrd_unlinked: false,
};

function student(name: string, extra: Partial<LiveStudent> = {}): LiveStudent {
  return {
    student_id: name,
    name,
    zep_nickname: `pd_08_${name}`,
    hrd_status: "ENTERED",
    zep_status: "ATTENDING",
    zep_status_since: "2026-12-18T01:01:00Z",
    zep_online: true,
    zep_changed_at: "2026-12-18T01:01:00Z",
    camera_on: true,
    camera_changed_at: "2026-12-18T01:01:00Z",
    hrd_entry_time: "09:52",
    hrd_exit_time: null,
    zep_entered_at: "2026-12-18T00:58:00Z",
    ready_at: "2026-12-18T01:01:00Z",
    break_minutes: 12,
    break_limit_minutes: 80,
    break_since: null,
    non_participation_minutes: 0,
    needs_check: false,
    notes: NOTES,
    paused_from: null,
    paused_until: null,
    pause_reason: null,
    vacation: false,
    ...extra,
  };
}

const LIVE: AttendanceLive = {
  today: {
    date: "2026-12-18",
    now: "2026-12-18T05:32:00Z",
    monitoring_day: true,
    no_class_reason: null,
    phase: "CLASS",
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
    last_zep_event_at: "2026-12-18T05:32:00Z",
    hrd_fetched_at: "2026-12-18T05:30:00Z",
    previous_class_day: "2026-12-17",
  },
  warnings: [
    { code: "zep_log_channel_missing", message: "ZEP 로그 Slack 채널이 정해지지 않았어요." },
    { code: "staff_slack_missing", message: "알림 담당 1명의 Slack 멤버 ID가 없어요." },
  ],
  summary: {
    total: 3,
    monitored: 3,
    ready: 2,
    on_break_camera: 1,
    on_break_zep: 0,
    absent: 1,
    hrd_entered: 2,
    hrd_exited: 0,
    pending_today: 2,
    pending_past: 1,
    outing_target: 1,
    absence_target: 0,
    no_checkout: 0,
    needs_check: 1,
  },
  students: [
    student("김하늘"),
    student("이도윤", {
      zep_status: "ON_BREAK",
      zep_status_since: "2026-12-18T05:20:00Z",
      camera_on: false,
      camera_changed_at: "2026-12-18T05:20:00Z",
      break_minutes: 92,
      non_participation_minutes: 12,
      needs_check: true,
      notes: { ...NOTES, month_break_warnings: 2, pending_checks: 3, outing_target: true },
    }),
    student("최유나", {
      zep_nickname: null,
      hrd_status: "NOT_ENTERED",
      zep_status: "NOT_ENTERED",
      zep_status_since: null,
      zep_online: null,
      zep_changed_at: null,
      camera_on: null,
      camera_changed_at: null,
      hrd_entry_time: null,
      zep_entered_at: null,
      ready_at: null,
      break_minutes: 0,
      notes: { ...NOTES, nickname_missing: true, discord_missing: true },
    }),
  ],
};

function mockApi(live: AttendanceLive = LIVE, fail = false) {
  let calls = 0;
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(ACCESS)),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/live"), () => {
      calls += 1;
      return fail ? HttpResponse.json(errorBody("internal_error"), { status: 500 }) : HttpResponse.json(live);
    }),
  );
  return () => calls;
}

beforeEach(() => {
  resetAuth();
  mockSignedIn(ADMIN);
});

describe("출결 > 실시간 현황 (FA-3)", () => {
  it("연동 경고·오늘 일정·요약·수강생 상태를 보여 준다", async () => {
    mockApi();
    renderRoute("/admin/attendance/status?cohort=c8");

    expect(await screen.findByRole("heading", { name: "실시간 현황" })).toBeInTheDocument();
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("출결 연동 설정 2개가 빠져 있어요");
    expect(alert).toHaveTextContent(
      "ZEP 로그 Slack 채널이 정해지지 않았어요 · 알림 담당 1명의 Slack 멤버 ID가 없어요.",
    );
    expect(within(alert).getByRole("link", { name: "출결 설정 열기" })).toHaveAttribute(
      "href",
      "/admin/attendance/settings?cohort=c8",
    );

    const today = screen.getByRole("region", { name: "오늘 일정" });
    expect(within(today).getByText("지금 수업 중")).toBeInTheDocument();
    expect(within(today).getByText("14:32 · 종료까지 4시간 18분")).toBeInTheDocument();
    const marks = within(today).getByRole("list", { name: "오늘 기준 시각" });
    expect(marks).toHaveTextContent("정상 입실 마감 10:10");
    expect(marks).not.toHaveTextContent("ZEP 점검"); // 표지에서 뺐다 (FR-2b 피드백)
    expect(marks).toHaveTextContent("퇴실 시작 18:40");
    expect(marks).not.toHaveTextContent("퇴실 마감"); // 그날 끝까지 퇴실 QR 정상 (T80)

    const summary = screen.getByRole("region", { name: "요약" });
    expect(summary).toHaveTextContent("카메라 OFF 1 · ZEP 퇴장 0");
    expect(summary).toHaveTextContent("정상 입실 마감 10:10 지남");
    expect(summary).toHaveTextContent("14:30 조회 · 퇴실 0");
    expect(summary).toHaveTextContent("경고 3 · 외출 1 · 결석 0 · 미퇴실 0");

    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent("휴식중");
    expect(rows[1]).toHaveTextContent("14:20부터 · 12분째");
    expect(rows[1]).toHaveTextContent("휴식 경고 2회");
    expect(rows[1]).toHaveTextContent("경고 결정 대기");
    expect(rows[1]).toHaveTextContent("외출 처리 대상");
    expect(rows[1]).toHaveTextContent("92 / 80분");
    expect(rows[1]).toHaveTextContent("불참 12분");
    expect(rows[0]).toHaveTextContent("정상 입실");
    expect(rows[0]).toHaveTextContent("09:52 입실");
    expect(rows[0]).toHaveTextContent("수강중");
    expect(rows[0]).not.toHaveTextContent("불참");
    expect(rows[2]).toHaveTextContent("미입실");
    expect(rows[2]).toHaveTextContent("ZEP 닉네임 확인 필요");
    expect(rows[2]).toHaveTextContent("Discord ID 확인 필요");
    expect(within(rows[2]!).getAllByText("미확인")).toHaveLength(4);
    expect(within(rows[0]!).getByRole("link", { name: "김하늘" })).toHaveAttribute(
      "href",
      `/admin/attendance/students/${encodeURIComponent("김하늘")}?cohort=c8`,
    );
    expect(screen.getByRole("link", { name: /실시간 현황/ })).toBeInTheDocument();
  });

  it("확인 필요 탭과 검색으로 거른다", async () => {
    mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/status?cohort=c8");

    await user.click(await screen.findByRole("link", { name: "확인 필요 1" }));
    await waitFor(() => expect(screen.getAllByRole("row")).toHaveLength(2));
    expect(screen.getByText("3명 중 1명 표시")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "전체 3" }));
    await user.type(screen.getByRole("textbox", { name: "수강생 검색" }), "pd_08_김");
    await waitFor(() => expect(screen.getAllByRole("row")).toHaveLength(2));
    expect(screen.getByText("김하늘")).toBeInTheDocument();
  });

  it("경고가 없으면 띠를 숨기고 수업 없는 날은 까닭을 보여 준다", async () => {
    mockApi({
      ...LIVE,
      warnings: [],
      today: { ...LIVE.today, monitoring_day: false, no_class_reason: "public_holiday", phase: "NO_CLASS" },
    });
    renderRoute("/admin/attendance/status?cohort=c8");
    expect(await screen.findByText("공휴일이에요")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByText("수업 없는 날")).toBeInTheDocument();
  });

  it("불러오지 못하면 다시 시도를 보여 준다", async () => {
    const calls = mockApi(LIVE, true);
    renderRoute("/admin/attendance/status?cohort=c8");
    expect(await screen.findByRole("button", { name: /다시 시도/ }, { timeout: 3000 })).toBeInTheDocument();
    expect(calls()).toBeGreaterThan(0);
  });

  it("상태 아래 줄", () => {
    expect(
      statusDetail(
        student("a", {
          zep_status: "PAUSED",
          paused_from: "2026-12-16",
          paused_until: "2026-12-19",
          pause_reason: "병가",
        }),
        LIVE.today.now,
      ),
    ).toBe("12/16~12/19 · 병가");
    // 승인된 휴가 날 자동 감시 제외는 기간 없이 '휴가' (V18)
    const vacation = student("v", { hrd_status: "PAUSED", zep_status: "PAUSED", vacation: true });
    expect(statusDetail(vacation, LIVE.today.now)).toBe("휴가");
    expect(hrdDetail(vacation)).toBe("휴가");
    expect(
      statusDetail(student("b", { zep_status: "LEFT", zep_status_since: "2026-12-18T04:40:00Z" }), LIVE.today.now),
    ).toBe("13:40부터");
    expect(
      statusDetail(
        student("c", { zep_status: "NOT_ENTERED", zep_status_since: null, zep_entered_at: null }),
        LIVE.today.now,
      ),
    ).toBe("오늘 접속 없음");
    expect(hrdDetail(student("d", { hrd_status: "UNKNOWN", notes: { ...NOTES, hrd_unlinked: true } }))).toBe(
      "HRD 미연결",
    );
    expect(hrdDetail(student("e", { hrd_status: "EARLY_LEAVE", hrd_exit_time: "13:38" }))).toBe("13:38 퇴실");
    expect(hrdDetail(student("f", { hrd_status: "ABSENT", hrd_entry_time: null }))).toBe("입실 없음");
  });
});

describe("오늘 일정 막대", () => {
  it("수업은 종료 시각까지 이어지고 그 뒤는 수업 종료, 정상 퇴실 시작은 표지로만 보여 준다", () => {
    render(<TodayCard today={LIVE.today} />);
    expect(screen.getAllByText("수업")).toHaveLength(2);
    expect(screen.getByText("수업 종료")).toBeInTheDocument();
    expect(screen.queryByText("퇴실")).not.toBeInTheDocument();
    expect(screen.getByRole("list", { name: "오늘 기준 시각" })).toHaveTextContent("퇴실 시작 18:40");
  });
});

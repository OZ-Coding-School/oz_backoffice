import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess, StaffCohort } from "@/features/staff/api";
import { cohortIdOf, cohortSwitchPath } from "@/features/staff/current-cohort";
import { apiUrl, errorBody } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { AttendanceSettings, DayGuide, NoticePreviews } from "./api";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });

const COHORTS: StaffCohort[] = [
  {
    id: "c8",
    bootcamp_id: "b1",
    bootcamp_name: "프로덕트 디자인",
    cohort_number: 8,
    start_date: "2026-11-01",
    end_date: "2027-04-30",
    status: "ONGOING",
  },
];

const GUIDE: DayGuide = {
  entry_deadline_time: "10:10",
  qr_check_time: "10:05",
  zep_check_time: "10:11",
  late_entry_from_time: "10:11",
  late_cutoff_time: "14:55",
  normal_checkout_from_time: "18:40",
  break_until_time: "18:50",
  end_summary_time: "18:51",
  no_checkout_share_time: "09:00",
  training_minutes: 470,
  daily_break_limit_minutes: 80,
};

const SETTINGS: AttendanceSettings = {
  cohort_id: "c8",
  bootcamp_id: "b1",
  configured: true,
  revision: 3,
  updated_at: "2026-12-16T05:10:00Z",
  slack_alerts_enabled: true,
  student_dm_enabled: false,
  slack_alert_kinds_off: [],
  dm_kinds_off: [],
  zep_log_channel_id: "CZEP",
  bootcamp_slack_channel_id: "CALERT",
  class_days: [1, 2, 3, 4, 5],
  entry_time: "10:00",
  exit_time: "18:50",
  lunch_start_time: "11:50",
  lunch_end_time: "12:50",
  closed_days: ["2026-12-24"],
  break_limit_minutes: 20,
  alert_staff: {
    assistants: [{ employee_id: "e1", name: "이조교", slack_member_id: null }],
    managers: [{ employee_id: "e2", name: "박매니저", slack_member_id: "U2" }],
  },
  day_guide: GUIDE,
  channel_suggestions: { zep_log: "pd-8기-zep-monitoring", bootcamp_alert: "pd-출결알림" },
};

const PREVIEWS: NoticePreviews = {
  slack: [
    {
      kind: "BREAK_OVER_LIMIT",
      label: "1회 휴식 제한 초과",
      text: "1회 휴식 제한 초과 알림",
      color: "#E8912D",
      blocks: [
        {
          type: "section",
          text: { type: "mrkdwn", text: "⚠️ *1회 휴식 제한 초과 알림*  <@U2>\n• 대상: 프로덕트 디자인 8기 김오즈" },
        },
        {
          type: "actions",
          elements: [
            { type: "button", text: { type: "plain_text", text: "제재 없음" } },
            { type: "button", text: { type: "plain_text", text: "경고 처리" }, style: "danger" },
            { type: "button", text: { type: "plain_text", text: "상세 보기 ↗" }, style: "primary", url: "http://x" },
          ],
        },
      ],
    },
    {
      kind: "VACATION_REQUESTED",
      label: "휴가 신청",
      text: "휴가 신청 | 프로덕트 디자인 8기 김오즈",
      color: "#E8912D",
      blocks: [
        {
          type: "section",
          text: {
            type: "mrkdwn",
            text: "🌴 *휴가 신청*  <@U2>\n*프로덕트 디자인 8기 김오즈*\n• 휴가 신청일: 1/5(화) ~ 1/6(수) · 2일",
          },
        },
      ],
    },
  ],
  dm: [
    { kind: "BREAK_REMAINING", label: "잔여 휴식 안내", content: "## [오즈코딩스쿨 잔여 휴식시간 안내]\n\n김오즈 님," },
    {
      kind: "VACATION_APPROVED",
      label: "휴가 승인",
      content: "## [오즈코딩스쿨 휴가 승인 안내]\n김오즈 님, 휴가 신청이 승인되었습니다.",
    },
  ],
  mention_names: { U2: "박매니저" },
};

function access(codes: string[], scope: "global" | "cohort" = "global"): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({
      code,
      is_global: scope === "global",
      bootcamp_ids: [],
      cohort_ids: scope === "cohort" ? ["c8"] : [],
    })),
    cohorts: COHORTS,
  };
}
const MANAGER = access(["attendance.settings.read", "attendance.settings.manage", "attendance.roster.manage"]);

function mockApi(opts: { settings?: AttendanceSettings; access?: StaffAccess; putError?: string } = {}) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  let current = opts.settings ?? SETTINGS;
  server.use(
    http.get(apiUrl("/api/v1/mentoring/holidays"), () => HttpResponse.json({ items: [] })),
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(opts.access ?? MANAGER)),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/settings"), () => HttpResponse.json(current)),
    http.put(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/settings"), async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      calls.push({ method: "PUT", path: "settings", body });
      if (opts.putError) return HttpResponse.json(errorBody(opts.putError), { status: 409 });
      current = { ...current, ...body, revision: current.revision + 1 } as AttendanceSettings;
      return HttpResponse.json(current);
    }),
    http.post(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/settings/preview"), async ({ request }) => {
      const body = (await request.json()) as { entry_time: string };
      calls.push({ method: "POST", path: "preview", body });
      if (body.entry_time === "19:00")
        return HttpResponse.json(errorBody("invalid_attendance_settings"), { status: 422 });
      return HttpResponse.json({ ...GUIDE, daily_break_limit_minutes: 90 });
    }),
    http.post(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/setup-check"), () =>
      HttpResponse.json({
        ok: false,
        checks: [
          { key: "slack", label: "Slack 봇 연결", state: "ok", detail: "연결됨" },
          { key: "alert_staff", label: "알림 담당 Slack ID", state: "error", detail: "이조교의 Slack ID가 없어요" },
        ],
      }),
    ),
    http.get(apiUrl("/api/v1/admin/attendance/slack/channels"), () =>
      HttpResponse.json({
        items: [
          { id: "CZEP", name: "pd-8기-zep-monitoring", is_private: true, is_member: true },
          { id: "CALERT", name: "pd-출결알림", is_private: true, is_member: true },
          { id: "CNEW", name: "pd-출결알림-새", is_private: false, is_member: true },
          { id: "COUT", name: "general", is_private: false, is_member: false },
        ],
      }),
    ),
    http.put(apiUrl("/api/v1/admin/bootcamps/{bootcamp_id}/attendance/slack-channel"), async ({ request }) => {
      const body = (await request.json()) as { slack_channel_id: string };
      calls.push({ method: "PUT", path: "bootcamp", body });
      current = { ...current, bootcamp_slack_channel_id: body.slack_channel_id };
      return HttpResponse.json({ bootcamp_id: "b1", slack_channel_id: body.slack_channel_id });
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/changes"), () =>
      HttpResponse.json({
        items: [
          {
            id: "h1",
            kind: "update",
            actor_user_id: "u1",
            actor_name: "김관리",
            created_at: "2026-12-16T05:10:00Z",
            changes: [{ field: "break_limit_minutes", label: "1회 휴식 제한", before: "15분", after: "20분" }],
            before: {},
            after: {},
          },
        ],
        next_before: null,
      }),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/notice-previews"), () => HttpResponse.json(PREVIEWS)),
    http.post(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/slack/test"), async ({ request }) => {
      calls.push({ method: "POST", path: "slack-test", body: await request.json() });
      return HttpResponse.json({ sent: true, channel_id: "CALERT" });
    }),
    http.post(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/discord/test"), async ({ request }) => {
      calls.push({ method: "POST", path: "test-dm", body: await request.json() });
      return HttpResponse.json({ sent: false, content: "## [테스트] …" });
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/settings/copy-sources"), () =>
      HttpResponse.json({
        items: [
          {
            cohort_id: "c7",
            cohort_number: 7,
            start_date: "2026-05-01",
            end_date: "2026-10-31",
            saved_at: "2026-10-01T01:00:00Z",
          },
          { cohort_id: "c6", cohort_number: 6, start_date: "2025-11-01", end_date: "2026-04-30", saved_at: null },
        ],
      }),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/settings/copy"), ({ request }) => {
      calls.push({ method: "GET", path: "copy", body: new URL(request.url).searchParams.get("from") });
      return HttpResponse.json({
        source_cohort_id: "c6",
        slack_alerts_enabled: true,
        student_dm_enabled: true,
        slack_alert_kinds_off: ["END_SUMMARY"],
        dm_kinds_off: ["BREAK_REMAINING", "VACATION_REJECTED"],
        class_days: [1, 2, 3, 4, 5, 6],
        entry_time: "09:00",
        exit_time: "18:00",
        lunch_start_time: "12:00",
        lunch_end_time: "13:00",
        break_limit_minutes: 15,
      });
    }),
  );
  return calls;
}

beforeEach(() => {
  resetAuth();
  mockSignedIn(ADMIN);
  try {
    localStorage.clear();
  } catch {
    // 저장소가 없어도 테스트는 이어 간다
  }
});

describe("출결 > 출결 설정 (FA-1)", () => {
  it("저장된 설정·하루 흐름·준비 상태·알림 담당을 보여 준다", async () => {
    mockApi();
    renderRoute("/admin/attendance/settings?cohort=c8");

    expect(await screen.findByRole("heading", { name: "출결 설정" }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "수업 시작" })).toHaveValue("10:00");
    expect(screen.getByRole("button", { name: "월" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "토" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByLabelText("1일 휴식 제한")).toHaveTextContent("80분");

    const flow = screen.getByRole("list", { name: "기준 시각" });
    expect(within(flow).getByText("14:55")).toBeInTheDocument();
    expect(within(flow).getByText("10:10")).toBeInTheDocument();
    // 전날 미퇴실 공유가 맨 위 (T91 ⑥)
    expect(within(flow).getAllByRole("listitem")[0]).toHaveTextContent("09:00전날 미퇴실 공유");
    expect(within(flow).getByText("종료 요약")).toBeInTheDocument();

    expect(await screen.findByText("1건 확인 필요")).toBeInTheDocument();
    expect(screen.getByLabelText("Slack ID 없음")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "휴강일" })).toHaveTextContent("12월 24일");
    // 메뉴: 출결 모듈의 출결 설정
    expect(screen.getAllByRole("link", { name: /출결 설정/ }).length).toBeGreaterThan(0);
  });

  it("시각을 고치면 서버 미리 계산으로 하루 흐름이 바뀌고 저장은 revision과 함께 보낸다", async () => {
    const calls = mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/settings?cohort=c8");

    const entry = await screen.findByRole("textbox", { name: "수업 시작" }, { timeout: 5000 });
    await user.clear(entry);
    await user.type(entry, "09:00");
    await waitFor(() => expect(screen.getByLabelText("1일 휴식 제한")).toHaveTextContent("90분"));
    expect(calls.some((c) => c.path === "preview")).toBe(true);

    await user.click(screen.getByRole("radio", { name: "30분" }));
    await user.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(calls.some((c) => c.path === "settings")).toBe(true));
    expect(calls.find((c) => c.path === "settings")?.body).toMatchObject({
      entry_time: "09:00",
      break_limit_minutes: 30,
      revision: 3,
    });
    expect(await screen.findByText("출결 설정을 저장했어요")).toBeInTheDocument();
  });

  it("미리 계산이 시각 오류(422)면 수업 시간 줄에 안내한다", async () => {
    mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/settings?cohort=c8");

    const entry = await screen.findByRole("textbox", { name: "수업 시작" }, { timeout: 5000 });
    await user.clear(entry);
    await user.type(entry, "19:00");
    expect(await screen.findByText(/시각|설정/, { selector: ".text-destructive-text" })).toBeInTheDocument();
  });

  it("다른 사람이 먼저 저장했으면(409) 위에 알린다", async () => {
    mockApi({ putError: "attendance_settings_conflict" });
    const user = userEvent.setup();
    renderRoute("/admin/attendance/settings?cohort=c8");

    await user.click(await screen.findByRole("button", { name: "토" }));
    await user.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("과정 알림 채널은 봇이 들어간 채널에서 고르고, 확인 뒤 과정에 저장한다", async () => {
    const calls = mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/settings?cohort=c8");

    await user.click(await screen.findByRole("button", { name: /과정 알림 채널/ }));
    const listbox = await screen.findByRole("listbox");
    expect(within(listbox).queryByText("general")).not.toBeInTheDocument();
    expect(within(listbox).getByText("추천")).toBeInTheDocument();
    await user.click(within(listbox).getByRole("option", { name: /pd-출결알림-새/ }));

    await user.click(screen.getByRole("button", { name: "저장" }));
    const dialog = await screen.findByRole("dialog", { name: "과정 알림 채널을 바꿀까요?" });
    await user.click(within(dialog).getByRole("button", { name: "바꾸고 저장" }));
    await waitFor(() => expect(calls.find((c) => c.path === "bootcamp")?.body).toEqual({ slack_channel_id: "CNEW" }));
    // 기수 설정은 바뀐 것이 없어 보내지 않는다
    expect(calls.some((c) => c.path === "settings")).toBe(false);
  });

  it("조회 권한만 있으면 고칠 수 없고 저장 막대·복사가 없다", async () => {
    mockApi({ access: access(["attendance.settings.read"]) });
    renderRoute("/admin/attendance/settings?cohort=c8");

    expect(await screen.findByRole("textbox", { name: "수업 시작" }, { timeout: 5000 })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "저장" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "이전 기수에서 복사" })).not.toBeInTheDocument();
  });

  it("기수 범위 권한이면 과정 알림 채널은 바꿀 수 없다", async () => {
    mockApi({
      access: access(["attendance.settings.read", "attendance.settings.manage"], "cohort"),
    });
    renderRoute("/admin/attendance/settings?cohort=c8");

    expect(await screen.findByRole("button", { name: /과정 알림 채널/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /ZEP 로그 채널/ })).toBeEnabled();
  });

  it("세부 알림 설정을 펼쳐 종류를 끄면 요약이 바뀌고 저장에 꺼 둔 종류를 보낸다", async () => {
    const calls = mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/settings?cohort=c8");

    const [slackMore, dmMore] = await screen.findAllByRole("button", { name: /세부 알림 설정/ }, { timeout: 5000 });
    expect(slackMore).toHaveTextContent("8종 모두 켬");
    await user.click(dmMore!);
    expect(screen.getByRole("list", { name: "수강생 Discord DM 입실 점검" })).toHaveTextContent(
      "10:05 · 입실 QR이 없을 때",
    );
    // DM 전체 스위치가 꺼져 있으면 안내한다
    expect(screen.getByText("전체 스위치가 꺼져 있어 아래 종류도 보내지 않아요.")).toBeInTheDocument();
    await user.click(screen.getByRole("switch", { name: "잔여 휴식 안내" }));
    expect(dmMore).toHaveTextContent("15종 중 14종 켬 · 잔여 휴식 안내 꺼짐");
    // 휴가 묶음 (V16)
    expect(screen.getByRole("list", { name: "수강생 Discord DM 휴가" })).toHaveTextContent(
      "운영진이 휴가를 직접 취소할 때 · 취소 사유",
    );
    await user.click(screen.getByRole("switch", { name: "휴가 반려" }));
    expect(dmMore).toHaveTextContent("15종 중 13종 켬 · 잔여 휴식 안내, 휴가 반려 꺼짐");

    await user.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(calls.some((c) => c.path === "settings")).toBe(true));
    expect(calls.find((c) => c.path === "settings")?.body).toMatchObject({
      dm_kinds_off: ["BREAK_REMAINING", "VACATION_REJECTED"],
      slack_alert_kinds_off: [],
    });
  });

  it("종류를 펼치면 실제 모양 미리보기와 시험 발송이 나온다", async () => {
    const calls = mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/settings?cohort=c8");

    const [slackMore, dmMore] = await screen.findAllByRole("button", { name: /세부 알림 설정/ }, { timeout: 5000 });
    await user.click(slackMore!);
    await user.click(screen.getByRole("button", { name: "1회 휴식 초과 미리보기 펼치기" }));
    const slack = await screen.findByRole("article", { name: "Slack 메시지 미리보기" });
    expect(within(slack).getByText("1회 휴식 제한 초과 알림")).toBeInTheDocument();
    expect(within(slack).getByText("@박매니저")).toBeInTheDocument();
    expect(within(slack).getByText("경고 처리")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "알림 채널로 시험 발송" }));
    expect(await screen.findByText("과정 알림 채널로 시험 발송했어요")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "slack-test")?.body).toEqual({ kind: "BREAK_OVER_LIMIT" });

    await user.click(dmMore!);
    await user.click(screen.getByRole("button", { name: "잔여 휴식 안내 미리보기 펼치기" }));
    expect(await screen.findByRole("article", { name: "디스코드 메시지 미리보기" })).toHaveTextContent(
      "잔여 휴식시간 안내",
    );
    await user.click(screen.getByRole("button", { name: "내 Discord로 시험 발송" }));
    expect(await screen.findByText("디스코드 발송이 꺼져 있어 보내지 않았어요")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "test-dm")?.body).toEqual({ kind: "BREAK_REMAINING" });
  });

  it("휴가 묶음도 미리보기와 시험 발송이 된다", async () => {
    const calls = mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/settings?cohort=c8");

    const [slackMore, dmMore] = await screen.findAllByRole("button", { name: /세부 알림 설정/ }, { timeout: 5000 });
    await user.click(slackMore!);
    expect(screen.getByRole("list", { name: "Slack 운영진 알림 휴가" })).toHaveTextContent(
      "조교 + 매니저 · 수강생이 휴가를 취소할 때 · HRD-Net 취소 안내",
    );
    await user.click(screen.getByRole("button", { name: "휴가 신청 미리보기 펼치기" }));
    const slack = await screen.findByRole("article", { name: "Slack 메시지 미리보기" });
    expect(within(slack).getByText("프로덕트 디자인 8기 김오즈")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "알림 채널로 시험 발송" }));
    await waitFor(() =>
      expect(calls.find((c) => c.path === "slack-test")?.body).toEqual({ kind: "VACATION_REQUESTED" }),
    );

    await user.click(dmMore!);
    await user.click(screen.getByRole("button", { name: "휴가 승인 미리보기 펼치기" }));
    expect(await screen.findByRole("article", { name: "디스코드 메시지 미리보기" })).toHaveTextContent(
      "휴가 신청이 승인되었습니다.",
    );
  });

  it("이전 기수에서 복사하면 폼에만 채우고 채널·휴강일은 그대로 둔다", async () => {
    const calls = mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/settings?cohort=c8");

    await user.click(await screen.findByRole("button", { name: "이전 기수에서 복사" }, { timeout: 5000 }));
    const dialog = await screen.findByRole("dialog", { name: "이전 기수에서 복사" });
    expect(await within(dialog).findByRole("radio", { name: /7기/ })).toHaveAttribute("aria-checked", "true");
    await user.click(within(dialog).getByRole("radio", { name: /6기/ }));
    await user.click(within(dialog).getByRole("button", { name: "불러오기" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(calls.find((c) => c.path === "copy")?.body).toBe("c6");
    expect(screen.getByRole("textbox", { name: "수업 시작" })).toHaveValue("09:00");
    expect(screen.getByRole("button", { name: "토" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("list", { name: "휴강일" })).toHaveTextContent("12월 24일");

    await user.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(calls.some((c) => c.path === "settings")).toBe(true));
    expect(calls.find((c) => c.path === "settings")?.body).toMatchObject({
      entry_time: "09:00",
      break_limit_minutes: 15,
      zep_log_channel_id: "CZEP",
      closed_days: ["2026-12-24"],
      slack_alert_kinds_off: ["END_SUMMARY"],
      dm_kinds_off: ["BREAK_REMAINING", "VACATION_REJECTED"],
    });
  });

  it("변경 이력은 패널로 연다", async () => {
    mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/settings?cohort=c8");

    await user.click(await screen.findByRole("button", { name: "보기" }));
    const panel = await screen.findByRole("dialog");
    expect(await within(panel).findByText("1회 휴식 제한")).toBeInTheDocument();
    expect(within(panel).getByText("20분")).toBeInTheDocument();
  });

  it("휴강일 칩을 빼면 저장할 변경이 생긴다", async () => {
    mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/settings?cohort=c8");

    await user.click(await screen.findByRole("button", { name: /12월 24일 .* 빼기/ }));
    expect(screen.getByText("휴강일이 없어요. 법정공휴일은 따로 넣지 않아도 돼요.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "저장" })).toBeEnabled();
  });

  it("기수 선택기는 출결 화면의 기수도 읽는다", () => {
    expect(cohortIdOf("/admin/attendance/settings", { cohort: "c8" })).toBe("c8");
    expect(cohortSwitchPath("/admin/attendance/settings")).toBe("/admin/attendance/settings");
    expect(cohortIdOf("/admin/mentoring/teams", { cohort: "c8" })).toBe("c8");
    expect(cohortIdOf("/admin/academy/students", { cohort: "c8" })).toBeNull();
  });
});

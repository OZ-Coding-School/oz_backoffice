import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { staffModules } from "@/features/staff/nav";
import { apiUrl, errorBody } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { IntegrationItem, IntegrationOverview } from "./api";
import { errorText } from "./labels";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: true });

const ACCESS: StaffAccess = { is_super_admin: true, position: null, permissions: [], cohorts: [] };

const DETAILS: IntegrationItem["details"] = {
  workspace_name: null,
  workspace_matches: null,
  bot_name: null,
  guild_count: null,
  checked_target: null,
  scopes: [],
  holiday_years: [],
};

function item(kind: IntegrationItem["kind"], patch: Partial<IntegrationItem> = {}): IntegrationItem {
  return {
    kind,
    state: "connected",
    error: null,
    details: DETAILS,
    env: { driver: null, missing: [] },
    last_success: null,
    last_failure: null,
    ...patch,
  };
}

const OVERVIEW: IntegrationOverview = {
  checked_at: "2026-12-17T09:10:00Z",
  items: [
    item("slack", {
      details: { ...DETAILS, workspace_name: "NEXTRUNNERS", workspace_matches: true, bot_name: "oz" },
      last_success: { at: "2026-12-17T09:09:00Z", detail: "ZEP 로그 받음 · 출결" },
    }),
    item("discord", { details: { ...DETAILS, bot_name: "OZ 봇", guild_count: 12 } }),
    item("hrd", {
      state: "error",
      error: "timeout",
      last_failure: { at: "2026-12-17T09:05:00Z", detail: "출결 조회 · 출결", error: "timeout" },
    }),
    item("google", {
      state: "error",
      error: "delegation_failed",
      details: {
        ...DETAILS,
        scopes: [
          { name: "mail", ok: true },
          { name: "drive", ok: false },
        ],
      },
      env: { driver: "gmail · google", missing: ["MEET_RECORDINGS_FOLDER_ID"] },
    }),
    item("airtable", { state: "test_mode", env: { driver: "console", missing: [] } }),
    item("data_go_kr", {
      details: {
        ...DETAILS,
        holiday_years: [
          { year: 2026, holiday_count: 15, synced_at: "2026-12-16T18:00:00Z" },
          { year: 2027, holiday_count: 16, synced_at: "2026-12-16T18:00:00Z" },
        ],
      },
    }),
  ],
};

function mockApi({ status = 200 } = {}) {
  let checks = 0;
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(ACCESS)),
    http.get(apiUrl("/api/v1/admin/integrations"), () =>
      status === 200 ? HttpResponse.json(OVERVIEW) : HttpResponse.json(errorBody("forbidden"), { status }),
    ),
    http.post(apiUrl("/api/v1/admin/integrations/check"), () => {
      checks += 1;
      return HttpResponse.json({
        ...OVERVIEW,
        checked_at: "2026-12-17T09:20:00Z",
        items: OVERVIEW.items.map((i) => (i.kind === "hrd" ? { ...i, state: "connected" as const, error: null } : i)),
      });
    }),
  );
  return { checks: () => checks };
}

describe("설정 > 외부 연결 (FA-2)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("카드 6개를 순서대로, 연결별 값·최근 성공/실패·환경 변수·기능", async () => {
    mockApi();
    await renderRoute("/admin/settings/integrations");
    const cards = await screen.findAllByRole("region", { name: /봇|HRD|Google|Airtable|공공/ });
    expect(cards.map((c) => c.getAttribute("aria-label"))).toEqual([
      "Slack 봇",
      "Discord 봇",
      "HRD-Net",
      "Google Workspace",
      "Airtable",
      "공공데이터포털",
    ]);
    expect(screen.getByText("6개 중 2개 확인 필요 · 점검 12월 17일 18:10")).toBeInTheDocument();

    const [slack, discord, hrd, google, airtable, holidays] = cards as [
      HTMLElement,
      HTMLElement,
      HTMLElement,
      HTMLElement,
      HTMLElement,
      HTMLElement,
    ];
    expect(slack).toHaveTextContent("정상");
    expect(slack).toHaveTextContent("워크스페이스NEXTRUNNERS 워크스페이스설정한 워크스페이스와 같아요");
    expect(slack).toHaveTextContent("최근 성공12월 17일 18:09ZEP 로그 받음 · 출결");
    expect(slack).toHaveTextContent("최근 실패없음");
    expect(slack).toHaveTextContent("환경 변수올바름");
    expect(within(slack).getByRole("list", { name: "출결 기능" })).toHaveTextContent("ZEP 로그 받기");
    expect(discord).toHaveTextContent("출결·디스코드 관리 공용 · 서버 12개");
    expect(discord).toHaveTextContent("봇OZ 봇");
    expect(within(discord).getByRole("list", { name: "디스코드 관리 기능" })).toHaveTextContent("예약 메시지");

    expect(hrd).toHaveTextContent("오류");
    expect(within(hrd).getByRole("alert")).toHaveTextContent("응답 없음 (timeout)");
    expect(hrd).toHaveTextContent("최근 실패12월 17일 18:05출결 조회 · 출결 · 응답 없음 (timeout)");

    expect(google).toHaveTextContent("위임 범위Drive 허용 안 됨확인한 범위: 메일·Drive");
    expect(google).toHaveTextContent("빠진 값 1개MEET_RECORDINGS_FOLDER_ID");
    expect(airtable).toHaveTextContent("시험 모드");
    expect(airtable).toHaveTextContent("console 드라이버라 실제로 호출하지 않아요");
    expect(holidays).toHaveTextContent("받은 해2026년 · 2027년공휴일 15일 · 16일");

    const menu = screen.getByRole("navigation", { name: "메뉴" });
    expect(within(menu).getByRole("link", { name: "외부 연결" })).toHaveAttribute("aria-current", "page");
  });

  it("[다시 점검]은 새로 점검한 결과로 바꾼다", async () => {
    const { checks } = mockApi();
    await renderRoute("/admin/settings/integrations");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "다시 점검" }));
    await waitFor(() => expect(checks()).toBe(1));
    expect(await screen.findByText("6개 중 1개 확인 필요 · 점검 12월 17일 18:20")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "HRD-Net" })).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("최고 관리자가 아니면 오류 상태 (서버 403)", async () => {
    mockApi({ status: 403 });
    await renderRoute("/admin/settings/integrations");
    expect(await screen.findByRole("alert")).toHaveTextContent("불러오지 못했어요");
  });
});

describe("외부 연결 메뉴·문구", () => {
  it("최고 관리자에게만 메뉴가 보인다", () => {
    const labels = (superAdmin: boolean) =>
      staffModules({ permissions: [], is_super_admin: superAdmin }).flatMap((m) => m.items.map((i) => i.label));
    expect(labels(true)).toContain("외부 연결");
    expect(labels(false)).not.toContain("외부 연결");
  });

  it("사유 코드를 화면 문구로", () => {
    expect(errorText("http_401")).toBe("인증 실패 (401)");
    expect(errorText("http_403")).toBe("권한 없음 (403)");
    expect(errorText("http_503")).toBe("서버 오류 (503)");
    expect(errorText("http_418")).toBe("HTTP 418");
    expect(errorText("course_not_found")).toBe("진행 중 기수의 회차가 HRD에 없음");
    expect(errorText("result_30")).toBe("API 오류 (resultCode 30)");
    expect(errorText("delegation_failed")).toBe("위임 권한 없음");
    expect(errorText("weird")).toBe("weird");
  });
});

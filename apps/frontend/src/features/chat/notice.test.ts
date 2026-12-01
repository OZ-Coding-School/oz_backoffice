import { noticeRows, noticeSide, noticeStatus } from "./notice";
import { makeNotice } from "./test-utils";

describe("채팅 안내 카드 도우미 (F112)", () => {
  it("카드 줄은 예약 데이터로: 신청은 주제·진행 시간·희망 일시(순위), 신청자는 멘토·운영진에게만 (A129)", () => {
    const requested = makeNotice();
    expect(noticeRows(requested, "STUDENT")).toEqual([
      { label: "주제", value: "포트폴리오 리뷰" },
      { label: "진행 시간", value: "1시간" },
      { label: "희망 일시", value: ["1순위 11/20(금) 14:00 ~ 15:00", "2순위 11/21(토) 14:00 ~ 15:00"] },
    ]);
    expect(noticeRows(requested, "MENTOR").at(-1)).toEqual({ label: "신청자", value: "가수강" });

    const session = { session_starts_at: "2026-11-20T05:00:00Z", session_ends_at: "2026-11-20T06:00:00Z" };
    expect(noticeRows(makeNotice({ type: "APPROVED", ...session }), "STUDENT")).toEqual([
      { label: "확정 일시", value: "11/20(금) 14:00 ~ 15:00" },
      { label: "주제", value: "포트폴리오 리뷰" },
    ]);
    expect(noticeRows(makeNotice({ type: "REJECTED", reject_reason: "일정 불가" }), "STUDENT")).toEqual([
      { label: "주제", value: "포트폴리오 리뷰" },
      { label: "반려 사유", value: "일정 불가" },
    ]);
    expect(
      noticeRows(makeNotice({ type: "COMPLETED", ...session, record_duration_minutes: 90 }), "STUDENT").at(-1),
    ).toEqual({ label: "진행 시간", value: "1시간 30분" });
    expect(noticeRows(makeNotice({ type: "CANCELED" }), "STUDENT")).toEqual([
      { label: "주제", value: "포트폴리오 리뷰" },
    ]);
  });

  it("지금 상태: 세션이 끝났으면 세션 결과, 아니면 예약 상태", () => {
    expect(noticeStatus({ request_status: "PENDING", session_status: null }).label).toBe("승인 대기");
    expect(noticeStatus({ request_status: "APPROVED", session_status: "SCHEDULED" }).label).toBe("확정");
    expect(noticeStatus({ request_status: "APPROVED", session_status: "COMPLETED" }).label).toBe("진행 완료");
    expect(noticeStatus({ request_status: "APPROVED", session_status: "NO_SHOW" }).label).toBe("노쇼");
    expect(noticeStatus({ request_status: "REJECTED", session_status: null }).label).toBe("반려");
    expect(noticeStatus({ request_status: "CANCELED", session_status: "CANCELED" }).label).toBe("취소");
  });

  it("카드 자리: 행동한 사람 쪽, 운영진·자동은 왼쪽, 운영진 열람은 멘토 오른쪽", () => {
    expect(noticeSide({ actor: "STUDENT" }, "STUDENT")).toBe("end");
    expect(noticeSide({ actor: "MENTOR" }, "STUDENT")).toBe("start");
    expect(noticeSide({ actor: "MENTOR" }, "MENTOR")).toBe("end");
    expect(noticeSide({ actor: "SYSTEM" }, "MENTOR")).toBe("start");
    expect(noticeSide({ actor: "MENTOR" }, "STAFF")).toBe("end");
    expect(noticeSide({ actor: "STAFF" }, "STAFF")).toBe("start");
  });
});

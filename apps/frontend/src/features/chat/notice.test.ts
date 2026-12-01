import { noticeLines, noticeSide, noticeStatus } from "./notice";

describe("채팅 안내 카드 도우미 (F112)", () => {
  it("본문에서 태그를 떼고 · 로 나눈다", () => {
    expect(noticeLines("[멘토링 승인] 11/20(금) 14:00~15:00 · 주제: 포트폴리오")).toEqual([
      "11/20(금) 14:00~15:00",
      "주제: 포트폴리오",
    ]);
    expect(noticeLines(null)).toEqual([]);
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

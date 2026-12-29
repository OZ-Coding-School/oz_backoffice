export const WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"] as const;

export const CHANGE_KIND: Record<string, string> = {
  update: "설정 저장",
  start: "감시 시작",
  stop: "감시 중지",
  status: "운영 상태",
  alert_channel: "과정 알림 채널",
};

export const ERROR_MESSAGES: Record<string, string> = {
  attendance_settings_conflict: "다른 사람이 먼저 설정을 바꿨어요. 새로 불러온 뒤 다시 저장해 주세요.",
  invalid_attendance_settings: "설정 값을 확인해 주세요.",
  attendance_channel_already_set: "이미 채널이 정해져 있어요.",
  slack_channel_name_taken: "같은 이름의 Slack 채널이 이미 있어요. 목록에서 골라 주세요.",
  slack_restricted_action: "워크스페이스 설정 때문에 봇이 채널을 만들 수 없어요.",
  slack_missing_scope: "봇 권한이 모자라 채널을 만들 수 없어요.",
  slack_not_configured: "Slack 봇이 연결되지 않았어요.",
  attendance_slack_channel_missing: "과정 알림 채널을 먼저 정해 주세요.",
  slack_bot_not_in_channel: "봇이 과정 알림 채널에 없어요. 채널에 봇을 초대해 주세요.",
  slack_unavailable: "Slack에 보내지 못했어요. 잠시 후 다시 시도해 주세요.",
  staff_discord_id_missing: "내 직원 정보에 디스코드 ID가 없어요. 조직 설정 › 직원에서 넣어 주세요.",
  discord_dm_blocked: "디스코드 DM이 막혀 있어 보내지 못했어요.",
  discord_not_configured: "Discord 봇이 연결되지 않았어요.",
  attendance_nickname_taken: "같은 기수에 이미 쓰는 ZEP 닉네임이에요.",
  attendance_discord_taken: "같은 기수의 다른 수강생에게 연결된 Discord 계정이에요.",
  warning_already_decided: "이미 결정한 휴식이에요. 새로 불러온 내용을 확인해 주세요.",
  warning_decision_closed: "그날이 지나 결정할 수 없어요. 자정에 자동으로 제재 없음이 됐어요.",
  warning_reason_required: "제재 없음은 사유를 적어 주세요.",
  warning_reason_too_long: "사유가 너무 길어요.",
  warning_not_found: "1회 휴식 제한 초과 휴식을 찾을 수 없어요.",
  note_body_required: "메모를 적어 주세요.",
  note_body_too_long: "메모는 1,000자까지 쓸 수 있어요.",
  note_not_author: "내가 쓴 메모만 고치거나 지울 수 있어요.",
  note_not_found: "메모를 찾을 수 없어요. 새로 불러와 주세요.",
  attendance_delivery_not_reviewable: "이미 처리된 발송이에요. 새로 불러온 상태를 확인해 주세요.",
  attendance_delivery_resend_limit: "다시 보내기는 3번까지 할 수 있어요.",
  attendance_delivery_not_found: "발송을 찾을 수 없어요.",
};

export function errorMessage(code: string | undefined, fallback: string): string {
  return (code && ERROR_MESSAGES[code]) ?? fallback;
}

/** 운영진 Slack 알림 종류 이름 (히스토리 보낸 알림, F172) */
export const SLACK_NOTICE: Record<string, string> = {
  BREAK_OVER_LIMIT: "1회 휴식 초과",
  DAILY_BREAK_OVER: "1일 휴식 초과",
  NON_PARTICIPATION: "훈련 불참 발생",
  ABSENCE_TARGET: "결석 처리 대상",
  END_SUMMARY: "종료 요약",
  NO_CHECKOUT_SHARE: "전날 미퇴실 공유",
  VACATION_REQUESTED: "휴가 신청",
  VACATION_CANCELED: "휴가 취소",
};

/** 수강생 DM 종류 이름 (히스토리 보낸 알림, F172) */
export const DM_NOTICE: Record<string, string> = {
  QR_MISSING: "QR 미스캔",
  ZEP_ABSENT: "ZEP 미입실",
  CAMERA_OFF: "카메라 OFF",
  BREAK_OVER_LIMIT: "1회 휴식 초과",
  DAILY_BREAK_OVER: "1일 휴식 초과",
  BREAK_REMAINING: "잔여 휴식 안내",
  BREAK_OVERUSE: "휴식 초과 사용",
  ABSENCE_TARGET: "결석 처리 예정",
  WARNING_CONFIRMED: "경고 부여 확정",
  OUTING_TARGET: "외출 처리 예정",
  NO_CHECKOUT: "미퇴실 자동 결석",
  VACATION_APPROVED: "휴가 승인",
  VACATION_REJECTED: "휴가 반려",
  VACATION_STAFF_CANCELED: "운영진 휴가 취소",
  VACATION_REFUNDED: "휴가 취소 처리 완료",
};

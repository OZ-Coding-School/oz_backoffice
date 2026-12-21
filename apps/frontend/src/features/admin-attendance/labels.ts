import type { DmTemplate } from "./api";

export const WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"] as const;

/** 시험 DM 문구 (사용자 확정 `docs/attendance_student_dm_templates.md`, T62 ⑥·T63 ⑧) */
export const DM_TEMPLATES: { value: DmTemplate; label: string }[] = [
  { value: "NO_ENTRY", label: "미입실" },
  { value: "LATE_ENTRY", label: "지각" },
  { value: "BREAK_RETURN", label: "휴식 복귀" },
  { value: "BREAK_OVER_FIRST", label: "1회 휴식 초과 (첫 번째)" },
  { value: "BREAK_OVER_REPEAT", label: "1회 휴식 초과 (두 번째부터)" },
  { value: "DAILY_BREAK_OVER", label: "1일 휴식 초과" },
  { value: "LOW_PARTICIPATION", label: "참여 시간 절반 미만" },
  { value: "EARLY_LEAVE", label: "조퇴 예정" },
  { value: "EARLY_ABSENT", label: "결석 예정" },
  { value: "MID_EXIT", label: "중도 퇴실" },
  { value: "BREAK_TREATED", label: "휴식 처리" },
  { value: "BREAK_WARNED", label: "휴식 처리 + 경고" },
  { value: "WARNING_CANCELED", label: "경고 취소" },
  { value: "NO_CORRECTION", label: "조치 없음" },
  { value: "CORRECTION_CREATED", label: "출결 정정" },
  { value: "CORRECTION_CHANGED", label: "출결 정정 변경" },
];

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
  staff_discord_id_missing: "내 직원 정보에 디스코드 ID가 없어요. 조직 설정 › 직원에서 넣어 주세요.",
  discord_dm_blocked: "디스코드 DM이 막혀 있어 보내지 못했어요.",
  discord_not_configured: "Discord 봇이 연결되지 않았어요.",
  attendance_memo_required: "사유를 적어 주세요.",
  attendance_memo_too_long: "1,000자까지 쓸 수 있어요.",
  attendance_check_action_not_allowed: "이 히스토리에는 고를 수 없는 처리예요.",
  attendance_break_treatment_not_allowed: "휴식으로 처리할 수 없는 히스토리예요.",
  attendance_break_treatment_open: "아직 ZEP 퇴실 구간이 끝나지 않았어요.",
  attendance_warning_not_allowed: "경고는 휴식으로 처리할 때만 붙일 수 있어요.",
  attendance_history_not_checkable: "확인할 히스토리가 아니에요.",
  attendance_history_in_correction: "출결 정정 근거라 따로 처리할 수 없어요.",
  attendance_history_followed: "조기 퇴실로 이어져 따로 처리하지 않아요.",
  attendance_correction_manager_only: "출결 정정은 과정 운영매니저만 할 수 있어요.",
  attendance_correction_not_editable: "반영 대기일 때만 내용을 고칠 수 있어요. 메모만 고쳐 주세요.",
  attendance_correction_evidence_required: "근거 히스토리를 하나 이상 골라 주세요.",
  attendance_correction_evidence_invalid: "근거로 쓸 수 없는 히스토리가 있어요.",
  attendance_correction_evidence_mixed: "같은 날 같은 수강생의 히스토리만 근거로 고를 수 있어요.",
  attendance_correction_future_date: "오늘 이후 날짜는 정정할 수 없어요.",
  attendance_correction_code_required: "요청 출결을 골라 주세요.",
  attendance_correction_code_invalid: "요청할 수 없는 출결이에요.",
  attendance_correction_code_combination: "출석·결석은 다른 출결과 함께 고를 수 없어요.",
  attendance_correction_reason_required: "사유를 적어 주세요.",
  attendance_correction_reason_too_long: "사유는 1,000자까지 쓸 수 있어요.",
  attendance_nickname_taken: "같은 기수에 이미 쓰는 ZEP 닉네임이에요.",
  attendance_discord_taken: "같은 기수의 다른 수강생에게 연결된 Discord 계정이에요.",
};

export function errorMessage(code: string | undefined, fallback: string): string {
  return (code && ERROR_MESSAGES[code]) ?? fallback;
}

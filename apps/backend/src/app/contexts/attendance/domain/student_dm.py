"""수강생 Discord DM 고정 문구와 값 (decisions T58 ⑦⑧·T60·T62, 계획 AT-13c-2a).

- 문구는 사용자가 확정한 `docs/attendance_student_dm_templates.md` 1~9번과 A-1을 코드에 고정한다.
- 판정(ZEP 수신·1분 작업)이 만든 일(`DmTrigger`)을 발송 큐에 넣고, 보낼 때 그날 기록으로 값을
  채운다. 값은 일이 생긴 시각(`at`) 기준이다(진행 중 구간은 그 시각까지).
- 1회 휴식 초과는 그달 순번으로 첫 번째(경고)·두 번째부터(외출 예정) 문구를 고르고, 조기 퇴실은
  종료 시각의 훈련 참여 시간으로 조퇴·결석 예정 문구를 고른다. 결석 예정인데 그날 '훈련 참여
  시간 절반 미만' DM을 이미 만들었으면 보내지 않는다(T60 ⑤).
- '훈련 참여 시간 절반 미만'의 근거 목록은 묶음별(지각 입실·휴식·재입실·미입실, T62 ⑦).
"""

import hashlib
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.contexts.attendance.domain.alerts import TYPE_LABELS
from app.contexts.attendance.domain.correction import Correction, CorrectionStatus
from app.contexts.attendance.domain.enums import (
    CHECK_DM_KINDS,
    CORRECTION_DM_KINDS,
    BreakKind,
    CheckResult,
    CheckStatus,
    DmKind,
    DmTemplate,
    HistoryType,
)
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow, minutes
from app.shared.time import KST, business_date

NAME = "이름"
NO_ENTRY_WINDOW = timedelta(minutes=5)  # 미입실 DM은 지각 경계 분에서 5분 안에만 (T62 ④)
WEEKDAYS = "월화수목금토일"

_ENTRY_NOTES = (
    "-# - 출석 관리 규정에 따라 입실 완료는 HRD-Net 입실 QR 스캔 및 ZEP 접속 후 카메라를 켠 "
    "상태가 확인되어야 합니다.\n"
    "-# - 개인 사정으로 접속이 불가능한 상황이라면 조교나 담당 매니저에게 알려 주세요.\n"
    "-# - 네트워크 장애, 장비 결함 등의 이슈로 부득이하게 ZEP 접속 또는 카메라를 켜기 어려운 "
    "상황이라면 운영진에게 즉시 상황을 공유해주세요."
)
_CAMERA_NOTE = (
    "-# - 출석 관리 규정에 따라 입실 이후 카메라가 꺼져 있는 시간은 휴식시간으로 판별합니다."
)
_COUNT_NOTE = (
    "-# - 휴식 시간 집계는 점심시간과 정규 일정 밖의 시간은 제외되며, `카메라가 다시 켜진 시각 - "
    "카메라가 꺼진 시각` 또는 `ZEP 재입실 시각 - ZEP 중도 퇴실 시각`으로 분 단위 올림으로 "
    "계산합니다."
)
_WARNING_NOTES = (
    "-# - 경고는 월 단위로 누적, 초기화됩니다.\n"
    "-# - 월별 경고 2회 이상 누적되는 경우 출석 관리 규정에 따라 외출 처리될 수 있습니다."
)
_OUTING_NOTE = (
    "-# - 개인 사정으로 자리를 오래 비워야 할 경우 사전에 운영진에게 내용을 공유 후 HRD-Net "
    "앱에서 외출로 처리해주시기 바랍니다."
)
_EARLY_NOTES = (
    "-# - 출석 관리 규정에 의하면 HRD-Net 입퇴실 QR 스캔을 정상적으로 진행하더라도, 점심시간 및 "
    "휴식시간을 제외한 정규 시간 내 ZEP 입실 또는 카메라를 켠 상태가 확인되지 않으면 "
    "정상훈련 참여로 보기 어려워 미입실로 간주하고 미입실 시간에 따라 결석, 외출, 조퇴 처리가 "
    "가능합니다.\n"
    "-# - 네트워크 장애, 장비 결함 등의 이슈로 부득이하게 ZEP 접속 또는 카메라를 켜기 어려운 "
    "상황이라면 운영진에게 즉시 상황을 공유해주세요."
)
_HEAD = "## [오즈코딩스쿨 {날짜} {요일} 출결 안내]\n\n"
_CHECK_HEAD = "## [오즈코딩스쿨 {날짜} {요일} 출결 관련 처리 알림]\n\n"
_ASK_MORE = "해당사항과 관련하여 추가 안내나 상담이 필요하신 경우 운영진에게 문의해 주세요."
_WARNING_MONTH_NOTES = (
    "-# - 경고는 월 단위로 누적, 초기화됩니다.\n"
    "-# - 월별 경고 2회 이상 누적되는 경우 출석 관리 규정에 따라 외출 처리될 수 있습니다."
)
_ASK = "해당사항과 관련되어 안내가 필요하시다면 운영진에게 문의해주세요."
_REFLECT_NOTE = (
    "-# - 출결 정정은 영업일 기준 3일 이내에 반영될 예정이며, 출결 정정 반영 확인이 안 되는 경우 "
    "운영진에게 문의해 주세요."
)

TEMPLATES: dict[DmTemplate, str] = {
    DmTemplate.NO_ENTRY: (
        _HEAD + "{이름} 님, 정규 일정 시작 이후 {시각}까지 ZEP 입실과 ZEP 카메라를 켠 상태가 "
        "확인되지 않고 있습니다.\n"
        "이 메시지를 확인하시는대로 ZEP에 접속해 카메라를 켜 주세요.\n\n" + _ENTRY_NOTES
    ),
    DmTemplate.LATE_ENTRY: (
        _HEAD + "{이름} 님, {날짜} {요일} 지각 입실로 확인되어 출결 규정에 따라 지각 처리 "
        "예정입니다.\n\n"
        "- 사유 발생일: {날짜} {요일}\n"
        "- ZEP 입실 후 카메라를 켠 시각: {ZEP 입실 시각}\n"
        "- 지각 처리 사유: 정규 일정 시작 이후 입실 완료\n"
        "- 지각 입실에 따른 1일 휴식 잔여시간: {남은 휴식 시간}분\n\n" + _ENTRY_NOTES
    ),
    DmTemplate.BREAK_RETURN: (
        "## [오즈코딩스쿨 {날짜} {요일} 휴식 내역 알림]\n"
        "{이름} 님, 금일 {휴식 시작 시각} ~ {휴식 종료 시각} 휴식 후 남은 휴식 시간을 "
        "알려드립니다.\n"
        "- 휴식 시작: {휴식 시작 시각}\n"
        "- 휴식 종료: {휴식 종료 시각}\n"
        "- 남은 휴식 시간: {남은 휴식 시간}분\n\n" + _CAMERA_NOTE + "\n" + _COUNT_NOTE + "\n"
        "-# - 출석 관리 규정에 따라 1회 휴식 시간이 1회 휴식 제한 기준({1회 휴식 제한}분)을 "
        "초과하는 경우 경고 1회 처리되며, 월단위로 경고 2회 누적 시 즉시 외출처리될 수 있습니다.\n"
        "-# - 출석 관리 규정에 따라 하루 휴식 시간 합계가 일일 휴식 제한 기준({1일 휴식 제한}분)을 "
        "초과하는 경우 즉시 외출처리될 수 있습니다.\n"
        "-# - 개인 사정으로 자리를 오래 비워야 할 경우 운영진에게 사전 공유 후 HRD-Net 앱에서 "
        "외출로 처리해주시기 바랍니다."
    ),
    DmTemplate.BREAK_OVER_FIRST: (
        _HEAD + "{이름} 님, {시각}부터 카메라를 끈 상태로 {경과 시간}분이 지나 1회 휴식 제한 "
        "시간({1회 휴식 제한}분)을 초과했습니다.\n"
        "출석 관리 규정에 따라 카메라가 꺼진 상태로 1회 휴식 제한 시간({1회 휴식 제한}분)을 "
        "초과했기 때문에 경고 1회로 처리됩니다.\n"
        "카메라가 꺼진 상태가 지속되어 1일 휴식 제한 시간({1일 휴식 제한}분)을 초과하는 경우 경고 "
        "누적과 상관없이 즉시 외출 처리로 처리될 수 있습니다.\n"
        "이 메시지를 확인하는 즉시 자리로 복귀하셔서 카메라를 켜주시기 바랍니다.\n\n"
        + _CAMERA_NOTE
        + "\n"
        + _WARNING_NOTES
        + "\n"
        "-# - 개인 사정으로 자리를 오래 비워야 할 경우 운영진에게 사전 공유 후 HRD-Net 앱에서 "
        "외출로 처리해주시기 바랍니다."
    ),
    DmTemplate.BREAK_OVER_REPEAT: (
        _HEAD + "{이름} 님, {시각}부터 카메라를 끈 상태로 {경과 시간}분이 지나 1회 휴식 제한 "
        "시간({1회 휴식 제한}분)을 초과했습니다.\n"
        "출석 관리 규정에 따라 카메라가 꺼진 상태로 1회 휴식 제한 시간({1회 휴식 제한}분)을 "
        "초과했기 때문에 경고 1회를 부여합니다.\n"
        "기존 경고 {이번달 기존 경고 횟수}회 + 추가 경고 1회로 이번달 경고 누적 "
        "{이번달 경고 횟수 합계}회로 출석 관리 규정에 따라 금일 출석이 외출로 처리될 예정입니다.\n"
        "해당사항과 관련되어 안내가 필요하시다면 운영진에게 문의해주세요.\n\n"
        + _CAMERA_NOTE
        + "\n"
        + _WARNING_NOTES
        + "\n"
        + _OUTING_NOTE
    ),
    DmTemplate.DAILY_BREAK_OVER: (
        _HEAD + "{이름} 님, 오늘 현재까지 휴식 시간이 {휴식 시간 합계}분으로 1일 휴식시간 "
        "제한({1일 휴식 제한}분)을 초과했습니다.\n"
        "출석 관리 규정에 따라 금일 출석이 외출로 처리될 예정입니다.\n"
        "휴식·ZEP 퇴실·늦은 입실로 훈련 참여 시간이 일일 소정 훈련 시간의 절반 미만이 되는 경우 "
        "해당일은 결석처리 되오니 이점 양지해주시기 바랍니다.\n"
        + _ASK
        + "\n\n"
        + _CAMERA_NOTE
        + "\n"
        "-# - 출석 관리 규정에 의하면 1일 휴식 시간 제한은 소정 훈련 시간 1시간당 10분입니다. "
        "지각 입실한 날은 입실 이후 남은 훈련 시간을 기준으로 계산합니다.\n"
        "-# - 1일 휴식 시간 제한을 초과하는 경우 출석 관리 규정에 따라 외출 처리될 수 있습니다.\n"
        + _OUTING_NOTE
    ),
    DmTemplate.LOW_PARTICIPATION: (
        _HEAD + "{이름} 님, 금일 훈련 미참여 시간이 {미참여 시간}분으로 훈련 참여 시간"
        "({참여 시간}분)이 일일 소정 훈련 시간({소정 훈련 시간}분)의 절반 미만이 되어 출석 관리 "
        "규정에 따라 금일 출석은 결석으로 처리될 예정입니다.\n\n"
        "{근거목록}\n\n"
        "해당사항과 관련되어 안내가 필요하시다면 운영진에게 문의해 주세요.\n\n"
        "-# - 미참여 시간은 점심시간을 제외한 정규 일정 중 늦은 입실, 카메라가 꺼진 시간(휴식), "
        "ZEP 퇴실 시간을 모두 더한 시간입니다.\n"
        "-# - 출석 관리 규정에 의하면 HRD-Net 입퇴실 QR 스캔을 정상적으로 진행하더라도, 점심시간을 "
        "제외한 정규 시간 내 ZEP 입실 또는 카메라를 켠 상태가 확인되지 않으면 정상 훈련 참여로 "
        "보기 어려워 미입실로 간주하고 미입실 시간에 따라 결석, 외출, 조퇴 처리가 가능합니다.\n"
        "-# - 출석 관리 규정에 따라 훈련 참여 시간이 일일 소정 훈련 시간의 절반 미만인 경우 "
        "결석으로 처리될 수 있습니다."
    ),
    DmTemplate.EARLY_LEAVE: (
        "## [오즈코딩스쿨 {날짜} {요일} 출결 안내]\n"
        "{이름} 님, {퇴실 시각}에 ZEP에서 퇴실한 후 수업 종료 전까지 재입실하지 않은 것으로 "
        "확인되었습니다.\n"
        "오늘 훈련 참여 시간({참여 시간}분)이 일일 소정 훈련 시간({소정 훈련 시간}분)의 절반 "
        "이상이므로 출석 관리 규정에 따라 조퇴처리될 예정입니다.\n" + _ASK + "\n\n" + _EARLY_NOTES
    ),
    DmTemplate.EARLY_ABSENT: (
        "## [오즈코딩스쿨 {날짜} {요일} 출결 안내]\n"
        "{이름} 님, {퇴실 시각}에 ZEP에서 퇴실한 후 수업 종료 전까지 재입실하지 않은 것으로 "
        "확인되었습니다.\n"
        "오늘 훈련 참여 시간({참여 시간}분)이 일일 소정 훈련 시간({소정 훈련 시간}분)의 절반 "
        "미만이므로 출석 관리 규정에 따라 결석처리될 예정입니다.\n" + _ASK + "\n\n" + _EARLY_NOTES
    ),
    DmTemplate.MID_EXIT: (
        _HEAD + "{이름} 님, 금일 {퇴실 시각}에 ZEP에서 퇴실한 것으로 확인되었습니다.\n"
        "수업 시간 중 ZEP 퇴실 이후 경과된 시간은 휴식 시간으로 계산됩니다.\n"
        "출석 관리 규정에 따라 휴식 경과 시간이 1회 휴식 제한을({1회 휴식 제한}분)을 초과하는 경우 "
        "경고 1회 또는 외출처리로 이어질 수 있습니다.\n"
        "{1회 휴식 제한}분내에 자리로 복귀하시어 ZEP 접속 후 카메라를 켜주세요.\n\n"
        "-# - 출석 관리 규정에 따라 수업 시간 중 ZEP 퇴실 ~ 재입실 시간이 1회 휴식 제한 기준"
        "({1회 휴식 제한}분) 이내이면 휴식으로 처리됩니다.\n"
        "-# - 1회 휴식 제한 기준을 넘기면 운영진이 확인 후 휴식 처리(경고 포함) 또는 외출로 처리할 "
        "수 있습니다.\n"
        "-# - 수업 종료 전까지 재입실하지 않으면 조퇴 또는 결석으로 처리될 수 있습니다.\n"
        "-# - 네트워크 장애, 장비 결함 등의 이슈로 부득이하게 ZEP 접속이 어려운 상황이라면 "
        "운영진에게 즉시 상황을 공유해 주세요."
    ),
    # ------------------------------------------------ 운영진 처리 결과 (T63)
    DmTemplate.BREAK_TREATED: (
        _CHECK_HEAD + "{이름} 님,\n"
        "출석 관리 규정에 따라 {사유 발생일} {퇴실 시각} ~ {재입실 시각}에 ZEP 퇴실 부터 ZEP "
        "재입실까지 소요된 시간({재입실 소요 시간}분)이 휴식 시간으로 처리되었음을 "
        "알려드립니다.\n\n"
        "- 휴식 처리된 시간: {재입실 소요 시간}분\n"
        "- 남은 휴식 시간: {남은 휴식 시간}분\n\n" + _ASK + "\n\n"
        "-# - 수업 시간 중 ZEP 퇴실 ~ 재입실 시간은 1회 휴식 제한 기준({1회 휴식 제한}분) 이내이면 "
        "휴식으로 처리되고, 넘으면 운영진이 확인 후 처리합니다.\n" + _COUNT_NOTE
    ),
    DmTemplate.BREAK_WARNED: (
        _CHECK_HEAD + "{이름} 님,\n"
        "{사유 발생일} {퇴실 시각} ~ {재입실 시각} ZEP 퇴실 시간({퇴실 시간}분)이 1회 휴식 제한 "
        "기준({1회 휴식 제한}분)을 넘어, 운영진 검토 결과 휴식 시간으로 처리하고 경고 1회를 "
        "부여하였음을 알려드립니다.\n\n"
        "- 휴식 처리된 시간: {퇴실 시간}분\n"
        "- 남은 휴식 시간: {남은 휴식 시간}분\n"
        "- 이번 달 경고 누적: {이번달 경고 횟수 합계}회\n\n"
        "{외출 예정 안내}"
        + "해당사항과 관련되어 안내가 필요하시다면 운영진에게 문의해 주세요.\n\n"
        + _WARNING_MONTH_NOTES
    ),
    DmTemplate.WARNING_CANCELED: (
        _CHECK_HEAD + "{이름} 님,\n"
        "{사유 발생일} {휴식 시작 시각} ~ {휴식 종료 시각} 1회 휴식 제한 초과 건을 운영진이 "
        "검토한 결과 경고를 취소하였음을 알려드립니다.\n\n"
        "- 경고 취소 사유: {사유}\n"
        "- 이번 달 경고 누적: {이번달 경고 횟수 합계}회\n\n"
        "{외출 예정 취소 안내}" + "해당사항과 관련되어 안내가 필요하시다면 운영진에게 문의해 "
        "주세요.\n\n" + _WARNING_MONTH_NOTES
    ),
    DmTemplate.NO_CORRECTION: (
        _CHECK_HEAD + "{이름} 님,\n"
        "{사유 발생일} {이력 이름}({발생 시각}) 건을 운영진이 출결 관리 규정을 바탕으로 검토한 "
        "결과, 출결 정정 없이 처리하였음을 알려드립니다.\n"
        "앞서 안내드린 {예정 출결} 처리 예정은 적용되지 않습니다.\n\n"
        "- 검토 사유: {사유}\n\n" + _ASK_MORE
    ),
    # ------------------------------------------------ 출결 정정 (T63 ⑤~⑦)
    DmTemplate.CORRECTION_CREATED: (
        "## [오즈코딩스쿨 {날짜} {요일} 출결 정정 처리 알림]\n\n{이름} 님,\n"
        "{이력 이름} 이력에 대해서 운영진이 출결 관리 규정을 바탕으로 검토 후 출결 정정 처리"
        "({요청 출결})하였음을 알려드립니다.\n\n"
        "- 사유 발생일: {사유 발생일}\n"
        "{유형별 줄}\n"
        "- 정정 사유: {사유}\n\n" + _ASK_MORE + "\n\n{유형별 규정 각주}" + _REFLECT_NOTE
    ),
    DmTemplate.CORRECTION_CHANGED: (
        "## [오즈코딩스쿨 {날짜} {요일} 출결 정정 변경 알림]\n\n{이름} 님,\n"
        "{사유 발생일} 출결 정정 내용이 변경되었음을 알려드립니다.\n\n"
        "- 변경 전: {이전 요청 출결}\n"
        "- 변경 후: {요청 출결}\n"
        "- 정정 사유: {사유}\n\n" + _ASK_MORE + "\n\n" + _REFLECT_NOTE
    ),
    DmTemplate.CORRECTION_CANCELED: (
        "## [오즈코딩스쿨 {날짜} {요일} 출결 정정 취소 알림]\n\n{이름} 님,\n"
        "{사유 발생일} 출결 정정({요청 출결})이 취소되었음을 알려드립니다. 해당일 출결은 HRD-Net "
        "기록을 따릅니다.\n\n" + _ASK_MORE
    ),
}

# 수강생에게 출결 처리 '예정'을 알린 문구 → 예정 출결 (정정 불필요 DM 대상, T60 ⑪·T63)
PREDICTED: dict[DmTemplate, str] = {
    DmTemplate.LATE_ENTRY: "지각",
    DmTemplate.BREAK_OVER_REPEAT: "외출",
    DmTemplate.DAILY_BREAK_OVER: "외출",
    DmTemplate.LOW_PARTICIPATION: "결석",
    DmTemplate.EARLY_LEAVE: "조퇴",
    DmTemplate.EARLY_ABSENT: "결석",
}
OUTING = "외출"
PREDICTED_KEY = "예정 출결"  # 정정 불필요 DM에 채울 값 (확인할 때 정함)
RELEASED_KEY = "외출 예정 취소 안내"  # 경고 취소 DM에 채울 값 (확인할 때 정함)
REQUEST_KEY = "요청 출결"  # 정정 DM에 채울 값 (만들거나 고칠 때 정함)
PREVIOUS_KEY = "이전 요청 출결"  # 정정 수정 DM

# 판정 히스토리 → DM (T58 ⑦·T60)
HISTORY_DMS: dict[HistoryType, DmKind] = {
    HistoryType.ZEP_LATE_ENTRY: DmKind.LATE_ENTRY,
    HistoryType.BREAK_OVER_LIMIT: DmKind.BREAK_OVER,
    HistoryType.DAILY_BREAK_EXCEEDED: DmKind.DAILY_BREAK_OVER,
    HistoryType.LOW_PARTICIPATION: DmKind.LOW_PARTICIPATION,
    HistoryType.EARLY_EXIT: DmKind.EARLY_EXIT,
    HistoryType.MID_EXIT: DmKind.MID_EXIT,
}


def render(template: DmTemplate, values: Mapping[str, str]) -> str:
    """문구의 `{변수}`를 값으로 바꾼다. 값이 없는 변수는 그대로 둔다."""
    text = TEMPLATES[template]
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


# ---------------------------------------------------------------- 만들 일
@dataclass(frozen=True, slots=True)
class DmTrigger:
    """발송 큐에 넣을 DM 한 건. 같은 근거(히스토리·구간·수강생 날짜)는 한 번만."""

    kind: DmKind
    at: datetime  # 일이 생긴 시각 (값 기준)
    history_id: uuid.UUID | None = None
    break_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None  # 미입실 (근거 히스토리가 없다)
    expires_at: datetime | None = None  # 이 시각이 지나면 보내지 않는다 (미입실)
    values: tuple[tuple[str, str], ...] = ()  # 만들 때 정한 문구 값 (처리 결과·정정)
    correction_id: uuid.UUID | None = None  # 출결 정정 DM

    @property
    def key(self) -> str:
        if self.kind is DmKind.CORRECTION_CREATED:
            return f"{self.kind.value}:{self.correction_id}"
        if self.kind in CORRECTION_DM_KINDS:
            return f"{self.kind.value}:{self.correction_id}:{self.at.isoformat()}"
        if self.kind is DmKind.NO_CORRECTION:
            return f"{self.kind.value}:{self.history_id}"  # 처음 확인할 때 한 번
        if self.kind in CHECK_DM_KINDS:
            return f"{self.kind.value}:{self.history_id}:{self.at.isoformat()}"  # 고를 때마다
        if self.history_id is not None:
            return str(self.history_id)
        if self.break_id is not None:
            return f"{self.kind.value}:{self.break_id}"
        return f"{self.kind.value}:{self.student_id}:{self.at.astimezone(KST).date()}"

    @property
    def delivery_id(self) -> str:
        return hashlib.sha256(f"STUDENT_DM:{self.key}:DISCORD".encode()).hexdigest()


def history_triggers(
    histories: Sequence[HistoryDraft],
    inserted: Collection[uuid.UUID],
    returned: Sequence[uuid.UUID],
    at: datetime,
) -> list[DmTrigger]:
    """새로 저장한 히스토리(`inserted`: 저장된 초안 id)와 돌아온 휴식 구간의 DM."""
    found = [
        DmTrigger(HISTORY_DMS[h.type], at, history_id=h.id)
        for h in histories
        if h.type in HISTORY_DMS and h.id in inserted
    ]
    found += [DmTrigger(DmKind.BREAK_RETURN, at, break_id=b) for b in returned]
    return found


def no_entry_trigger(
    student_id: uuid.UUID, schedule: DaySchedule, now: datetime
) -> DmTrigger | None:
    """지각 경계 분부터 5분 안이고 수업 중이면 미입실 DM (준비 여부는 호출하는 쪽이 본다)."""
    start = schedule.zep_late_from
    expires = min(start + NO_ENTRY_WINDOW, schedule.end)
    if not start <= now < expires:
        return None
    return DmTrigger(DmKind.NO_ENTRY, start, student_id=student_id, expires_at=expires)


# ---------------------------------------------------------------- 값 채우기
@dataclass(frozen=True, slots=True)
class DmContext:
    kind: DmKind
    at: datetime
    schedule: DaySchedule
    ready_at: datetime | None  # 그날 '수강 준비 완료' 시각
    intervals: Sequence[IntervalRow] = ()  # 그날 휴식·퇴실 구간
    history: HistoryRecord | None = None
    break_id: uuid.UUID | None = None
    exit_checks: Mapping[uuid.UUID, HistoryRecord] = field(default_factory=dict)
    low_participation_sent: bool = False  # 그날 '참여 시간 절반 미만' DM을 이미 만듦
    month_warnings: int = 0  # 그 날짜가 든 달의 지금 경고 수 (경고 취소)
    preset: Mapping[str, str] = field(default_factory=dict)  # 만들 때 정한 값
    correction: Correction | None = None  # 출결 정정 DM의 정정 기록
    evidence: Sequence[HistoryRecord] = ()  # 그 정정의 근거 히스토리


@dataclass(frozen=True, slots=True)
class BuiltDm:
    template: DmTemplate
    values: dict[str, str]
    predicted: str | None = None  # 이 DM이 알린 예정 출결 (보낸 뒤 기록, 정정 불필요 DM 대상)


def build(ctx: DmContext) -> BuiltDm | str:
    """보낼 문구와 값, 보내지 않으면 그 이유."""
    s = ctx.schedule
    values = _base(s.day, s)
    values["1일 휴식 제한"] = str(_allowance(ctx))
    kind, h = ctx.kind, ctx.history
    if kind in CHECK_DM_KINDS:
        return _build_check(ctx, values)
    if kind in CORRECTION_DM_KINDS:
        return _build_correction(ctx, values)
    if kind is DmKind.NO_ENTRY:
        values["시각"] = clock(s.zep_grace_deadline)
        return BuiltDm(DmTemplate.NO_ENTRY, values)
    if kind is DmKind.BREAK_RETURN:
        row = next((r for r in ctx.intervals if r.id == ctx.break_id), None)
        if row is None or row.ended_at is None or row.end is None:
            return "break_missing"
        values["휴식 시작 시각"] = clock(row.started_at)
        values["휴식 종료 시각"] = clock(row.ended_at)
        values["남은 휴식 시간"] = str(max(0, _allowance(ctx) - _break_total(ctx, ctx.at)))
        return BuiltDm(DmTemplate.BREAK_RETURN, values)
    if h is None:
        return "history_missing"
    if kind is DmKind.LATE_ENTRY:
        values["ZEP 입실 시각"] = clock(h.occurred_at)
        values["남은 휴식 시간"] = str(_minutes_of(s.daily_break_allowance(h.occurred_at)))
        return _built(DmTemplate.LATE_ENTRY, values)
    if kind is DmKind.BREAK_OVER:
        row = h.interval
        if row is None or row.over_limit_seq is None:
            return "warning_canceled"
        values["시각"] = clock(row.started_at)
        values["경과 시간"] = str(_until(row, ctx.at, s))
        values["이번달 기존 경고 횟수"] = str(row.over_limit_seq - 1)
        values["이번달 경고 횟수 합계"] = str(row.over_limit_seq)
        first = row.over_limit_seq == 1
        return _built(
            DmTemplate.BREAK_OVER_FIRST if first else DmTemplate.BREAK_OVER_REPEAT, values
        )
    if kind is DmKind.DAILY_BREAK_OVER:
        values["휴식 시간 합계"] = str(_break_total(ctx, ctx.at))
        return _built(DmTemplate.DAILY_BREAK_OVER, values)
    if kind is DmKind.LOW_PARTICIPATION:
        values.update(_participation(ctx, ctx.at))
        values["근거목록"] = evidence(ctx, ctx.at)
        return _built(DmTemplate.LOW_PARTICIPATION, values)
    if kind is DmKind.EARLY_EXIT:
        at = min(ctx.at, s.end)
        values.update(_participation(ctx, at))
        row = h.interval
        values["퇴실 시각"] = clock(row.started_at if row is not None else h.occurred_at)
        if _low(ctx, at):
            if ctx.low_participation_sent:
                return "low_participation_sent"
            return _built(DmTemplate.EARLY_ABSENT, values)
        return _built(DmTemplate.EARLY_LEAVE, values)
    values["퇴실 시각"] = clock(h.occurred_at)
    return BuiltDm(DmTemplate.MID_EXIT, values)


def _built(template: DmTemplate, values: dict[str, str]) -> BuiltDm:
    return BuiltDm(template, values, PREDICTED.get(template))


def _build_check(ctx: DmContext, values: dict[str, str]) -> BuiltDm | str:
    """운영진 처리 결과 (T63). 머리는 처리한 날, 본문은 사유 발생일.

    보낼 때 처리가 그대로인지 본다(다시 골랐으면 보내지 않음)."""
    h, kind = ctx.history, ctx.kind
    if h is None:
        return "history_missing"
    values.update(_day_values(business_date(ctx.at)))
    values["사유 발생일"] = day_label(h.attend_date)
    values.update(ctx.preset)
    if kind is DmKind.NO_CORRECTION:
        if (
            h.check_status is not CheckStatus.DONE
            or h.check_result is not CheckResult.NO_CORRECTION
        ):
            return "result_changed"
        values["이력 이름"] = TYPE_LABELS[h.type]
        values["발생 시각"] = clock(h.occurred_at)
        values["사유"] = h.memo or ""
        return BuiltDm(DmTemplate.NO_CORRECTION, values)
    row = h.interval
    if row is None:
        return "break_missing"
    if kind is DmKind.WARNING_CANCELED:
        if row.over_limit_seq is not None:
            return "warning_restored"
        values["휴식 시작 시각"] = clock(row.started_at)
        values["휴식 종료 시각"] = clock(row.ended_at) if row.ended_at else "현재"
        values["사유"] = h.memo or ""
        values["이번달 경고 횟수 합계"] = str(ctx.month_warnings)
        values.setdefault(RELEASED_KEY, "")
        return BuiltDm(DmTemplate.WARNING_CANCELED, values)
    if row.ended_at is None:
        return "break_missing"
    warned = row.over_limit_seq is not None
    if not row.counted_as_break or warned != (kind is DmKind.BREAK_WARNED):
        return "treatment_changed"
    rest = str(max(0, _allowance(ctx) - _break_total(ctx, ctx.at)))
    values["퇴실 시각"] = clock(row.started_at)
    values["재입실 시각"] = clock(row.ended_at)
    values["남은 휴식 시간"] = rest
    if kind is DmKind.BREAK_TREATED:
        values["재입실 소요 시간"] = str(row.minutes)
        return BuiltDm(DmTemplate.BREAK_TREATED, values)
    seq = row.over_limit_seq or 0
    values["퇴실 시간"] = str(row.minutes)
    values["이번달 경고 횟수 합계"] = str(seq)
    outing = seq >= 2
    values["외출 예정 안내"] = (
        f"이번 달 경고 누적 {seq}회로 출석 관리 규정에 따라 {values['사유 발생일']} 출석이 "
        "외출로 처리될 예정입니다.\n"
        if outing
        else ""
    )
    return BuiltDm(DmTemplate.BREAK_WARNED, values, OUTING if outing else None)


def _build_correction(ctx: DmContext, values: dict[str, str]) -> BuiltDm | str:
    """출결 정정 (T63 ⑤~⑦). 머리는 처리한 날, 요청 출결은 만들거나 고칠 때 정한 값.

    정정이 취소됐으면 만들 때·수정 DM은 보내지 않는다."""
    c = ctx.correction
    if c is None:
        return "correction_missing"
    values.update(_day_values(business_date(ctx.at)))
    values["사유 발생일"] = day_label(c.attend_date)
    values["사유"] = c.request.reason
    values.update(ctx.preset)
    canceled = c.status is CorrectionStatus.CANCELED
    if ctx.kind is DmKind.CORRECTION_CANCELED:
        return BuiltDm(DmTemplate.CORRECTION_CANCELED, values) if canceled else "not_canceled"
    if canceled:
        return "correction_canceled"
    if ctx.kind is DmKind.CORRECTION_CHANGED:
        return BuiltDm(DmTemplate.CORRECTION_CHANGED, values)
    found = sorted(ctx.evidence, key=lambda h: (h.occurred_at, h.id))
    if not found:
        return "history_missing"
    names: list[str] = []
    lines: list[str] = []
    notes: list[str] = []
    for h in found:
        label = TYPE_LABELS[h.type]
        if label not in names:
            names.append(label)
        type_lines, note = _correction_lines(ctx, h)
        lines += type_lines
        notes += [n for n in note.splitlines() if n not in notes]  # 같은 각주는 한 번
    values["이력 이름"] = ", ".join(names)
    values["유형별 줄"] = "\n".join(lines)
    values["유형별 규정 각주"] = "".join(n + "\n" for n in notes)
    return BuiltDm(DmTemplate.CORRECTION_CREATED, values)


_PARTICIPATION_NOTE = (
    "-# - 훈련 참여 시간이 소정 훈련 시간의 절반 미만이면 결석으로 처리될 수 있습니다."
)


def _correction_lines(ctx: DmContext, h: HistoryRecord) -> tuple[list[str], str]:
    """근거 히스토리 유형별 줄과 규정 각주 (A-6~A-14)."""
    s = ctx.schedule
    upto = min(ctx.at, s.end)  # 그날 수업이 끝났으면 종료까지
    row = h.interval
    limit = _minutes_of(s.break_limit)
    if h.type is HistoryType.ZEP_LATE_ENTRY:
        return (
            [f"- ZEP 입실 후 카메라를 켠 시각: {clock(h.occurred_at)}"],
            "-# - 입실 완료는 HRD-Net 입실 QR 스캔 및 ZEP 접속 후 카메라를 켠 상태가 확인되어야 "
            "합니다.",
        )
    if h.type is HistoryType.BREAK_OVER_LIMIT and row is not None:
        end = clock(row.ended_at) if row.ended_at else "현재"
        return (
            [
                f"- 휴식 소요 시간: {clock(row.started_at)} ~ {end}, {_until(row, upto, s)}분",
                f"- 이번 달 경고 누적: {ctx.month_warnings}회",
            ],
            f"-# - 1회 휴식 제한({limit}분) 초과 시 경고 1회, 월 2회 누적 시 외출 처리될 수 "
            "있습니다.",
        )
    if h.type is HistoryType.DAILY_BREAK_EXCEEDED:
        allowance = _allowance(ctx)
        return (
            [f"- 오늘 휴식 합계: {_break_total(ctx, upto)}분 (1일 휴식 제한 {allowance}분)"],
            "-# - 하루 휴식 합계가 1일 휴식 제한을 넘으면 외출 처리될 수 있습니다.",
        )
    if h.type is HistoryType.LOW_PARTICIPATION:
        return (
            [f"- 미참여 시간: {_absent(ctx, upto)}분 (소정 훈련 시간 {_training(ctx)}분)"],
            _PARTICIPATION_NOTE,
        )
    if h.type is HistoryType.EXIT_OVER_LIMIT and row is not None:
        back = clock(row.ended_at) if row.end is not None and row.ended_at else "미복귀"
        return (
            [f"- ZEP 퇴실 ~ 재입실: {clock(row.started_at)} ~ {back}, {_until(row, upto, s)}분"],
            "-# - 정규 시간 내 ZEP 입실 또는 카메라를 켠 상태가 확인되지 않으면 미입실로 간주해 "
            "외출·조퇴·결석 처리가 가능합니다.",
        )
    if h.type is HistoryType.EARLY_EXIT:
        out = row.started_at if row is not None else h.occurred_at
        return ([f"- ZEP 조기 퇴실 시각: {clock(out)}"], _EARLY_CORRECTION_NOTES)
    if h.type is HistoryType.LATE_CHECKOUT:
        return (
            [
                f"- HRD-Net 퇴실 QR 시각: {clock(h.occurred_at)} "
                f"(퇴실 마감 {clock(s.checkout_deadline)})"
            ],
            "-# - 퇴실 QR은 정규 일정 종료 후 퇴실 마감 시각까지 스캔해야 합니다.",
        )
    if h.type is HistoryType.NO_CHECKOUT:
        return (
            [f"- HRD-Net 퇴실 QR: 퇴실 마감({clock(s.checkout_deadline)})까지 기록 없음"],
            "-# - 퇴실 QR 스캔이 없으면 출석으로 인정되지 않을 수 있습니다.",
        )
    if h.type is HistoryType.NO_PARTICIPATION:
        return (["- 정규 일정 중 ZEP 입실 + 카메라 ON 기록 없음"], _PARTICIPATION_NOTE)
    return ([f"- {TYPE_LABELS[h.type]} 시각: {clock(h.occurred_at)}"], "")


_EARLY_CORRECTION_NOTES = (
    "-# - 출석 관리 규정에 의하면 HRD-Net 입퇴실 QR 스캔을 정상적으로 진행하더라도, 점심시간 및 "
    "휴식시간을 제외한 정규 시간 내 ZEP 입실 또는 카메라를 켠 상태가 확인되지 않으면 "
    "정상훈련 참여로 보기 어려워 미입실로 간주하고 미입실 시간에 따라 결석, 외출, 조퇴 처리가 "
    "가능합니다.\n" + _PARTICIPATION_NOTE
)


def released_notice(rows: Sequence[IntervalRow]) -> str:
    """경고 취소로 '외출 예정'이 풀린 휴식 초과 건 안내 (T63 ⑩). 없으면 빈 문자열."""
    if not rows:
        return ""
    lines = "\n".join(
        f"- {_short_day(r.started_at)} {clock(r.started_at)} ~ "
        f"{clock(r.ended_at) if r.ended_at else '현재'} ({r.minutes}분)"
        for r in sorted(rows, key=lambda r: r.started_at)
    )
    return (
        "이번 경고 취소로 앞서 외출 처리 예정으로 안내드린 아래 휴식 초과 건은 외출 처리 예정이 "
        "취소됩니다.\n" + lines + "\n\n"
    )


def clock(at: datetime) -> str:
    return at.astimezone(KST).strftime("%H:%M")


def day_label(day: date) -> str:
    """'2026.12.16 (수)'."""
    return f"{day:%Y.%m.%d} ({WEEKDAYS[day.weekday()]})"


def _short_day(at: datetime) -> str:
    day = at.astimezone(KST).date()
    return f"{day:%m.%d} ({WEEKDAYS[day.weekday()]})"


def _day_values(day: date) -> dict[str, str]:
    return {"날짜": day.strftime("%Y.%m.%d"), "요일": f"({WEEKDAYS[day.weekday()]})"}


def _base(day: date, schedule: DaySchedule) -> dict[str, str]:
    return {**_day_values(day), "1회 휴식 제한": str(_minutes_of(schedule.break_limit))}


def _minutes_of(value: timedelta) -> int:
    return int(value // timedelta(minutes=1))


def _allowance(ctx: DmContext) -> int:
    return _minutes_of(ctx.schedule.daily_break_allowance(ctx.ready_at))


def _until(row: IntervalRow, at: datetime, schedule: DaySchedule) -> int:
    """`at`까지의 구간 분 (닫힌 구간은 저장된 분)."""
    if row.started_at >= at:
        return 0
    if row.ended_at is not None and row.ended_at <= at:
        return row.minutes
    return minutes(schedule.counted(row.started_at, at))


def _is_break(row: IntervalRow) -> bool:
    return row.kind is BreakKind.CAMERA_OFF or row.counted_as_break


def _break_total(ctx: DmContext, at: datetime) -> int:
    """`at`까지의 하루 휴식 합계 (카메라 OFF + 휴식으로 본 ZEP 퇴실)."""
    return sum(_until(r, at, ctx.schedule) for r in ctx.intervals if _is_break(r))


def _late_minutes(ctx: DmContext, at: datetime) -> int:
    ready, s = ctx.ready_at, ctx.schedule
    if ready is None:
        return minutes(s.counted(s.start, at))
    return minutes(s.counted(s.start, min(ready, at)))


def _absent(ctx: DmContext, at: datetime) -> int:
    """미참여 시간 = 시작 ~ 준비 전 + 모든 구간 (수업 시간 안, T61 ⑦)."""
    rows = sum(_until(r, at, ctx.schedule) for r in ctx.intervals)
    return _late_minutes(ctx, at) + rows


def _training(ctx: DmContext) -> int:
    return _minutes_of(ctx.schedule.training_time)


def _low(ctx: DmContext, at: datetime) -> bool:
    """참여 시간이 소정훈련시간의 절반 미만 (미참여가 절반보다 큼)."""
    return _absent(ctx, at) * 2 > _training(ctx)


def _participation(ctx: DmContext, at: datetime) -> dict[str, str]:
    absent, training = _absent(ctx, at), _training(ctx)
    return {
        "미참여 시간": str(absent),
        "참여 시간": str(max(0, training - absent)),
        "소정 훈련 시간": str(training),
    }


def exit_result(check: HistoryRecord, row: IntervalRow) -> str:
    """'ZEP 퇴실 제한 초과' 구간의 처리 결과 (근거 목록, T62 ⑦)."""
    if check.check_status is CheckStatus.PENDING:
        return "확인 대기"
    if check.check_result is CheckResult.CORRECTION_REQUESTED:
        return "출결 정정 완료"
    if row.counted_as_break:
        return "휴식 처리 + 경고" if row.over_limit_seq is not None else "휴식 처리"
    return "휴식에 넣지 않음"


def evidence(ctx: DmContext, at: datetime) -> str:
    """'훈련 참여 시간 절반 미만' 근거 목록. 시간순, 빈 묶음은 뺀다."""
    s = ctx.schedule
    late, breaks, returns, gone = [], [], [], []
    late_min = _late_minutes(ctx, at)
    if ctx.ready_at is not None and late_min > 0:
        late.append(f"{clock(ctx.ready_at)} 입실 완료 ({late_min}분)")
    for r in sorted(ctx.intervals, key=lambda r: r.started_at):
        if r.started_at >= at:
            continue
        n = _until(r, at, s)
        open_ = r.ended_at is None or r.ended_at > at
        start = clock(r.started_at)
        if r.kind is BreakKind.CAMERA_OFF:
            end = "현재" if open_ else clock(r.ended_at)  # type: ignore[arg-type]  # 닫힘
            breaks.append(f"{start} ~ {end} 휴식 ({n}분)")
        elif open_:
            gone.append(f"{start} 퇴실 ~ 현재 ({n}분)")
        elif r.end is None or r.ended_at is None:
            gone.append(f"{start} 퇴실 ({n}분)")  # 돌아오지 않고 닫힘 (수업 종료 등)
        elif r.id in ctx.exit_checks:
            result = exit_result(ctx.exit_checks[r.id], r)
            returns.append(f"{start}(퇴실) ~ {clock(r.ended_at)}(복귀) ({n}분, {result})")
        else:
            breaks.append(f"{start} ~ {clock(r.ended_at)} 휴식 ({n}분, ZEP 퇴실)")
    groups = (
        ("지각 입실 내역", late),
        ("휴식 내역", breaks),
        ("ZEP 중도 퇴실 후 재입실 내역 (운영진 확인 후 휴식 또는 외출 처리)", returns),
        ("ZEP 중도 퇴실 후 미입실 내역", gone),
    )
    return "\n\n".join(
        f"- {title}\n" + "\n".join(f"  - {line}" for line in lines)
        for title, lines in groups
        if lines
    )


def sample_values(template: DmTemplate, schedule: DaySchedule) -> dict[str, str]:
    """시험 DM 예시 값 (그 기수 설정 기준, T62 ⑥)."""
    s = schedule
    limit = _minutes_of(s.break_limit)
    late = s.late_entry_from + timedelta(minutes=24)
    rest = s.start + timedelta(minutes=62)
    values = _base(s.day, s)
    training = _training_of(s)
    back = clock(rest + timedelta(minutes=38))
    values.update(
        {
            "1일 휴식 제한": str(_minutes_of(s.daily_break_allowance(None))),
            "시각": clock(s.zep_grace_deadline),
            "ZEP 입실 시각": clock(late),
            "남은 휴식 시간": str(_minutes_of(s.daily_break_allowance(late))),
            "휴식 시작 시각": clock(rest),
            "휴식 종료 시각": clock(rest + timedelta(minutes=limit - 5)),
            "경과 시간": str(limit + 1),
            "이번달 기존 경고 횟수": "1",
            "이번달 경고 횟수 합계": "2",
            "휴식 시간 합계": str(_minutes_of(s.daily_break_allowance(None)) + 3),
            "미참여 시간": str(training // 2 + 10),
            "참여 시간": str(training - training // 2 - 10),
            "소정 훈련 시간": str(training),
            "퇴실 시각": clock(s.end - timedelta(minutes=90)),
            "근거목록": (
                f"- 지각 입실 내역\n  - {clock(late)} 입실 완료 "
                f"({_minutes_of(late - s.start)}분)\n\n"
                f"- 휴식 내역\n  - {clock(rest)} ~ {back} 휴식 (38분)"
            ),
        }
    )
    if template in (DmTemplate.BREAK_OVER_FIRST, DmTemplate.BREAK_OVER_REPEAT):
        values["시각"] = clock(rest)
    if template is DmTemplate.BREAK_OVER_FIRST:
        values["이번달 기존 경고 횟수"], values["이번달 경고 횟수 합계"] = "0", "1"
    if template is DmTemplate.EARLY_LEAVE:
        values["참여 시간"] = str(training - 90)
        values["미참여 시간"] = "90"
    if template in _CHECK_TEMPLATES:
        values.update(_check_samples(template, s, limit))
    if template in _CORRECTION_TEMPLATES:
        values.update(_correction_samples(s, limit))
    return values


_CORRECTION_TEMPLATES = frozenset(
    {
        DmTemplate.CORRECTION_CREATED,
        DmTemplate.CORRECTION_CHANGED,
        DmTemplate.CORRECTION_CANCELED,
    }
)


def _correction_samples(s: DaySchedule, limit: int) -> dict[str, str]:
    """정정 예시: 1회 휴식 초과를 외출로 정정, 다음 날 처리한 것처럼."""
    over = s.start + timedelta(hours=2)
    spent = limit + 8
    return {
        **_day_values(s.day + timedelta(days=1)),
        "사유 발생일": day_label(s.day),
        "이력 이름": TYPE_LABELS[HistoryType.BREAK_OVER_LIMIT],
        REQUEST_KEY: "외출",
        PREVIOUS_KEY: "지각 (입실 " + clock(s.start + timedelta(minutes=35)) + ")",
        "유형별 줄": (
            f"- 휴식 소요 시간: {clock(over)} ~ {clock(over + timedelta(minutes=spent))}, "
            f"{spent}분\n- 이번 달 경고 누적: 2회"
        ),
        "유형별 규정 각주": (
            f"-# - 1회 휴식 제한({limit}분) 초과 시 경고 1회, 월 2회 누적 시 외출 처리될 수 "
            "있습니다.\n"
        ),
        "사유": "1회 휴식 제한 초과로 인한 경고 2회 누적",
    }


_CHECK_TEMPLATES = frozenset(
    {
        DmTemplate.BREAK_TREATED,
        DmTemplate.BREAK_WARNED,
        DmTemplate.WARNING_CANCELED,
        DmTemplate.NO_CORRECTION,
    }
)


def _check_samples(template: DmTemplate, s: DaySchedule, limit: int) -> dict[str, str]:
    """처리 결과 예시: 사유 발생일은 그날, 머리는 다음 날 처리한 것처럼."""
    out = s.start + timedelta(hours=4)
    back = out + timedelta(minutes=limit + 15)
    over = s.start + timedelta(hours=2)
    values = {
        **_day_values(s.day + timedelta(days=1)),
        "사유 발생일": day_label(s.day),
        "퇴실 시각": clock(out),
        "재입실 시각": clock(back),
        "재입실 소요 시간": str(limit + 15),
        "퇴실 시간": str(limit + 15),
        "남은 휴식 시간": "20",
        "이번달 경고 횟수 합계": "2",
        "휴식 시작 시각": clock(over),
        "휴식 종료 시각": clock(over + timedelta(minutes=limit + 8)),
        "사유": "네트워크 장애로 확인되어 운영진이 처리했습니다.",
        "이력 이름": TYPE_LABELS[HistoryType.ZEP_LATE_ENTRY],
        "발생 시각": clock(s.start + timedelta(minutes=35)),
        PREDICTED_KEY: "지각",
        RELEASED_KEY: "",
    }
    if template is DmTemplate.BREAK_WARNED:
        values["외출 예정 안내"] = (
            f"이번 달 경고 누적 2회로 출석 관리 규정에 따라 {values['사유 발생일']} 출석이 "
            "외출로 처리될 예정입니다.\n"
        )
    if template is DmTemplate.WARNING_CANCELED:
        values["이번달 경고 횟수 합계"] = "1"
        values[RELEASED_KEY] = (
            "이번 경고 취소로 앞서 외출 처리 예정으로 안내드린 아래 휴식 초과 건은 외출 처리 "
            f"예정이 취소됩니다.\n- {_short_day(over)} {clock(over)} ~ "
            f"{clock(over + timedelta(minutes=limit + 8))} ({limit + 8}분)\n\n"
        )
    return values


def _training_of(schedule: DaySchedule) -> int:
    return _minutes_of(schedule.training_time)

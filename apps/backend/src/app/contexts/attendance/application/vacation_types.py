"""휴가 신청이 쓰는 학사 정보 (decisions V2). `app.composition.attendance_cohorts`가 채운다."""

import uuid
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class VacationStudent:
    """그 기수 명단의 본인 수강 등록."""

    student_id: uuid.UUID
    name: str
    birth_date: date | None
    enrolled: bool  # 수강 중


@dataclass(frozen=True, slots=True)
class VacationCohort:
    cohort_id: uuid.UUID
    opening: date  # 기수 개강일
    closing: date  # 기수 종료일
    course_name: str  # PDF 훈련과정: HRD 과정 이름, 없으면 과정 이름 (V2)
    cohort_number: int  # PDF 차수: HRD 회차, 없으면 기수

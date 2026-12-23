"""외출 처리 대상 휴식 (decisions T88·T94 ④).

경고 처리한 1회 초과 휴식 중 그달 결정 순서(결정 시각·id)로 2번째 이상인 휴식이다.
히스토리로 따로 남기지 않고 휴식 행에서 계산한다. 발송 큐·종료 요약·실시간 현황이 같이 쓴다.
"""

_OUTING_BREAKS = """
(SELECT b.id, b.cohort_id, b.student_id, b.attend_date, b.decided_at,
        count(*) OVER (PARTITION BY b.student_id ORDER BY b.decided_at, b.id) AS month_n
 FROM attendance_breaks b
 WHERE b.warning_decision = 'WARNED'
   AND b.attend_date >= date_trunc('month', __DAY__::date)::date
   AND b.attend_date <= __DAY__::date)
"""


def outing_breaks_sql(day: str) -> str:
    """`day`(SQL 매개변수, 예: `$1`)가 속한 달의 그날까지 경고 처리 휴식에 그달 경고
    순번(`month_n`)을 붙인 부분 쿼리. 외출 처리 대상은 `month_n >= 2`."""
    return _OUTING_BREAKS.replace("__DAY__", day)

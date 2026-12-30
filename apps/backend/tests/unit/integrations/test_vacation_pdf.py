"""휴가신청서 PDF와 서명 이미지 확인 (VA-2, decisions V3·V13)."""

import io
from datetime import date

import pytest
from PIL import Image

from app.integrations.pdf.vacation_form import (
    VacationForm,
    download_name,
    form_rows,
    is_png,
    render_vacation_form,
    signature_box,
)

pytestmark = pytest.mark.unit


def _image(size: tuple[int, int], fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA" if fmt == "PNG" else "RGB", size).save(buffer, fmt)
    return buffer.getvalue()


def test_is_png() -> None:
    assert is_png(_image((300, 150)))
    assert is_png(_image((2000, 2000)))
    assert not is_png(_image((2001, 10)))  # 너무 큰 이미지
    assert not is_png(_image((10, 10), "GIF"))
    assert not is_png(b"\x89PNG\r\n\x1a\n" + b"broken")
    assert not is_png(b"")


def test_render_and_file_name() -> None:
    form = VacationForm(
        name="김오즈",
        birth_date=date(1999, 3, 7),
        course_name="초격차 캠프  프론트엔드 코스",
        cohort_number=17,
        start_date=date(2027, 1, 5),
        end_date=date(2027, 1, 6),
        day_count=2,
        reason="개인 사정으로 인한 휴가 " * 20,  # 길면 줄을 바꾸고 글자를 줄인다
        written_on=date(2027, 1, 4),
        signature_png=_image((300, 150)),
    )
    pdf = render_vacation_form(form)
    assert pdf.startswith(b"%PDF-")
    assert pdf.rstrip().endswith(b"%%EOF")
    assert (
        download_name(
            start=form.start_date, course_name=form.course_name, cohort_number=17, name="김오즈"
        )
        == "20270105_초격차 캠프 프론트엔드 코스_17기_김오즈_휴가신청서.pdf"
    )


def test_signature_box_sits_on_seal_without_covering_name() -> None:
    """서명은 '(인)' 자리에 조금 위로, 이름을 가리지 않고 표 밖으로 나가지 않는다 (V20 ⑤)."""
    for name in ("김오즈", "남궁오즈오즈"):
        border = 523.0
        box = signature_box(name, 100.0, border)
        assert box.x > box.name_end  # 이름 끝보다 오른쪽에서 시작
        assert box.x + box.width < border  # 테두리 안
        assert box.width > 40
        assert box.y + box.height / 2 > 100.0 + 4  # 글자 가운데보다 위


def test_form_rows_cohort_round() -> None:
    """차수는 'N 차수' (HRD 회차, V20 ⑤)."""
    form = VacationForm(
        name="김오즈",
        birth_date=date(1999, 3, 7),
        course_name="과정",
        cohort_number=7,
        start_date=date(2027, 1, 5),
        end_date=date(2027, 1, 6),
        day_count=2,
        reason="병원",
        written_on=date(2027, 1, 4),
        signature_png=_image((300, 150)),
    )
    assert form_rows(form) == [
        ("성명", "김오즈"),
        ("생년월일", "99.03.07"),
        ("훈련과정", "과정"),
        ("차수", "7 차수"),
        ("휴가 신청일", "2027.01.05 ~ 2027.01.06(2일)"),
    ]

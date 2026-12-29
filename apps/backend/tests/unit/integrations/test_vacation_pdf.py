"""휴가신청서 PDF와 서명 이미지 확인 (VA-2, decisions V3·V13)."""

import io
from datetime import date

import pytest
from PIL import Image

from app.integrations.pdf.vacation_form import (
    VacationForm,
    download_name,
    is_png,
    render_vacation_form,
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

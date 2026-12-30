"""휴가신청서 PDF (decisions V3). 원본 vacation 앱의 A4 한 장 양식을 reportlab으로 그린다.

- 글꼴: Noto Sans KR Regular·Bold (SIL OFL 1.1, `fonts/OFL.txt`). 처음 쓸 때 한 번 등록한다.
- 양식: 머리글 '■ 넥스트러너스 - 휴가신청서', 제목 '휴가신청서', 표(성명·생년월일·훈련과정·차수·
  휴가 신청일·신청 사유), 신청 문구, 작성일, '신청자: 이름 (인)' + 서명 이미지.
- 동기 함수다. 이벤트 루프에서는 `asyncio.to_thread`로 부른다.
"""

import io
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path

from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

_FONT_DIR = Path(__file__).parent / "fonts"
REGULAR = "NotoSansKR"
BOLD = "NotoSansKR-Bold"

_CM = 72 / 2.54
_MARGIN = 2.54 * _CM
_LINE = 1.5
_ROW = 30.0
_REASON_ROW = 80.0
_SIGN_HEIGHT = 36.0  # 서명 칸 높이 (글자 높이의 약 3배)
_SIGN_LIFT = 9.0  # (인) 가운데보다 올리는 거리
_SIGN_GAP = 2.0  # 이름 끝·표 테두리와 띄우는 거리


@cache
def _register_fonts() -> None:
    pdfmetrics.registerFont(TTFont(REGULAR, str(_FONT_DIR / "NotoSansKR-Regular.ttf")))
    pdfmetrics.registerFont(TTFont(BOLD, str(_FONT_DIR / "NotoSansKR-Bold.ttf")))


@dataclass(frozen=True, slots=True)
class VacationForm:
    name: str
    birth_date: date | None
    course_name: str  # HRD 훈련과정 이름 (없으면 과정 이름)
    cohort_number: int  # HRD 회차 (없으면 기수)
    start_date: date
    end_date: date
    day_count: int  # 휴가로 쓰는 훈련일 수
    reason: str
    written_on: date
    signature_png: bytes


def _dot(day: date) -> str:
    return f"{day.year}.{day.month:02d}.{day.day:02d}"


def _birth(day: date | None) -> str:
    return f"{day.year % 100:02d}.{day.month:02d}.{day.day:02d}" if day else ""


def download_name(*, start: date, course_name: str, cohort_number: int, name: str) -> str:
    """원본과 같은 파일 이름: YYYYMMDD_과정_N기_이름_휴가신청서.pdf"""
    course = " ".join(course_name.split())
    return f"{start:%Y%m%d}_{course}_{cohort_number}기_{name}_휴가신청서.pdf"


def is_png(data: bytes) -> bool:
    """서명 이미지가 열 수 있는 PNG인지 (크기는 2,000×2,000px까지)."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "PNG" or image.width > 2000 or image.height > 2000:
                return False
            image.verify()
    except (OSError, ValueError, Image.DecompressionBombError):
        return False
    return True


def _fit(text: str, font: str, size: float, width: float) -> float:
    """폭에 맞게 글자 크기를 줄인다 (최소 8pt)."""
    while size > 8 and pdfmetrics.stringWidth(text, font, size) > width:
        size -= 0.5
    return size


def _spaced_width(text: str, font: str, size: float, space: float) -> float:
    return float(pdfmetrics.stringWidth(text, font, size)) + space * (len(text) - 1)


def _draw_spaced(
    pdf: Canvas, x: float, y: float, text: str, font: str, size: float, space: float
) -> None:
    """글자 사이를 띄워 그린다 (캔버스의 글자 간격 상태를 바꾸지 않게 한 글자씩)."""
    pdf.setFont(font, size)
    for char in text:
        pdf.drawString(x, y, char)
        x += pdfmetrics.stringWidth(char, font, size) + space


def form_rows(form: VacationForm) -> list[tuple[str, str]]:
    """표의 (항목, 값). 값은 칸 가운데에 그린다 (V20 ⑤)."""
    return [
        ("성명", form.name),
        ("생년월일", _birth(form.birth_date)),
        ("훈련과정", form.course_name),
        ("차수", f"{form.cohort_number} 차수"),
        (
            "휴가 신청일",
            f"{_dot(form.start_date)} ~ {_dot(form.end_date)}({form.day_count}일)",
        ),
    ]


@dataclass(frozen=True, slots=True)
class SignatureBox:
    """서명 이미지를 넣는 칸 (왼쪽 아래 기준, pt)."""

    x: float
    y: float
    width: float
    height: float
    name_end: float  # 신청자 이름이 끝나는 x


def signer_x(name: str, border: float) -> float:
    """'신청자: 이름 (인)' 줄의 시작 x (테두리 20pt 안쪽에서 끝난다)."""
    _register_fonts()
    return border - 20 - _spaced_width(f"신청자: {name} (인)", REGULAR, 12, 3)


def signature_box(name: str, signer_y: float, border: float) -> SignatureBox:
    """'(인)' 자리에 조금 위로 올린 서명 칸 (V20 ⑤).

    칸은 신청자 이름 끝 ~ 표 오른쪽 테두리라 이름을 가리지 않고, 가운데는 (인) 가운데와 거의 같다.
    """
    name_end = signer_x(name, border) + _spaced_width(f"신청자: {name}", REGULAR, 12, 3)
    left = name_end + _SIGN_GAP
    right = border - _SIGN_GAP
    center_y = signer_y + 4 + _SIGN_LIFT
    return SignatureBox(
        x=left,
        y=center_y - _SIGN_HEIGHT / 2,
        width=right - left,
        height=_SIGN_HEIGHT,
        name_end=name_end,
    )


def render_vacation_form(form: VacationForm) -> bytes:
    _register_fonts()
    buffer = io.BytesIO()
    width, height = A4
    pdf = Canvas(buffer, pagesize=A4)
    pdf.setTitle(
        download_name(
            start=form.start_date,
            course_name=form.course_name,
            cohort_number=form.cohort_number,
            name=form.name,
        ).removesuffix(".pdf")
    )

    left, right = _MARGIN, width - _MARGIN
    table_width = right - left
    label_width = table_width / 4
    value_x = left + label_width

    rows = form_rows(form)
    description = 80 + 3.096 * _CM + 80 + 16 + 80 + 44
    table_height = _ROW * len(rows) + _REASON_ROW + description
    block = 11 + 11 + 28 + 22 + table_height  # 머리글 + 제목 + 표
    top = height - (height - block) / 2

    # 머리글·제목
    pdf.setFont(REGULAR, 11)
    pdf.drawString(left, top - 11, "■ 넥스트러너스 - 휴가신청서")
    title_width = _spaced_width("휴가신청서", BOLD, 20, 0.3 * _CM)
    _draw_spaced(
        pdf, (width - title_width) / 2, top - 11 - 11 - 20, "휴가신청서", BOLD, 20, 0.3 * _CM
    )

    # 표
    table_top = top - block + table_height
    pdf.setLineWidth(_LINE)
    pdf.rect(left, table_top - table_height, table_width, table_height)
    y = table_top
    for label, value in rows:
        pdf.line(left, y - _ROW, right, y - _ROW)
        pdf.line(value_x, y, value_x, y - _ROW)
        pdf.setFont(REGULAR, 12)
        pdf.drawCentredString(left + label_width / 2, y - _ROW / 2 - 4, label)
        size = _fit(value, REGULAR, 12, table_width - label_width - 16)
        pdf.setFont(REGULAR, size)
        center = value_x + (table_width - label_width) / 2
        pdf.drawCentredString(center, y - _ROW / 2 - size / 3, value)
        y -= _ROW

    # 신청 사유 (가운데, 길면 줄바꿈)
    pdf.line(left, y - _REASON_ROW, right, y - _REASON_ROW)
    pdf.line(value_x, y, value_x, y - _REASON_ROW)
    pdf.setFont(REGULAR, 12)
    pdf.drawCentredString(left + label_width / 2, y - _REASON_ROW / 2 - 4, "신청 사유")
    reason_width = table_width - label_width - 16
    size = 12.0
    lines = simpleSplit(form.reason, REGULAR, size, reason_width)
    while len(lines) * size * 1.3 > _REASON_ROW - 8 and size > 8:
        size -= 0.5
        lines = simpleSplit(form.reason, REGULAR, size, reason_width)
    pdf.setFont(REGULAR, size)
    leading = size * 1.3
    first = y - _REASON_ROW / 2 + (len(lines) - 1) * leading / 2 - size / 3
    center = value_x + (table_width - label_width) / 2
    for index, line in enumerate(lines):
        pdf.drawCentredString(center, first - index * leading, line)
    y -= _REASON_ROW

    # 신청 문구·작성일·신청자
    pdf.setFont(REGULAR, 12)
    y -= 80
    pdf.drawCentredString(
        width / 2, y - 12, "위와 같이 휴가를 신청하오니 승인하여 주시기 바랍니다."
    )
    y -= 3.096 * _CM + 80
    written = form.written_on
    pdf.drawCentredString(
        width / 2, y - 12, f"{written.year}년   {written.month}월   {written.day}일"
    )
    y -= 16 + 80
    signer_text = f"신청자: {form.name} (인)"
    signer_y = y - 14 - 12
    _draw_spaced(pdf, signer_x(form.name, right), signer_y, signer_text, REGULAR, 12, 3)
    box = signature_box(form.name, signer_y, right)
    pdf.drawImage(
        ImageReader(io.BytesIO(form.signature_png)),
        box.x,
        box.y,
        width=box.width,
        height=box.height,
        mask="auto",
        preserveAspectRatio=True,
        anchor="c",
    )

    pdf.showPage()
    pdf.save()
    return buffer.getvalue()

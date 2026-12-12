"""Xuất dữ liệu ra CSV, TXT, Excel (.xlsx) và PDF."""

import csv
import io
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import Gsp6Error

FORMATS = {
    "csv": "text/csv; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}


def columns(config):
    unit = config.unit
    if config.channels == "th":
        return [f"Nhiệt độ ({unit})", "Độ ẩm (%RH)"]
    if config.channels == "tt":
        return [f"Nhiệt độ 1 ({unit})", f"Nhiệt độ 2 ({unit})"]
    return [f"Nhiệt độ ({unit})"]


def filter_records(records, start="", end=""):
    """Lọc theo chuỗi 'YYYY-MM-DD HH:MM[:SS]', để trống là không giới hạn."""
    def stamp(record):
        return f"{record.time:%Y-%m-%d %H:%M:%S}"

    # "~" đứng sau mọi chữ số nên `end` chỉ tới phút vẫn gồm cả các giây trong phút đó.
    return [r for r in records if stamp(r) >= start and (not end or stamp(r) <= end + "~")]


def table(config, records):
    """(tiêu đề, các dòng) dùng chung cho mọi định dạng."""
    names = columns(config)
    rows = []
    for record in records:
        values = [record.value1, record.value2][: len(names)]
        note = ", ".join(filter(None, [record.error, "Dừng" if record.stop else ""]))
        rows.append([record.index, f"{record.time:%Y-%m-%d %H:%M:%S}",
                     *("" if v is None else v for v in values), note])
    return ["STT", "Thời gian", *names, "Ghi chú"], rows


def _delimited(config, records, delimiter) -> str:
    header, rows = table(config, records)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=delimiter, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue()


def _xlsx(config, records) -> bytes:
    """File .xlsx tối thiểu một trang tính, không cần thư viện ngoài."""
    header, rows = table(config, records)

    def cell(value):
        if isinstance(value, (int, float)):
            return f"<c><v>{value}</v></c>"
        return f'<c t="inlineStr"><is><t>{escape(value)}</t></is></c>'

    sheet = "".join(f"<row>{''.join(map(cell, row))}</row>" for row in [header, *rows])
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    package = "http://schemas.openxmlformats.org/package/2006"
    relation = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    content = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    files = {
        "[Content_Types].xml":
            f'<Types xmlns="{package}/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{content}.sheet.main+xml"/>'
            f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{content}.worksheet+xml"/>'
            "</Types>",
        "_rels/.rels":
            f'<Relationships xmlns="{package}/relationships">'
            f'<Relationship Id="rId1" Type="{relation}/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        "xl/workbook.xml":
            f'<workbook xmlns="{main}" xmlns:r="{relation}"><sheets>'
            '<sheet name="Du lieu" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels":
            f'<Relationships xmlns="{package}/relationships">'
            f'<Relationship Id="rId1" Type="{relation}/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        "xl/worksheets/sheet1.xml":
            f'<worksheet xmlns="{main}"><cols><col min="2" max="2" width="20" customWidth="1"/>'
            '<col min="3" max="4" width="16" customWidth="1"/></cols>'
            f"<sheetData>{sheet}</sheetData></worksheet>",
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in files.items():
            archive.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + body)
    return out.getvalue()


def render(kind: str, config, records) -> bytes:
    if kind == "csv":
        return _delimited(config, records, ",").encode("utf-8-sig")  # BOM cho Excel
    if kind == "txt":
        return _delimited(config, records, "\t").encode("utf-8-sig")
    if kind == "xlsx":
        return _xlsx(config, records)
    if kind == "pdf":
        from .report import build_pdf

        return build_pdf(config, records)
    raise Gsp6Error(f"Định dạng không hỗ trợ: {kind}. Dùng: {', '.join(FORMATS)}")


def write(path, config, records) -> None:
    """Chọn định dạng theo đuôi file."""
    Path(path).write_bytes(render(Path(path).suffix.lstrip(".").lower(), config, records))


def write_csv(path, config, records) -> None:
    Path(path).write_bytes(render("csv", config, records))

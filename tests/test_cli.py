import json

from formpilot.cli import main
from tests.conftest import CMS_855I


def test_inspect_prints_outline(capsys):
    assert main(["inspect", str(CMS_855I)]) == 0
    out = capsys.readouterr().out
    assert "26 pages, 513 fields (344 text, 167 checkbox, 2 signature)" in out
    assert "  B. PRACTICE LOCATION INFORMATION  [p13-14, 27 fields, +12 cont.]  <copyable>" in out
    assert "4/E#table1: table_row, 12 slots x 4 fields, p16" in out
    assert "23 Yes/No pairs" in out


def test_inspect_writes_json(tmp_path, capsys):
    out = tmp_path / "cms.json"
    assert main(["inspect", str(CMS_855I), "--json", str(out)]) == 0
    data = json.loads(out.read_text())
    assert len(data["fields"]) == 513
    assert data["fingerprint"].startswith("v1:")


def test_rejects_pdf_without_fields(tmp_path, capsys):
    import pymupdf

    flat = tmp_path / "flat.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "no fields here")
    doc.save(flat)
    assert main(["inspect", str(flat)]) == 2
    assert "no fillable form fields" in capsys.readouterr().err

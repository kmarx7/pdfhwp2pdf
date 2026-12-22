"""HWPX(OWPML) 입력: 같은 HWP 5 IR 경로로 변환하고 컨테이너 공격·보호 문서는 거부한다.

샘플은 합성 HWP를 고정 hwp-cli로 HWPX로 바꾼 것이다. 한컴오피스에서 저장한 실제 HWPX의
Word 화면 품질은 이 테스트로 검증하지 않는다.
"""
import hashlib
from io import BytesIO
from pathlib import Path
import zipfile

from docx import Document
from docx.oxml.ns import qn
import pytest

from app.domain.errors import DomainError
from app.engines.hwp.cli import HwpCli
from app.quality.validator import normalized
from app.services.analyzer import FileTypeDetector
from app.services.hwp_analyzer import guard_hwp_family
from app.services.hwpx_container import guard_hwpx_container
from tests.conftest import submit, wait_job
from tests.test_hwp import hwp_samples  # noqa: F401  (session fixture 재사용)
from tests.test_native_web import hello_pdf, native_client, native_submit  # noqa: F401


@pytest.fixture(scope="session")
def hwpx_samples(hwp_samples, tmp_path_factory):  # noqa: F811
    folder = tmp_path_factory.mktemp("synthetic-hwpx")
    cli = HwpCli()
    results = {}
    for name in ("text", "table", "merged", "image", "sections", "colored", "header"):
        target = folder / f"{name}.hwpx"
        cli.run(["convert", str(hwp_samples[name]), "-o", str(target), "--to", "hwpx"], folder)
        results[name] = target
    return results


def rebuild(source: Path, target: Path, change=None, extra=(), encrypt_names=()) -> Path:
    """원본 HWPX 항목을 복사하면서 일부 항목만 바꾼 새 ZIP을 만든다."""
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(target, "w") as output:
        for info in original.infolist():
            data = original.read(info)
            if change:
                data = change(info.filename, data)
                if data is None:
                    continue
            item = zipfile.ZipInfo(info.filename, info.date_time)
            item.compress_type = info.compress_type
            output.writestr(item, data)
        for name, data in extra:
            output.writestr(name, data)
    if encrypt_names:
        mark_encrypted(target, encrypt_names)
    return target


def mark_encrypted(target: Path, names) -> None:
    """zipfile은 쓰기 시 flag를 초기화하므로 중앙 디렉터리의 암호화 비트를 직접 켠다."""
    data = bytearray(target.read_bytes())
    with zipfile.ZipFile(target) as package:
        offset = package.start_dir
    while data[offset:offset + 4] == b"PK\x01\x02":
        name_length = int.from_bytes(data[offset + 28:offset + 30], "little")
        extra_length = int.from_bytes(data[offset + 30:offset + 32], "little")
        comment_length = int.from_bytes(data[offset + 32:offset + 34], "little")
        if data[offset + 46:offset + 46 + name_length].decode() in names:
            data[offset + 8] |= 1
        offset += 46 + name_length + extra_length + comment_length
    target.write_bytes(bytes(data))


@pytest.mark.parametrize("kind", ["text", "table", "merged", "image", "sections", "colored"])
def test_hwpx_converts_to_editable_docx_like_hwp(client, hwp_samples, hwpx_samples, kind):  # noqa: F811
    source = hwpx_samples[kind]
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    response = submit(client, source)
    assert response.status_code == 202, response.text
    assert response.json()["format"] == "hwpx"
    job = wait_job(client, response.json()["job_id"])
    assert job["state"] == "succeeded", job
    assert job["engine"] == {"id": "hwp-cli", "version": "1.3.1"}
    assert any("HWPX" in warning for warning in job["warnings"])
    download = client.get(job["links"]["download"])
    assert download.headers["content-disposition"] == f'attachment; filename="{source.stem}.docx"'
    document = Document(BytesIO(download.content))
    text = normalized("".join(node.text or "" for node in document.element.findall(".//" + qn("w:t"))))
    assert "한글HWP변환12345" in text
    # 같은 문서의 HWP 결과와 본문·표 구조가 같아야 한다.
    reference = wait_job(client, submit(client, hwp_samples[kind]).json()["job_id"])
    assert reference["state"] == "succeeded", reference
    expected = Document(BytesIO(client.get(reference["links"]["download"]).content))
    expected_text = normalized("".join(node.text or "" for node in expected.element.findall(".//" + qn("w:t"))))
    assert text == expected_text
    assert [[cell.text for cell in row.cells] for table in document.tables for row in table.rows] == \
        [[cell.text for cell in row.cells] for table in expected.tables for row in table.rows]
    assert len(document.sections) == len(expected.sections)
    assert len(document.inline_shapes) == len(expected.inline_shapes)
    report = client.get(job["links"]["quality"]).json()
    assert report["source_format"] == "hwpx"
    assert report["metrics"]["character_coverage"]["value"] == 1
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    space = client.app.state.jobs.space(job["job_id"]).path
    assert not (space / "input").exists() and not (space / "work").exists()


def test_hwpx_to_pdf(client, hwpx_samples):
    source = hwpx_samples["image"]
    response = client.post("/api/v1/hwp-pdf/jobs", files={"file": (source.name, source.read_bytes())})
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["state"] == "succeeded", job
    download = client.get(job["links"]["download"])
    assert download.headers["content-type"] == "application/pdf"
    assert download.headers["content-disposition"] == 'attachment; filename="image.pdf"'
    assert client.get(job["links"]["quality"]).json()["source_format"] == "hwpx"


def test_hwpx_native_embedded_with_reference_pdf(native_client, hwp_samples, tmp_path):  # noqa: F811
    import pymupdf
    source = tmp_path / "hello.hwpx"
    HwpCli().run(["convert", str(Path(__file__).parent / "fixtures/hwp/hello_world.hwp"), "-o", str(source), "--to", "hwpx"], tmp_path)
    reference = tmp_path / "hello.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "Hello World!")
        pdf.save(reference)
    job = wait_job(native_client, native_submit(native_client, source, reference).json()["job_id"])
    assert job["state"] == "succeeded", job
    assert job["format"] == "hwpx" and job["engine"]["id"] == "native-pdf-embedded"


def test_hwpx_unsupported_feature_and_extension_mismatch(client, hwp_samples, hwpx_samples):  # noqa: F811
    job = wait_job(client, submit(client, hwpx_samples["header"]).json()["job_id"])
    assert job["state"] == "failed" and job["error"]["code"] == "UNSUPPORTED_FEATURE"
    assert job["error"]["details"]["feature_labels"] == ["머리말"]
    assert submit(client, hwpx_samples["text"], "wrong.hwp").json()["error"]["code"] == "FORMAT_MISMATCH"
    assert submit(client, hwp_samples["text"], "wrong.hwpx").json()["error"]["code"] == "FORMAT_MISMATCH"


def test_zip_that_is_not_hwpx_is_rejected_at_upload(client, tmp_path):
    other = tmp_path / "other.hwpx"
    with zipfile.ZipFile(other, "w") as package:
        package.writestr("[Content_Types].xml", "<Types/>")
    response = submit(client, other)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_DOCUMENT"
    assert "HWPX" in response.json()["error"]["message"]
    unknown = client.post("/api/v1/jobs", files={"file": ("x.pdf", b"not a document" * 10)}).json()["error"]
    assert unknown["message"] == "PDF·HWP·HWPX 문서 형식을 확인할 수 없습니다."


def test_detector_identifies_hwpx(hwpx_samples):
    assert FileTypeDetector().detect(hwpx_samples["text"]) == "hwpx"
    assert guard_hwp_family(hwpx_samples["text"]) == "hwpx"


def test_hwpx_with_mimetype_not_first_is_accepted(client, hwpx_samples, tmp_path):
    """Polaris Office 등은 mimetype을 첫 항목에 두지 않는다. 엔진도 경고만 내고 읽는다."""
    target = tmp_path / "reordered.hwpx"
    with zipfile.ZipFile(hwpx_samples["text"]) as original, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as output:
        entries = sorted(original.infolist(), key=lambda info: info.filename == "mimetype")
        for info in entries:
            output.writestr(info.filename, original.read(info))
    with zipfile.ZipFile(target) as package:
        assert package.infolist()[0].filename != "mimetype"
    assert FileTypeDetector().detect(target) == "hwpx"
    job = wait_job(client, submit(client, target).json()["job_id"])
    assert job["state"] == "succeeded", job


def manifest_with_encryption(name, data):
    if name == "META-INF/manifest.xml":
        return (b'<?xml version="1.0"?><odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
                b'<odf:file-entry odf:full-path="Contents/section0.xml"><odf:encryption-data/></odf:file-entry></odf:manifest>')
    return data


@pytest.mark.parametrize(("case", "code"), [
    ("encrypted_manifest", "PASSWORD_PROTECTED"),
    ("encrypted_entry", "PASSWORD_PROTECTED"),
    ("traversal", "INVALID_DOCUMENT"),
    ("missing_section", "INVALID_DOCUMENT"),
    ("dtd_entity", "INVALID_DOCUMENT"),
    ("broken_xml", "INVALID_DOCUMENT"),
    ("wrong_mimetype", "FORMAT_MISMATCH"),
])
def test_hwpx_container_guard_rejects_unsafe_packages(hwpx_samples, tmp_path, case, code):
    source = hwpx_samples["text"]
    target = tmp_path / f"{case}.hwpx"
    if case == "encrypted_manifest":
        rebuild(source, target, manifest_with_encryption)
    elif case == "encrypted_entry":
        rebuild(source, target, encrypt_names={"Contents/section0.xml"})
    elif case == "traversal":
        rebuild(source, target, extra=[("../escape.txt", b"x")])
    elif case == "missing_section":
        rebuild(source, target, lambda name, data: None if name.startswith("Contents/section") else data)
    elif case == "dtd_entity":
        rebuild(source, target, lambda name, data: (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
                                                    if name == "Contents/section0.xml" else data))
    elif case == "broken_xml":
        rebuild(source, target, lambda name, data: data[: len(data) // 2] if name == "Contents/section0.xml" else data)
    elif case == "wrong_mimetype":
        rebuild(source, target, lambda name, data: b"application/zip" if name == "mimetype" else data)
    with pytest.raises(DomainError) as error:
        guard_hwpx_container(target)
    assert error.value.code == code


def test_hwpx_decompression_limits(hwpx_samples, tmp_path, monkeypatch):
    import app.services.hwpx_container as container
    monkeypatch.setattr(container, "MAX_ENTRY", 1000)
    with pytest.raises(DomainError) as error:
        guard_hwpx_container(hwpx_samples["table"])
    assert error.value.code == "ARCHIVE_LIMIT_EXCEEDED"
    monkeypatch.undo()
    bomb = tmp_path / "bomb.hwpx"
    rebuild(hwpx_samples["text"], bomb, extra=[("BinData/zero.bin", b"\0" * (3 * 1024 * 1024))])
    with zipfile.ZipFile(bomb) as package:
        assert package.getinfo("BinData/zero.bin").compress_type == zipfile.ZIP_STORED
    # 저장(무압축) 항목은 압축률 검사에 걸리지 않는다. deflate로 만든 폭탄은 거부한다.
    guard_hwpx_container(bomb)
    deflated = tmp_path / "deflated.hwpx"
    with zipfile.ZipFile(hwpx_samples["text"]) as original, zipfile.ZipFile(deflated, "w") as output:
        for info in original.infolist():
            output.writestr(info, original.read(info))
        output.writestr("BinData/zero.bin", b"\0" * (3 * 1024 * 1024), compress_type=zipfile.ZIP_DEFLATED)
    with pytest.raises(DomainError) as error:
        guard_hwpx_container(deflated)
    assert error.value.code == "ARCHIVE_LIMIT_EXCEEDED"


def bordered_hwpx(hwp_samples, folder: Path, sides: dict[int, int]) -> Path:  # noqa: F811
    """table 샘플 첫 셀의 테두리 선 종류만 바꾼 HWPX를 엔진으로 만든다."""
    import json
    cli = HwpCli()
    model_path = folder / "model.json"
    cli.run(["convert", str(hwp_samples["table"]), "-o", str(model_path), "--embed-bin"], folder)
    model = json.loads(model_path.read_text())
    table = next(control["Table"] for section in model["sections"] for para in section["paragraphs"]
                 for control in para["controls"] if "Table" in control)
    fill = model["header"]["border_fills"][table["cells"][0]["border_fill"] - 1]
    for index, line_type in sides.items():
        fill["sides"][index]["line_type"] = line_type
    model_path.write_text(json.dumps(model, ensure_ascii=False))
    hwp, target = folder / "bordered.hwp", folder / "bordered.hwpx"
    cli.run(["new", "--from", str(model_path), "-o", str(hwp)], folder)
    cli.run(["convert", str(hwp), "-o", str(target), "--to", "hwpx"], folder)
    return target


def test_hwpx_dashed_and_compound_borders_become_word_equivalents(client, hwp_samples, tmp_path):  # noqa: F811
    # sides 순서: left, right, top, bottom. 실제 HWPX 9개가 파선(2) 때문에 중단되던 회귀.
    source = bordered_hwpx(hwp_samples, tmp_path, {0: 2, 1: 4, 2: 9, 3: 5})
    job = wait_job(client, submit(client, source).json()["job_id"])
    assert job["state"] == "succeeded", job
    document = Document(BytesIO(client.get(job["links"]["download"]).content))
    borders = document.tables[0].cell(0, 0)._tc.tcPr.find(qn("w:tcBorders"))
    assert {name: borders.find(qn(f"w:{name}")).get(qn("w:val")) for name in ("left", "right", "top", "bottom")} == \
        {"left": "dashed", "right": "dotDash", "top": "thinThickSmallGap", "bottom": "dotDotDash"}
    # HWP 5는 물결선 코드를 그대로 읽으므로 Word 물결선으로 옮긴다.
    hwp = source.with_suffix(".hwp")
    HwpCli().run(["convert", str(source), "-o", str(tmp_path / "wave.json"), "--embed-bin"], tmp_path)
    import json
    model = json.loads((tmp_path / "wave.json").read_text())
    table = next(control["Table"] for section in model["sections"] for para in section["paragraphs"]
                 for control in para["controls"] if "Table" in control)
    model["header"]["border_fills"][table["cells"][0]["border_fill"] - 1]["sides"][3]["line_type"] = 12
    (tmp_path / "wave.json").write_text(json.dumps(model, ensure_ascii=False))
    HwpCli().run(["new", "--from", str(tmp_path / "wave.json"), "-o", str(hwp)], tmp_path)
    job = wait_job(client, submit(client, hwp).json()["job_id"])
    assert job["state"] == "succeeded", job
    document = Document(BytesIO(client.get(job["links"]["download"]).content))
    bottom = document.tables[0].cell(0, 0)._tc.tcPr.find(qn("w:tcBorders")).find(qn("w:bottom"))
    assert bottom.get(qn("w:val")) == "wave"


def test_hwpx_wave_border_is_not_silently_read_as_solid(client, hwpx_samples, tmp_path):
    """고정 엔진의 HWPX 읽기는 WAVE를 실선으로 바꾼다. header.xml에서 직접 감지해 중단한다."""
    import re
    target = tmp_path / "wave.hwpx"

    def wave(name, data):
        if name != "Contents/header.xml":
            return data
        return re.sub(rb'(<hh:leftBorder type=")SOLID', rb"\1WAVE", data)
    rebuild(hwpx_samples["table"], target, wave)
    assert b'type="WAVE"' in zipfile.ZipFile(target).read("Contents/header.xml")
    job = wait_job(client, submit(client, target).json()["job_id"])
    assert job["state"] == "failed"
    assert job["error"]["code"] == "UNSUPPORTED_FEATURE"
    assert job["error"]["details"]["features"] == ["border_line_type_wave"]


def test_hwpx_border_needing_approximation_is_rejected_with_label(client, hwp_samples, tmp_path):  # noqa: F811
    source = bordered_hwpx(hwp_samples, tmp_path, {0: 6})
    job = wait_job(client, submit(client, source).json()["job_id"])
    assert job["state"] == "failed"
    assert job["error"]["code"] == "UNSUPPORTED_FEATURE"
    assert job["error"]["details"] == {"features": ["border_line_type_6"], "feature_labels": ["표 테두리 선 종류"]}

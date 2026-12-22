"""HWPX(OWPML ZIP) 식별과 파서에 넘기기 전 컨테이너 검사.

hwp-cli는 HWPX를 직접 읽는다. 여기서는 엔진에 넘기기 전에 ZIP 폭탄·경로 조작·
암호화·잘못된 XML을 거부해 HWP5 경로의 guard_hwp_container와 같은 수준을 유지한다.
"""
from pathlib import Path, PurePosixPath
import re
import zipfile
import zlib

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from app.domain.errors import DomainError

ZIP_MAGIC = b"PK\x03\x04"
HWPX_MIMETYPE = b"application/hwp+zip"
MAX_ENTRIES = 2000
MAX_ENTRY = 20 * 1024 * 1024
MAX_TOTAL = 200 * 1024 * 1024
MAX_RATIO = 200
SECTION = re.compile(r"Contents/section\d+\.xml")


def mimetype_of(package: zipfile.ZipFile) -> bytes:
    """mimetype 항목 내용. OWPML은 첫 항목을 권장하지만 Polaris Office 등은 다른 위치에 둔다."""
    try:
        info = package.getinfo("mimetype")
    except KeyError:
        return b""
    if info.file_size > 256 or info.flag_bits & 1:
        return b""
    return bounded_read(package, info, 256).strip()


def read_mimetype(source: Path) -> bytes | None:
    """ZIP의 mimetype 항목 내용을 돌려준다. ZIP이 아니면 None."""
    try:
        with zipfile.ZipFile(source) as package:
            return mimetype_of(package)
    except DomainError:
        return b""
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError, NotImplementedError, RuntimeError, zlib.error):
        return None


def is_hwpx(source: Path) -> bool:
    return read_mimetype(source) == HWPX_MIMETYPE


def bounded_read(package: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    """선언 크기를 믿지 않고 실제 압축 해제량을 제한해 읽는다."""
    chunks, size = [], 0
    with package.open(info) as stream:
        while chunk := stream.read(64 * 1024):
            size += len(chunk)
            if size > limit:
                raise DomainError("ARCHIVE_LIMIT_EXCEEDED", "HWPX 내부 항목이 크기 제한을 초과했습니다.", 400)
            chunks.append(chunk)
    return b"".join(chunks)


def unsafe_name(name: str) -> bool:
    path = PurePosixPath(name)
    return (not name or name.startswith(("/", "\\")) or "\\" in name or ":" in path.parts[0]
            or any(part == ".." for part in path.parts))


def guard_hwpx_container(source: Path) -> None:
    try:
        with zipfile.ZipFile(source) as package:
            entries = package.infolist()
            if len(entries) > MAX_ENTRIES:
                raise DomainError("ARCHIVE_LIMIT_EXCEEDED", "HWPX 내부 항목 수가 제한을 초과했습니다.", 400)
            if mimetype_of(package) != HWPX_MIMETYPE:
                raise DomainError("FORMAT_MISMATCH", "ZIP 파일이지만 HWPX 문서는 아닙니다.", 400)
            names = [info.filename for info in entries]
            if len(set(names)) != len(names) or any(unsafe_name(name) for name in names):
                raise DomainError("INVALID_DOCUMENT", "HWPX 내부 경로가 올바르지 않습니다.", 400)
            if any(info.flag_bits & 1 for info in entries):
                raise DomainError("PASSWORD_PROTECTED", "암호화된 HWPX는 변환할 수 없습니다.",
                                  suggestion="원본 작성 도구에서 보호를 해제한 복사본을 준비하세요.")
            encrypted = False
            if "META-INF/manifest.xml" in names:
                manifest = bounded_read(package, package.getinfo("META-INF/manifest.xml"), 1024 * 1024)
                # ODF 방식 암호화 정보가 있으면 본문 XML이 암호문이다.
                encrypted = b"encryption-data" in manifest
            if encrypted:
                raise DomainError("PASSWORD_PROTECTED", "암호화 또는 배포용으로 보호된 HWPX는 변환할 수 없습니다.",
                                  suggestion="원본 작성 도구에서 보호를 해제한 복사본을 준비하세요.")
            if "Contents/header.xml" not in names or not any(SECTION.fullmatch(name) for name in names):
                raise DomainError("INVALID_DOCUMENT", "HWPX 본문 구조가 없습니다.", 400)
            total = 0
            for info in entries:
                if info.is_dir():
                    continue
                if info.file_size > MAX_ENTRY:
                    raise DomainError("ARCHIVE_LIMIT_EXCEEDED", "HWPX 내부 항목이 크기 제한을 초과했습니다.", 400)
                data = bounded_read(package, info, MAX_ENTRY)
                total += len(data)
                if total > MAX_TOTAL:
                    raise DomainError("ARCHIVE_LIMIT_EXCEEDED", "HWPX 압축 해제 총량이 제한을 초과했습니다.", 400)
                if len(data) > 1024 * 1024 and len(data) > MAX_RATIO * max(1, info.compress_size):
                    raise DomainError("ARCHIVE_LIMIT_EXCEEDED", "HWPX 압축률이 비정상적으로 높습니다.", 400)
                if info.filename.endswith(".xml") and (info.filename.startswith("Contents/") or info.filename in {"settings.xml", "version.xml"}):
                    try:
                        # 외부 엔티티·DTD 확장을 거부하는 파서로 형식만 확인한다.
                        ElementTree.fromstring(data, forbid_dtd=True)
                    except (ElementTree.ParseError, DefusedXmlException, ValueError) as exc:
                        raise DomainError("INVALID_DOCUMENT", "HWPX 문서 XML이 손상되었거나 허용되지 않는 구성을 포함합니다.", 400) from exc
    except DomainError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError, NotImplementedError, RuntimeError, EOFError, zlib.error) as exc:
        raise DomainError("INVALID_DOCUMENT", "HWPX 문서 구조를 읽지 못했습니다.", 400) from exc


# 고정 hwp-cli 1.3.1의 HWPX 읽기는 아래 이름만 고유 코드로 옮긴다. WAVE·DOUBLE_WAVE·
# 입체선·알 수 없는 이름은 오류 없이 실선(1)이 되므로 IR만 보면 손실을 알 수 없다.
READER_BORDER_TYPES = {"NONE", "SOLID", "DASH", "DOT", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH",
                       "CIRCLE", "DOUBLE_SLIM", "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM"}
BORDER_SIDES = ("leftBorder", "rightBorder", "topBorder", "bottomBorder")


def border_fill_types(source: Path) -> dict[int, list[str]]:
    """Contents/header.xml의 borderFill id별 좌·우·위·아래 선 종류 이름."""
    with zipfile.ZipFile(source) as package:
        data = bounded_read(package, package.getinfo("Contents/header.xml"), MAX_ENTRY)
    root = ElementTree.fromstring(data, forbid_dtd=True)
    result = {}
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "borderFill":
            continue
        sides = {child.tag.rsplit("}", 1)[-1]: child.get("type", "") for child in element}
        result[int(element.get("id", "0"))] = [sides.get(name, "NONE") for name in BORDER_SIDES]
    return result


def unread_border_types(source: Path, used: set[int]) -> list[str]:
    """사용된 셀 테두리 중 엔진이 실선으로 바꿔 읽는 선 종류 이름."""
    try:
        types = border_fill_types(source)
    except (KeyError, ValueError, zipfile.BadZipFile, ElementTree.ParseError, DefusedXmlException) as exc:
        raise DomainError("INVALID_DOCUMENT", "HWPX 테두리 정의를 읽지 못했습니다.", 400) from exc
    return sorted({name for index in used for name in types.get(index, []) if name not in READER_BORDER_TYPES})

"""로컬 macOS의 고정된 다운로드 폴더만 연다. 요청에서 경로를 받지 않는다."""
import hashlib
from pathlib import Path
import subprocess
import sys

from app.domain.errors import DomainError


def can_open_downloads() -> bool:
    return sys.platform == "darwin" and Path("/usr/bin/open").is_file()


def open_downloads_folder() -> None:
    if not can_open_downloads():
        raise DomainError("DESKTOP_UNAVAILABLE", "다운로드 폴더 열기는 로컬 macOS에서 지원합니다.", 409)
    folder = Path.home() / "Downloads"
    if not folder.is_dir():
        raise DomainError("DOWNLOADS_FOLDER_MISSING", "기본 다운로드 폴더를 찾을 수 없습니다.", 404,
                          suggestion="브라우저의 다운로드 목록에서 저장 위치를 확인하세요.")
    try:
        subprocess.run(["/usr/bin/open", str(folder)], shell=False, check=True, timeout=5,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        raise DomainError("FOLDER_OPEN_FAILED", "다운로드 폴더를 열지 못했습니다.", 503,
                          suggestion="Finder에서 다운로드 폴더를 열거나 브라우저의 다운로드 목록을 확인하세요.") from exc


def downloads_folder() -> Path:
    folder = Path.home() / "Downloads"
    if not can_open_downloads():
        raise DomainError("DESKTOP_UNAVAILABLE", "다운로드 폴더 저장은 로컬 macOS에서 지원합니다.", 409)
    if not folder.is_dir():
        raise DomainError("DOWNLOADS_FOLDER_MISSING", "기본 다운로드 폴더를 찾을 수 없습니다.", 404,
                          suggestion="브라우저 다운로드 버튼으로 결과를 받으세요.")
    return folder.resolve()


def save_to_downloads(source: Path, filename: str, digest: str) -> Path:
    """결과를 다운로드 폴더에 새 파일로 저장한다. 같은 이름이 있으면 덮어쓰지 않고 '이름 (n)'을 쓴다.

    filename은 filenames.make_download_filename으로 정리된 표시 이름이어야 한다(경로 구분자 없음).
    """
    folder = downloads_folder()
    if "/" in filename or filename in {"", ".", ".."}:
        raise DomainError("INVALID_REQUEST", "저장할 파일 이름이 올바르지 않습니다.", 400)
    stem, dot, extension = filename.rpartition(".")
    for number in range(0, 1000):
        name = filename if number == 0 else f"{stem} ({number}){dot}{extension}"
        target = folder / name
        try:
            # 'xb'는 이미 있는 파일(심볼릭 링크 포함)을 열지 않는다. 사용자 파일을 덮어쓰지 않는다.
            with source.open("rb") as reader, target.open("xb") as writer:
                hasher = hashlib.sha256()
                while chunk := reader.read(1024 * 1024):
                    hasher.update(chunk)
                    writer.write(chunk)
        except FileExistsError:
            continue
        except OSError as exc:
            raise DomainError("SAVE_FAILED", "다운로드 폴더에 결과를 저장하지 못했습니다.", 503,
                              suggestion="저장 공간과 폴더 권한을 확인하거나 브라우저 다운로드를 사용하세요.") from exc
        if hasher.hexdigest() != digest:
            target.unlink(missing_ok=True)
            raise DomainError("VALIDATION_FAILED", "저장한 결과 파일의 무결성 확인에 실패했습니다.")
        return target
    raise DomainError("SAVE_FAILED", "같은 이름의 파일이 너무 많아 저장하지 못했습니다.", 409,
                      suggestion="다운로드 폴더를 정리하거나 브라우저 다운로드를 사용하세요.")


def saved_result(path_text: str | None, digest: str | None) -> Path:
    """앱이 저장한 다운로드 폴더의 결과 파일이 그대로 있는지 확인한다."""
    if not path_text:
        raise DomainError("RESULT_NOT_SAVED", "아직 다운로드 폴더에 저장하지 않은 결과입니다.", 409)
    path = Path(path_text)
    folder = downloads_folder()
    if path.parent != folder or path.is_symlink() or not path.is_file():
        raise DomainError("SAVED_FILE_MISSING", "저장한 결과 파일을 찾지 못했습니다. 옮기거나 지웠을 수 있습니다.", 410,
                          suggestion="Finder에서 다운로드 폴더를 확인하거나 브라우저 다운로드로 다시 받으세요.")
    if digest and hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise DomainError("SAVED_FILE_CHANGED", "저장한 뒤 파일 내용이 바뀌어 앱에서 열지 않았습니다.", 409,
                          suggestion="Finder에서 직접 열어 주세요.")
    return path


def open_saved(path: Path, reveal: bool) -> None:
    arguments = ["/usr/bin/open", "-R", str(path)] if reveal else ["/usr/bin/open", str(path)]
    try:
        subprocess.run(arguments, shell=False, check=True, timeout=10,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        raise DomainError("FILE_OPEN_FAILED", "파일을 열지 못했습니다.", 503,
                          suggestion="Word 또는 PDF 앱이 설치되어 있는지 확인하거나 Finder에서 직접 여세요.") from exc

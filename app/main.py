import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import secrets
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.datastructures import UploadFile

from app.api.security import LocalSecurityMiddleware, check_csrf
from app.config import APP_VERSION, Settings
from app.domain.errors import DomainError
from app.engines.pdf.pdf2docx_engine import Pdf2DocxEngine
from app.engines.hwp.hwp_cli_engine import HwpCliEngine
from app.engines.hwp.hwp_pdf_engine import HwpPdfEngine
from app.services.job_service import JobService, output_name
from app.services.filenames import content_disposition, job_download_filename
from app.services.desktop import can_open_downloads, open_downloads_folder, open_saved, save_to_downloads, saved_result

FRONTEND = Path(__file__).parent / "frontend"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class LeasedDownloadResponse(StreamingResponse):
    """연결 중단·전송 지연 시에도 다운로드 lease와 열린 파일을 회수한다."""

    def __init__(self, stream, key: str, service: JobService, output_format="docx", filename=None):
        async def chunks():
            while data := await asyncio.to_thread(stream.read, 64 * 1024):
                yield data

        self.stream = stream
        self.key = key
        self.service = service
        extension = "pdf" if output_format == "pdf" else "docx"
        super().__init__(chunks(), media_type="application/pdf" if extension == "pdf" else DOCX_MIME,
                         headers={"Content-Disposition": content_disposition(filename or f"converted.{extension}", extension),
                                  "Content-Length": str(stream.seek(0, 2))})
        stream.seek(0)

    async def __call__(self, scope, receive, send):
        try:
            async with asyncio.timeout(60):
                await super().__call__(scope, receive, send)
        finally:
            self.stream.close()
            remaining = self.service.leases.get(self.key, 1) - 1
            if remaining > 0:
                self.service.leases[self.key] = remaining
            else:
                # 끝난 다운로드의 lease 항목을 남기지 않는다(작업 수만큼 계속 늘어나지 않게).
                self.service.leases.pop(self.key, None)
            await self.service.cleanup()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    service = JobService(settings)

    @asynccontextmanager
    async def lifespan(app):
        await service.start()
        try:
            yield
        finally:
            await service.close()

    app = FastAPI(title="문서잇 PDF·HWP·HWPX → Word·PDF", version=APP_VERSION, lifespan=lifespan,
                  docs_url=None, redoc_url=None)
    app.state.jobs = service
    app.state.settings = settings
    app.add_middleware(LocalSecurityMiddleware, settings=settings)

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        headers = {"Retry-After": "5"} if exc.code == "QUEUE_FULL" else {}
        return JSONResponse({"error": exc.as_dict(), "request_id": str(uuid4())}, exc.status, headers=headers)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        if exc.status_code == 413:
            error = DomainError("FILE_TOO_LARGE", "업로드 크기 제한을 초과했습니다.", 413)
        else:
            error = DomainError("INVALID_REQUEST", "요청 형식 또는 주소를 확인하세요.", exc.status_code)
        return await domain_error(request, error)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return await domain_error(request, DomainError("INVALID_REQUEST", "작업 주소 또는 요청 형식이 올바르지 않습니다."))

    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        return await domain_error(request, DomainError("INTERNAL_ERROR", "서버 처리 중 오류가 발생했습니다.", 500))

    @app.get("/")
    async def index():
        return FileResponse(FRONTEND / "index.html", media_type="text/html")

    @app.get("/api/v1/health")
    async def health():
        return {"status": "ok", "api_version": "1", "version": APP_VERSION}

    @app.get("/api/v1/session")
    async def session(request: Request):
        token = request.cookies.get("pdfdocx_session") or secrets.token_urlsafe(32)
        response = JSONResponse({"csrf_token": token})
        response.set_cookie("pdfdocx_session", token, httponly=True, samesite="strict", path="/")
        return response

    @app.get("/api/v1/capabilities")
    async def capabilities():
        hwp = HwpCliEngine().probe() | {"ocr": False}
        return {"formats": {"pdf": Pdf2DocxEngine().probe() | {"ocr": False},
                            "hwp": hwp, "hwpx": hwp | {"scope": "hwpx_via_hwp5_ir"}},
                "hwp_pdf": HwpPdfEngine().probe(),
                "limits": {"max_upload_bytes": settings.max_upload_bytes,
                           "max_pages": settings.max_pages, "ttl_seconds": settings.ttl_seconds},
                "desktop": {"open_downloads_folder": can_open_downloads()},
                "native_embedded": {"available": any(folder.is_dir() for folder in settings.native_font_dirs),
                                    "requires_reference_pdf_for_hwp": True, "reference_cache_ttl": settings.native_reference_ttl}}

    @app.get("/api/v1/native/references/{digest}")
    async def native_reference_status(digest: str):
        cached = service.references.lookup(digest)
        return {"available": cached is not None, "pages": cached[1]["pages"] if cached else None,
                "expires_at": cached[1]["expires_at"] if cached else None}

    @app.post("/api/v1/native/jobs", status_code=202)
    async def create_native_job(request: Request):
        check_csrf(request)
        async with request.form(max_files=2, max_fields=0, max_part_size=1024) as form:
            files, references = form.getlist("file"), form.getlist("reference")
            if len(files) != 1 or not isinstance(files[0], UploadFile) or len(references) > 1 or any(not isinstance(item, UploadFile) for item in references) or set(form) - {"file", "reference"}:
                raise DomainError("INVALID_REQUEST", "원본 파일 한 개와 선택한 기준 PDF 한 개만 전송하세요.")
            result = await service.create(files[0], "native_embedded", "off", references[0] if references else None)
            return JSONResponse(result, 202, headers={"Location": result["links"]["self"]})

    @app.post("/api/v1/hwp-pdf/jobs", status_code=202)
    async def create_hwp_pdf_job(request: Request):
        check_csrf(request)
        async with request.form(max_files=1, max_fields=0, max_part_size=1024) as form:
            files = form.getlist("file")
            if len(files) != 1 or not isinstance(files[0], UploadFile) or set(form) != {"file"}:
                raise DomainError("INVALID_REQUEST", "HWP 또는 HWPX 파일 한 개만 선택하세요.")
            result = await service.create(files[0], "hwp_pdf", "off", output_format="pdf")
            return JSONResponse(result, 202, headers={"Location": result["links"]["self"]})

    @app.post("/api/v1/desktop/open-downloads")
    async def open_downloads(request: Request):
        check_csrf(request)
        if await request.body():
            raise DomainError("INVALID_REQUEST", "폴더 열기 요청에는 경로 또는 다른 옵션을 지정할 수 없습니다.", 400)
        await asyncio.to_thread(open_downloads_folder)
        return {"status": "opened", "folder": "downloads"}

    @app.post("/api/v1/jobs", status_code=202)
    async def create_job(request: Request):
        check_csrf(request)
        # 업로드 임시 spool도 요청 종료/거부 시 context manager로 닫는다.
        async with request.form(max_files=1, max_fields=2, max_part_size=1024) as form:
            files = form.getlist("file")
            if len(files) != 1 or not isinstance(files[0], UploadFile):
                raise DomainError("INVALID_REQUEST", "PDF, HWP 또는 HWPX 파일을 한 개 선택하세요.")
            if set(form.keys()) - {"file", "mode", "ocr"} or len(form.getlist("mode")) > 1 or len(form.getlist("ocr")) > 1:
                raise DomainError("INVALID_OPTIONS", "지원하지 않는 요청 필드입니다.")
            result = await service.create(files[0], str(form.get("mode", "balanced")), str(form.get("ocr", "off")))
            return JSONResponse(result, 202, headers={"Location": result["links"]["self"]})

    @app.get("/api/v1/jobs/{job_id}")
    async def get_job(job_id: UUID):
        return service.public(service.get(str(job_id)))

    @app.delete("/api/v1/jobs/{job_id}")
    async def delete_job(job_id: UUID, request: Request):
        check_csrf(request)
        changed = await service.delete(str(job_id))
        return Response(status_code=202 if changed else 204)

    @app.get("/api/v1/jobs/{job_id}/quality")
    async def quality(job_id: UUID):
        job = service.get(str(job_id))
        if job["state"] != "succeeded":
            raise DomainError("RESULT_NOT_READY", "아직 품질 보고서가 준비되지 않았습니다.", 409)
        try:
            return json.loads((service.space(str(job_id)).path / "output/quality.json").read_text())
        except (OSError, ValueError) as exc:
            raise DomainError("RESULT_MISSING", "품질 보고서를 찾지 못했습니다.", 410) from exc

    save_lock = asyncio.Lock()

    async def empty_body(request: Request) -> None:
        check_csrf(request)
        if await request.body():
            raise DomainError("INVALID_REQUEST", "이 요청에는 경로나 다른 옵션을 지정할 수 없습니다.", 400)

    @app.post("/api/v1/jobs/{job_id}/save")
    async def save_result(job_id: UUID, request: Request):
        """결과를 다운로드 폴더에 저장한다. 같은 작업은 한 번만 저장하고 이후에는 그 파일을 알려 준다."""
        await empty_body(request)
        key = str(job_id)
        async with save_lock:
            job = service.get(key)
            if job["state"] != "succeeded":
                raise DomainError("RESULT_NOT_READY", "저장할 수 있는 변환 결과가 없습니다.", 409)
            if job.get("saved_path"):
                try:
                    path = await asyncio.to_thread(saved_result, job["saved_path"], job.get("output_sha256"))
                    return {"saved": True, "filename": path.name, "created": False}
                except DomainError:
                    pass  # 옮기거나 지운 경우 새로 저장한다.
            source = service.space(key).path / "output" / output_name(job)
            # 복사 중 만료 정리가 결과를 지우지 않게 lease를 잡는다.
            service.leases[key] = service.leases.get(key, 0) + 1
            try:
                path = await asyncio.to_thread(save_to_downloads, source, job_download_filename(job), job.get("output_sha256"))
            except FileNotFoundError as exc:
                raise DomainError("RESULT_MISSING", "결과 파일을 찾지 못했습니다.", 410) from exc
            finally:
                remaining = service.leases.get(key, 1) - 1
                if remaining > 0:
                    service.leases[key] = remaining
                else:
                    service.leases.pop(key, None)
            job["saved_path"] = str(path)
            service.persist(job)
            return {"saved": True, "filename": path.name, "created": True}

    async def saved_path_of(job_id: UUID) -> Path:
        job = service.get(str(job_id))
        if job["state"] != "succeeded":
            raise DomainError("RESULT_NOT_READY", "열 수 있는 변환 결과가 없습니다.", 409)
        return await asyncio.to_thread(saved_result, job.get("saved_path"), job.get("output_sha256"))

    @app.post("/api/v1/jobs/{job_id}/open-file")
    async def open_file(job_id: UUID, request: Request):
        await empty_body(request)
        await asyncio.to_thread(open_saved, await saved_path_of(job_id), False)
        return {"status": "opened"}

    @app.post("/api/v1/jobs/{job_id}/show-in-folder")
    async def show_in_folder(job_id: UUID, request: Request):
        await empty_body(request)
        await asyncio.to_thread(open_saved, await saved_path_of(job_id), True)
        return {"status": "opened"}

    @app.get("/api/v1/jobs/{job_id}/download")
    async def download(job_id: UUID):
        key = str(job_id)
        job = service.get(key)
        if job["state"] != "succeeded":
            raise DomainError("RESULT_NOT_READY", "다운로드할 수 있는 변환 결과가 없습니다.", 409)
        path = service.space(key).path / "output" / output_name(job)
        try:
            stream = path.open("rb")
        except OSError as exc:
            raise DomainError("RESULT_MISSING", "결과 파일을 찾지 못했습니다.", 410) from exc
        service.leases[key] = service.leases.get(key, 0) + 1
        return LeasedDownloadResponse(stream, key, service, job.get("output_format", "docx"), job_download_filename(job))

    app.mount("/static", StaticFiles(directory=FRONTEND / "static"), name="static")
    return app


app = create_app()

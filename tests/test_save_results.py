"""결과 자동 저장(다운로드 폴더)과 파일 열기·폴더에서 보기. 실제 홈·Finder는 건드리지 않는다."""
import hashlib

import pytest

import app.services.desktop as desktop
from tests.conftest import submit, wait_job


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    monkeypatch.setattr(desktop.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(desktop, "can_open_downloads", lambda: True)
    calls = []
    monkeypatch.setattr(desktop.subprocess, "run", lambda arguments, **options: calls.append(arguments))
    return home / "Downloads", calls


def post(client, url):
    return client.post(url)


def test_save_creates_file_once_without_overwriting_and_opens(client, samples, fake_home):
    downloads, calls = fake_home
    existing = downloads / f'{samples["text"].stem}.docx'
    existing.write_bytes(b"user file")
    job = wait_job(client, submit(client, samples["text"]).json()["job_id"])
    assert job["state"] == "succeeded" and job["saved_filename"] is None
    base = job["links"]["self"]
    first = post(client, base + "/save").json()
    assert first == {"saved": True, "filename": f'{samples["text"].stem} (1).docx', "created": True}
    assert existing.read_bytes() == b"user file"  # 사용자 파일을 덮어쓰지 않는다.
    saved = downloads / first["filename"]
    assert hashlib.sha256(saved.read_bytes()).hexdigest() == hashlib.sha256(client.get(job["links"]["download"]).content).hexdigest()
    # 같은 작업을 다시 저장하면 새 사본을 만들지 않는다(새로고침·중복 클릭).
    assert post(client, base + "/save").json()["created"] is False
    assert sorted(path.name for path in downloads.iterdir()) == sorted([existing.name, saved.name])
    assert client.get(base).json()["saved_filename"] == saved.name
    assert "saved_path" not in client.get(base).json()
    assert post(client, base + "/open-file").status_code == 200
    assert post(client, base + "/show-in-folder").status_code == 200
    assert calls == [["/usr/bin/open", str(saved.resolve())], ["/usr/bin/open", "-R", str(saved.resolve())]]


def test_open_refuses_moved_or_changed_file_and_resaves(client, samples, fake_home):
    downloads, calls = fake_home
    job = wait_job(client, submit(client, samples["text"]).json()["job_id"])
    base = job["links"]["self"]
    assert post(client, base + "/open-file").json()["error"]["code"] == "RESULT_NOT_SAVED"
    saved = downloads / post(client, base + "/save").json()["filename"]
    saved.write_bytes(b"edited by user")
    response = post(client, base + "/open-file")
    assert response.status_code == 409 and response.json()["error"]["code"] == "SAVED_FILE_CHANGED"
    saved.unlink()
    assert post(client, base + "/show-in-folder").json()["error"]["code"] == "SAVED_FILE_MISSING"
    assert not calls
    # 옮기거나 지운 뒤 저장하면 다시 저장한다.
    assert post(client, base + "/save").json()["created"] is True


def test_save_rejects_unfinished_job_body_and_csrf(client, samples, fake_home):
    job = wait_job(client, submit(client, samples["text"]).json()["job_id"])
    base = job["links"]["self"]
    assert client.post(base + "/save", content=b'{"path": "/etc"}').status_code == 400
    token = client.headers.pop("X-CSRF-Token")
    assert client.post(base + "/save").status_code == 403
    client.headers["X-CSRF-Token"] = token
    assert client.post("/api/v1/jobs/00000000-0000-4000-8000-000000000000/save").status_code == 404


def test_save_unavailable_off_macos(client, samples, monkeypatch):
    monkeypatch.setattr(desktop, "can_open_downloads", lambda: False)
    job = wait_job(client, submit(client, samples["text"]).json()["job_id"])
    response = client.post(job["links"]["self"] + "/save")
    assert response.status_code == 409 and response.json()["error"]["code"] == "DESKTOP_UNAVAILABLE"

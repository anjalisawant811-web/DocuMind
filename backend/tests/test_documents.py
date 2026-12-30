"""Tests for PDF upload validation, storage safety, dedupe, preview, search, and isolation."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.services.pdf_validation import sanitize_filename
from app.services.storage import LocalStorageBackend, StorageError

SAMPLE_PDF_1 = (
    b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n"
    b"%%EOF\n"
)
SAMPLE_PDF_2 = (
    b"%PDF-1.4\n1 0 obj << /Type /Catalog /Info (doc two) >> endobj\n"
    b"%%EOF\n"
)


def _auth_headers(client: TestClient, email: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Test User", "password": "StrongPassword1"},
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_local_storage_blocks_path_traversal(tmp_path: Path) -> None:
    backend = LocalStorageBackend(tmp_path / "uploads")
    with pytest.raises(StorageError):
        backend.resolve_path("../secret.txt")
    with pytest.raises(StorageError):
        backend.resolve_path("user/../../outside.pdf")
    with pytest.raises(StorageError):
        backend.resolve_path("user\\file.pdf")
    with pytest.raises(StorageError):
        backend.resolve_path("user/bad\x00.pdf")


def test_filename_sanitization_strips_directories_and_unsafe_chars() -> None:
    assert sanitize_filename("../../etc/report?.pdf") == "report_.pdf"
    assert sanitize_filename("C:\\Users\\Alice\\My Resume (2026).pdf") == "My Resume (2026).pdf"


def test_upload_requires_authentication(client: TestClient) -> None:
    r = client.post(
        "/api/v1/documents",
        files=[("files", ("sample.pdf", SAMPLE_PDF_1, "application/pdf"))],
    )
    assert r.status_code == 401


def test_multi_pdf_upload_handles_mixed_valid_duplicate_and_invalid(
    client: TestClient, storage_backend: LocalStorageBackend
) -> None:
    headers = _auth_headers(client, "alice@example.com")

    resp = client.post(
        "/api/v1/documents",
        headers=headers,
        files=[
            ("files", ("report_one.pdf", SAMPLE_PDF_1, "application/pdf")),
            ("files", ("fake_malware.pdf", b"MZ\x90\x00NOT_A_PDF", "application/pdf")),
            ("files", ("empty.pdf", b"", "application/pdf")),
            ("files", ("notes.txt", b"plain text", "text/plain")),
        ],
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["accepted_count"] == 1
    assert body["rejected_count"] == 3

    by_name = {item["filename"]: item for item in body["results"]}
    assert by_name["report_one.pdf"]["outcome"] == "accepted"
    assert by_name["fake_malware.pdf"]["error_code"] == "INVALID_PDF_MAGIC"
    assert by_name["empty.pdf"]["error_code"] == "EMPTY_FILE"
    assert by_name["notes.txt"]["error_code"] == "INVALID_EXTENSION"

    doc_id = uuid.UUID(by_name["report_one.pdf"]["document"]["id"])
    assert by_name["report_one.pdf"]["document"]["status"] == "pending"
    assert by_name["report_one.pdf"]["document"]["latest_job"]["current_step"] == "queued"
    assert storage_backend.base_dir.exists()

    # Duplicate upload by same user returns 409.
    dup = client.post(
        "/api/v1/documents",
        headers=headers,
        files=[("files", ("copy_of_report.pdf", SAMPLE_PDF_1, "application/pdf"))],
    )
    assert dup.status_code == 409
    assert dup.json()["duplicate_count"] == 1
    assert dup.json()["results"][0]["error_code"] == "DUPLICATE_DOCUMENT"

    # File persisted under UUID key, not user filename.
    owner_files = list(storage_backend.base_dir.rglob("*.pdf"))
    assert len(owner_files) == 1
    assert owner_files[0].name == f"{doc_id}.pdf"


def test_oversized_pdf_returns_413(client: TestClient) -> None:
    headers = _auth_headers(client, "big@example.com")
    # test_settings sets max_upload_size_mb = 1
    too_big = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 50))
    resp = client.post(
        "/api/v1/documents",
        headers=headers,
        files=[("files", ("huge.pdf", too_big, "application/pdf"))],
    )
    assert resp.status_code == 413
    assert resp.json()["results"][0]["error_code"] == "FILE_TOO_LARGE"


def test_same_pdf_allowed_for_different_users_and_strict_idor_isolation(
    client: TestClient, storage_backend: LocalStorageBackend
) -> None:
    alice = _auth_headers(client, "alice@example.com")
    bob = _auth_headers(client, "bob@example.com")

    alice_up = client.post(
        "/api/v1/documents",
        headers=alice,
        files=[("files", ("alice_private_100%.pdf", SAMPLE_PDF_1, "application/pdf"))],
    )
    bob_up = client.post(
        "/api/v1/documents",
        headers=bob,
        files=[("files", ("bob_copy.pdf", SAMPLE_PDF_1, "application/pdf"))],
    )
    assert alice_up.status_code == 201
    assert bob_up.status_code == 201

    alice_doc_id = alice_up.json()["results"][0]["document"]["id"]
    bob_doc_id = bob_up.json()["results"][0]["document"]["id"]
    assert alice_doc_id != bob_doc_id

    # Bob cannot view metadata, preview content, or delete Alice's document (404, no leak).
    assert client.get(f"/api/v1/documents/{alice_doc_id}", headers=bob).status_code == 404
    assert client.get(f"/api/v1/documents/{alice_doc_id}/content", headers=bob).status_code == 404
    assert client.delete(f"/api/v1/documents/{alice_doc_id}", headers=bob).status_code == 404

    # Filename sanitizer converts `%` to `_`; LIKE escaping ensures `%` and `_` match literally.
    client.post(
        "/api/v1/documents",
        headers=alice,
        files=[("files", ("alice_other_1000.pdf", SAMPLE_PDF_2, "application/pdf"))],
    )
    pct_search = client.get("/api/v1/documents?search=100%25", headers=alice)
    assert pct_search.status_code == 200
    assert pct_search.json()["total"] == 0

    underscore_search = client.get("/api/v1/documents?search=100_", headers=alice)
    assert underscore_search.status_code == 200
    assert underscore_search.json()["total"] == 1
    assert underscore_search.json()["items"][0]["original_filename"] == "alice_private_100_.pdf"

    # Bob's list only contains Bob's document.
    bob_list = client.get("/api/v1/documents", headers=bob).json()
    assert bob_list["total"] == 1
    assert bob_list["items"][0]["id"] == bob_doc_id

    # Preview streams real bytes with hardened headers.
    preview = client.get(f"/api/v1/documents/{alice_doc_id}/content", headers=alice)
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "application/pdf"
    assert preview.headers["content-security-policy"] == "sandbox"
    assert preview.headers["x-frame-options"] == "SAMEORIGIN"
    assert preview.headers["cache-control"] == "private, no-store"
    assert preview.content == SAMPLE_PDF_1

    # Delete removes DB row AND physical file from disk.
    del_resp = client.delete(f"/api/v1/documents/{alice_doc_id}", headers=alice)
    assert del_resp.status_code == 204
    assert client.get(f"/api/v1/documents/{alice_doc_id}", headers=alice).status_code == 404
    remaining_files = list(storage_backend.base_dir.rglob("*.pdf"))
    # Bob's copy + Alice's second doc remain (Alice's first doc is gone).
    assert len(remaining_files) == 2
    assert not any(f.name == f"{alice_doc_id}.pdf" for f in remaining_files)

"""Pluggable connector transport clients for SFTP (Paramiko) and HTTP API (httpx) with security guards."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import fnmatch
import hashlib
import io
import json
import posixpath
import stat
from typing import Any, Protocol

import httpx
import paramiko

from app.core.config import get_settings
from app.core.exceptions import ReconcileXError
from app.engines.connectors.security import (
    sanitize_sftp_filename,
    sanitize_sftp_remote_dir,
    validate_connector_http_url,
    validate_sftp_host,
)


@dataclass(frozen=True)
class RemoteFileEntry:
    remote_path: str
    file_name: str
    size: int
    mtime: int


@dataclass(frozen=True)
class ApiPageResult:
    file_name: str
    content_bytes: bytes
    next_cursor: str | None
    record_count: int


class SftpTransportProtocol(Protocol):
    def test_connection(self, config: dict[str, Any], creds: dict[str, Any]) -> dict[str, Any]: ...
    def list_files(self, config: dict[str, Any], creds: dict[str, Any]) -> list[RemoteFileEntry]: ...
    def download_file(self, config: dict[str, Any], creds: dict[str, Any], remote_path: str) -> bytes: ...


class HttpApiTransportProtocol(Protocol):
    def test_connection(self, config: dict[str, Any], creds: dict[str, Any]) -> dict[str, Any]: ...
    def fetch_page(
        self,
        config: dict[str, Any],
        creds: dict[str, Any],
        *,
        cursor: str | None,
        biz_date_start: str,
        biz_date_end: str,
    ) -> ApiPageResult: ...


def _load_private_key(pem_text: str, passphrase: str | None = None) -> paramiko.PKey:
    buf = io.StringIO(pem_text.strip())
    for key_cls in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
        buf.seek(0)
        try:
            return key_cls.from_private_key(buf, password=passphrase or None)
        except paramiko.SSHException:
            continue
    raise ReconcileXError("SFTP_KEY_INVALID_422", "Unsupported or invalid SSH private key format", status_code=422)


def _format_sha256_fingerprint(host_key: paramiko.PKey) -> str:
    digest = hashlib.sha256(host_key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


class ParamikoSftpTransport:
    """Production SFTP client using Paramiko with optional pinned SHA256 host-key verification."""

    def _connect(self, config: dict[str, Any], creds: dict[str, Any]) -> tuple[paramiko.Transport, paramiko.SFTPClient]:
        host = validate_sftp_host(str(config.get("host", "")))
        port = int(config.get("port", 22))
        username = str(creds.get("username") or config.get("username") or "").strip()
        if not username:
            raise ReconcileXError("SFTP_AUTH_INVALID_422", "SFTP username is required", status_code=422)

        transport = paramiko.Transport((host, port))
        transport.banner_timeout = 15.0
        transport.auth_timeout = 15.0
        transport.connect_timeout = 15.0

        password = creds.get("password")
        private_key_pem = creds.get("private_key")
        passphrase = creds.get("passphrase")
        pkey = _load_private_key(str(private_key_pem), str(passphrase) if passphrase else None) if private_key_pem else None

        try:
            if pkey is not None:
                transport.connect(username=username, pkey=pkey)
            elif password:
                transport.connect(username=username, password=str(password))
            else:
                raise ReconcileXError(
                    "SFTP_AUTH_INVALID_422", "SFTP requires either password or SSH private key", status_code=422
                )

            pinned_fp = str(config.get("host_key_fingerprint_sha256") or "").strip()
            if pinned_fp:
                remote_key = transport.get_remote_server_key()
                actual_fp = _format_sha256_fingerprint(remote_key)
                if actual_fp != pinned_fp:
                    raise ReconcileXError(
                        "SFTP_HOST_KEY_MISMATCH_403",
                        f"SFTP host key fingerprint mismatch (expected {pinned_fp}, got {actual_fp})",
                        status_code=403,
                    )

            sftp = paramiko.SFTPClient.from_transport(transport)
            if sftp is None:
                raise RuntimeError("Failed to initialize SFTP subsystem")
            return transport, sftp
        except Exception:
            transport.close()
            raise

    def test_connection(self, config: dict[str, Any], creds: dict[str, Any]) -> dict[str, Any]:
        remote_dir = sanitize_sftp_remote_dir(str(config.get("remote_dir", "/")))
        file_glob = str(config.get("file_glob", "*")).strip() or "*"
        transport, sftp = self._connect(config, creds)
        try:
            remote_fp = _format_sha256_fingerprint(transport.get_remote_server_key())
            attrs = sftp.listdir_attr(remote_dir)
            matched = [
                a.filename
                for a in attrs
                if a.st_mode is not None and stat.S_ISREG(a.st_mode) and fnmatch.fnmatch(a.filename, file_glob)
            ]
            return {
                "ok": True,
                "remote_dir": remote_dir,
                "matched_file_count": len(matched),
                "sample_files": sorted(matched)[:5],
                "host_key_fingerprint_sha256": remote_fp,
            }
        finally:
            sftp.close()
            transport.close()

    def list_files(self, config: dict[str, Any], creds: dict[str, Any]) -> list[RemoteFileEntry]:
        remote_dir = sanitize_sftp_remote_dir(str(config.get("remote_dir", "/")))
        file_glob = str(config.get("file_glob", "*")).strip() or "*"
        max_bytes = get_settings().MAX_UPLOAD_BYTES

        transport, sftp = self._connect(config, creds)
        try:
            entries: list[RemoteFileEntry] = []
            for attr in sftp.listdir_attr(remote_dir):
                if attr.st_mode is None or not stat.S_ISREG(attr.st_mode):
                    continue
                if not fnmatch.fnmatch(attr.filename, file_glob):
                    continue
                safe_name = sanitize_sftp_filename(attr.filename)
                size = int(attr.st_size or 0)
                if size <= 0 or size > max_bytes:
                    continue
                entries.append(
                    RemoteFileEntry(
                        remote_path=posixpath.join(remote_dir, safe_name),
                        file_name=safe_name,
                        size=size,
                        mtime=int(attr.st_mtime or 0),
                    )
                )
            entries.sort(key=lambda e: (e.mtime, e.file_name))
            return entries
        finally:
            sftp.close()
            transport.close()

    def download_file(self, config: dict[str, Any], creds: dict[str, Any], remote_path: str) -> bytes:
        max_bytes = get_settings().MAX_UPLOAD_BYTES
        transport, sftp = self._connect(config, creds)
        try:
            st = sftp.stat(remote_path)
            if int(st.st_size or 0) > max_bytes:
                raise ReconcileXError(
                    "FILE_TOO_LARGE_413",
                    f"Remote SFTP file '{remote_path}' exceeds MAX_UPLOAD_BYTES ({max_bytes})",
                    status_code=413,
                )
            buf = io.BytesIO()
            sftp.getfo(remote_path, buf)
            return buf.getvalue()
        finally:
            sftp.close()
            transport.close()


class HttpApiTransport:
    """Production HTTP API paginated bill pull client with SSRF protection."""

    def _build_headers(self, config: dict[str, Any], creds: dict[str, Any]) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json, text/csv;q=0.9, */*;q=0.8"}
        extra = config.get("headers") or {}
        if isinstance(extra, dict):
            for k, v in extra.items():
                headers[str(k)] = str(v)
        auth_type = str(config.get("auth_type", "BEARER")).upper()
        if auth_type == "BEARER" and creds.get("api_token"):
            headers["Authorization"] = f"Bearer {creds['api_token']}"
        elif auth_type == "API_KEY" and creds.get("api_key"):
            key_header = str(config.get("api_key_header") or "X-API-Key")
            headers[key_header] = str(creds["api_key"])
        return headers

    def test_connection(self, config: dict[str, Any], creds: dict[str, Any]) -> dict[str, Any]:
        url = validate_connector_http_url(str(config.get("endpoint_url", "")))
        headers = self._build_headers(config, creds)
        method = str(config.get("http_method", "GET")).upper()
        with httpx.Client(timeout=httpx.Timeout(10.0, read=20.0), follow_redirects=False) as client:
            resp = client.request(method, url, headers=headers)
        return {
            "ok": 200 <= resp.status_code < 300,
            "status_code": resp.status_code,
            "content_type": resp.headers.get("content-type", ""),
            "endpoint_url": url,
        }

    def fetch_page(
        self,
        config: dict[str, Any],
        creds: dict[str, Any],
        *,
        cursor: str | None,
        biz_date_start: str,
        biz_date_end: str,
    ) -> ApiPageResult:
        url = validate_connector_http_url(str(config.get("endpoint_url", "")))
        headers = self._build_headers(config, creds)
        method = str(config.get("http_method", "GET")).upper()
        cursor_param = str(config.get("cursor_param") or "cursor")
        start_param = str(config.get("start_date_param") or "start_date")
        end_param = str(config.get("end_date_param") or "end_date")
        records_path = str(config.get("records_path") or "items")
        next_cursor_path = str(config.get("next_cursor_path") or "next_cursor")

        params: dict[str, str] = {
            start_param: biz_date_start,
            end_param: biz_date_end,
        }
        if cursor:
            params[cursor_param] = cursor

        max_bytes = get_settings().MAX_UPLOAD_BYTES
        with httpx.Client(timeout=httpx.Timeout(10.0, read=60.0), follow_redirects=False) as client:
            resp = client.request(method, url, headers=headers, params=params)
        resp.raise_for_status()
        if len(resp.content) > max_bytes:
            raise ReconcileXError("FILE_TOO_LARGE_413", "API response exceeds MAX_UPLOAD_BYTES", status_code=413)

        ctype = (resp.headers.get("content-type") or "").lower()
        if "text/csv" in ctype:
            rows_cnt = max(resp.text.count("\n") - 1, 0)
            fname = f"api_pull_{biz_date_start}_{cursor or 'p1'}.csv"
            return ApiPageResult(file_name=fname, content_bytes=resp.content, next_cursor=None, record_count=rows_cnt)

        payload = resp.json()
        if isinstance(payload, list):
            records = payload
            next_cur = None
        elif isinstance(payload, dict):
            cur_obj: Any = payload
            for part in records_path.split("."):
                if isinstance(cur_obj, dict) and part in cur_obj:
                    cur_obj = cur_obj[part]
                else:
                    cur_obj = payload.get("data", payload.get("items", []))
                    break
            records = cur_obj if isinstance(cur_obj, list) else []
            nc: Any = payload
            for part in next_cursor_path.split("."):
                if isinstance(nc, dict) and part in nc:
                    nc = nc[part]
                else:
                    nc = None
                    break
            next_cur = str(nc) if nc else None
        else:
            records = []
            next_cur = None

        content_bytes = json.dumps(records, ensure_ascii=False).encode("utf-8")
        fname = f"api_pull_{biz_date_start}_{cursor or 'p1'}.json"
        return ApiPageResult(
            file_name=fname,
            content_bytes=content_bytes,
            next_cursor=next_cur,
            record_count=len(records),
        )


# Overridable transport singletons for deterministic integration testing
_sftp_transport: SftpTransportProtocol = ParamikoSftpTransport()
_http_transport: HttpApiTransportProtocol = HttpApiTransport()


def get_sftp_transport() -> SftpTransportProtocol:
    return _sftp_transport


def get_http_transport() -> HttpApiTransportProtocol:
    return _http_transport


def set_connector_transports(
    *,
    sftp: SftpTransportProtocol | None = None,
    http: HttpApiTransportProtocol | None = None,
) -> None:
    global _sftp_transport, _http_transport
    if sftp is not None:
        _sftp_transport = sftp
    if http is not None:
        _http_transport = http

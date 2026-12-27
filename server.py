"""Servidor web local (PWA) para preencher o relatório no celular e exportar PDF/XLSM."""

from __future__ import annotations

import datetime
import io
import json
import logging
import mimetypes
import os
import shutil
import socket
import tempfile
import threading
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import qrcode
import qrcode.image.svg

from excel_engine import (
    DEFAULT_TEMPLATE,
    LUBRIFICANTES,
    MANUTENCOES,
    SLAM_QUESTIONS,
    build_filled_xlsm,
    empty_report_data,
    extract_report_data,
    generate_pdf,
)
from gemini_helper import (
    FIELD_LABELS,
    REPORT_TEXT_FIELDS,
    build_gemini_prompt,
    build_report_text_prompt,
    complete_with_gemini_api,
    find_missing_fields,
    format_report_texts_for_copy,
    organize_report_texts_with_gemini_api,
    parse_gemini_response,
    parse_report_text_topics,
)

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
DRAFTS_FILE = BASE_DIR / "data" / "drafts.json"
CATALOG_FILE = BASE_DIR / "data" / "catalog.json"
_DRAFTS_LOCK = threading.Lock()
_CATALOG_LOCK = threading.Lock()

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("relatorio_server")


def _load_dotenv() -> None:
    env_file = BASE_DIR / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()
PORT = int(os.environ.get("PORT", "8765"))
MAX_BODY_BYTES = int(os.environ.get("MAX_BODY_BYTES", str(40 * 1024 * 1024)))


class PayloadTooLargeError(ValueError):
    """Raised when an HTTP request body exceeds MAX_BODY_BYTES."""


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _atomic_write_json(target: Path, payload: object) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise


def load_drafts() -> list[dict]:
    with _DRAFTS_LOCK:
        return _load_drafts_unlocked()


def _load_drafts_unlocked() -> list[dict]:
    if not DRAFTS_FILE.exists():
        return []
    try:
        raw = json.loads(DRAFTS_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception as exc:
        logger.warning("Erro ao ler drafts.json: %s", exc)
        return []


def save_draft_entry(draft_id: str | None, title: str, data: dict) -> dict:
    with _DRAFTS_LOCK:
        drafts = _load_drafts_unlocked()
        now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
        if draft_id:
            for idx, existing in enumerate(drafts):
                if existing.get("id") == draft_id:
                    entry = {
                        "id": draft_id,
                        "title": title or existing.get("title") or "Rascunho",
                        "updated_at": now_str,
                        "data": data,
                    }
                    drafts.pop(idx)
                    drafts.insert(0, entry)
                    _atomic_write_json(DRAFTS_FILE, drafts[:30])
                    return entry
        entry = {
            "id": str(uuid.uuid4())[:8],
            "title": title or "Rascunho",
            "updated_at": now_str,
            "data": data,
        }
        drafts.insert(0, entry)
        _atomic_write_json(DRAFTS_FILE, drafts[:30])
        return entry


def delete_draft_entry(draft_id: str) -> bool:
    with _DRAFTS_LOCK:
        drafts = _load_drafts_unlocked()
        filtered = [d for d in drafts if d.get("id") != draft_id]
        if len(filtered) == len(drafts):
            return False
        _atomic_write_json(DRAFTS_FILE, filtered)
        return True


def load_catalog() -> dict[str, list[dict]]:
    with _CATALOG_LOCK:
        return _load_catalog_unlocked()


def _load_catalog_unlocked() -> dict[str, list[dict]]:
    if not CATALOG_FILE.exists():
        return {"clients": [], "equipments": []}
    try:
        raw = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
        clients = raw.get("clients") if isinstance(raw.get("clients"), list) else []
        equipments = raw.get("equipments") if isinstance(raw.get("equipments"), list) else []
        return {"clients": clients, "equipments": equipments}
    except Exception as exc:
        logger.warning("Erro ao ler catalog.json: %s", exc)
        return {"clients": [], "equipments": []}


def update_catalog(clients: list | None = None, equipments: list | None = None) -> dict[str, list[dict]]:
    with _CATALOG_LOCK:
        current = _load_catalog_unlocked()
        if isinstance(clients, list):
            current["clients"] = clients[:200]
        if isinstance(equipments, list):
            current["equipments"] = equipments[:300]
        _atomic_write_json(CATALOG_FILE, current)
        return current


class AppHandler(BaseHTTPRequestHandler):
    server_version = "RelatorioIR/1.1"

    def log_message(self, fmt: str, *args) -> None:
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _send_bytes(self, content: bytes, content_type: str, status: int = 200, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(content)

    def _send_json(self, obj: object, status: int = 200) -> None:
        self._send_bytes(json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

    def _read_json(self) -> dict:
        raw_len = self.headers.get("Content-Length", "0").strip()
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValueError("Header Content-Length inválido.") from exc
        if length < 0:
            raise ValueError("Header Content-Length inválido.")
        if length > MAX_BODY_BYTES:
            limit_mb = MAX_BODY_BYTES // (1024 * 1024)
            raise PayloadTooLargeError(f"Requisição muito grande (limite: {limit_mb} MB).")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"JSON inválido na requisição: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("O corpo JSON deve ser um objeto.")
        return parsed

    def do_GET(self) -> None:
        path = urlparse(self.path).path

        try:
            if path == "/health":
                template_ok = DEFAULT_TEMPLATE.is_file()
                lo_ok = bool(shutil.which("libreoffice"))
                status = HTTPStatus.OK if template_ok else HTTPStatus.SERVICE_UNAVAILABLE
                return self._send_json(
                    {"ok": template_ok, "template_exists": template_ok, "libreoffice_available": lo_ok},
                    status=status,
                )

            if path == "/":
                return self._send_bytes((STATIC_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")

            if path.startswith("/static/"):
                rel = path[len("/static/"):]
                target = (STATIC_DIR / rel).resolve()
                if not target.is_relative_to(STATIC_DIR.resolve()) or not target.is_file():
                    return self._send_bytes(b"Not found", "text/plain", HTTPStatus.NOT_FOUND)
                ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                return self._send_bytes(target.read_bytes(), ctype)

            if path == "/api/schema":
                lan_url = f"http://{get_lan_ip()}:{PORT}/"
                return self._send_json({
                    "slam_questions": SLAM_QUESTIONS,
                    "lubrificantes": LUBRIFICANTES,
                    "manutencoes": MANUTENCOES,
                    "report_text_fields": [{"key": k, "label": l} for k, l in REPORT_TEXT_FIELDS],
                    "missing_fields": [{"field": k, "label": l} for k, l in FIELD_LABELS.items()],
                    "empty": empty_report_data(use_slam_defaults=True),
                    "lan_url": lan_url,
                    "server_has_gemini_key": bool(os.environ.get("GEMINI_API_KEY")),
                })

            if path == "/api/qr":
                lan_url = f"http://{get_lan_ip()}:{PORT}/"
                img = qrcode.make(lan_url, image_factory=qrcode.image.svg.SvgPathImage)
                buf = io.BytesIO()
                img.save(buf)
                return self._send_bytes(buf.getvalue(), "image/svg+xml; charset=utf-8")

            if path == "/api/template-data":
                if not DEFAULT_TEMPLATE.is_file():
                    return self._send_json({"error": "Arquivo base Relatorio Excel.xlsm não encontrado."}, HTTPStatus.SERVICE_UNAVAILABLE)
                return self._send_json({"data": extract_report_data(DEFAULT_TEMPLATE)})

            if path == "/api/drafts":
                return self._send_json({"drafts": load_drafts()})

            if path == "/api/catalog":
                return self._send_json(load_catalog())

            return self._send_bytes(b"Not found", "text/plain", HTTPStatus.NOT_FOUND)
        except Exception as exc:
            logger.exception("Erro em GET %s", path)
            return self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            body = self._read_json()

            if path == "/api/missing":
                return self._send_json({"missing": find_missing_fields(body.get("data") or {})})

            if path == "/api/gemini/prompt":
                data = body.get("data") or {}
                prompt = build_gemini_prompt(data, user_notes=body.get("user_notes", ""))
                return self._send_json({"prompt": prompt, "missing": find_missing_fields(data)})

            if path == "/api/gemini/parse":
                updated, changed = parse_gemini_response(
                    body.get("response_text", ""),
                    body.get("data") or {},
                    overwrite_existing=bool(body.get("overwrite_existing", False)),
                )
                return self._send_json({"data": updated, "changed": changed})

            if path == "/api/gemini/complete":
                api_key = body.get("api_key") or os.environ.get("GEMINI_API_KEY", "")
                updated, changed, raw_text = complete_with_gemini_api(
                    body.get("data") or {},
                    api_key=api_key,
                    user_notes=body.get("user_notes", ""),
                    model=body.get("model") or os.environ.get("GEMINI_MODEL") or "gemini-3-flash-preview",
                    overwrite_existing=bool(body.get("overwrite_existing", False)),
                )
                return self._send_json({"data": updated, "changed": changed, "raw_text": raw_text})

            if path == "/api/report-texts/parse":
                fields, info = parse_report_text_topics(body.get("text", ""))
                return self._send_json({"fields": fields, **info})

            if path == "/api/report-texts/prompt":
                data = body.get("data") or {}
                raw_text = body.get("raw_text", "")
                return self._send_json({
                    "prompt": build_report_text_prompt(data, raw_text=raw_text),
                    "export_text": format_report_texts_for_copy(data),
                })

            if path == "/api/report-texts/organize":
                api_key = body.get("api_key") or os.environ.get("GEMINI_API_KEY", "")
                fields, raw_text = organize_report_texts_with_gemini_api(
                    body.get("raw_text", ""),
                    body.get("data") or {},
                    api_key=api_key,
                    model=body.get("model") or os.environ.get("GEMINI_MODEL") or "gemini-3-flash-preview",
                )
                return self._send_json({"fields": fields, "matched": list(fields.keys()), "raw_text": raw_text})

            if path == "/api/drafts":
                entry = save_draft_entry(
                    draft_id=body.get("id") or None,
                    title=body.get("title") or "Rascunho",
                    data=body.get("data") or {},
                )
                return self._send_json({"ok": True, "id": entry["id"], "updated_at": entry["updated_at"]})

            if path == "/api/catalog":
                current = update_catalog(
                    clients=body.get("clients"),
                    equipments=body.get("equipments"),
                )
                return self._send_json({"ok": True, **current})

            if path == "/api/export/pdf":
                if not DEFAULT_TEMPLATE.is_file():
                    return self._send_json({"error": "Arquivo base Relatorio Excel.xlsm não encontrado."}, HTTPStatus.SERVICE_UNAVAILABLE)
                data = body.get("data") or {}
                with tempfile.TemporaryDirectory() as tmp:
                    out_pdf = Path(tmp) / "Relatorio.pdf"
                    generate_pdf(data, out_pdf, template_path=DEFAULT_TEMPLATE)
                    pdf_bytes = out_pdf.read_bytes()
                return self._send_bytes(
                    pdf_bytes,
                    "application/pdf",
                    extra_headers={"Content-Disposition": 'inline; filename="Relatorio_Tecnico.pdf"'},
                )

            if path == "/api/export/xlsm":
                if not DEFAULT_TEMPLATE.is_file():
                    return self._send_json({"error": "Arquivo base Relatorio Excel.xlsm não encontrado."}, HTTPStatus.SERVICE_UNAVAILABLE)
                data = body.get("data") or {}
                with tempfile.TemporaryDirectory() as tmp:
                    out_xlsm = Path(tmp) / "Relatorio.xlsm"
                    build_filled_xlsm(data, out_xlsm, template_path=DEFAULT_TEMPLATE, pdf_three_tabs_only=False)
                    xlsm_bytes = out_xlsm.read_bytes()
                return self._send_bytes(
                    xlsm_bytes,
                    "application/vnd.ms-excel.sheet.macroEnabled.12",
                    extra_headers={"Content-Disposition": 'attachment; filename="Relatorio_Tecnico.xlsm"'},
                )

            return self._send_bytes(b"Not found", "text/plain", HTTPStatus.NOT_FOUND)
        except PayloadTooLargeError as exc:
            logger.warning("Payload excedeu limite em POST %s: %s", path, exc)
            return self._send_json({"error": str(exc)}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        except Exception as exc:
            logger.warning("Erro em POST %s: %s", path, exc)
            return self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/drafts/"):
                did = path[len("/api/drafts/"):].strip()
                if not did:
                    return self._send_json({"error": "ID de rascunho inválido."}, HTTPStatus.BAD_REQUEST)
                deleted = delete_draft_entry(did)
                return self._send_json({"ok": True, "deleted": deleted}, HTTPStatus.OK if deleted else HTTPStatus.NOT_FOUND)
            return self._send_bytes(b"Not found", "text/plain", HTTPStatus.NOT_FOUND)
        except Exception as exc:
            logger.exception("Erro em DELETE %s", path)
            return self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)


def main() -> None:
    lan_ip = get_lan_ip()
    url = f"http://{lan_ip}:{PORT}/"
    print("=" * 60)
    print("  Relatório Técnico IR — App Mobile")
    print(f"  PC:      http://127.0.0.1:{PORT}/")
    print(f"  Celular: {url}")
    print("=" * 60)
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.print_ascii(invert=True)
    print("\nEscaneie o QR Code acima no celular (mesmo Wi-Fi) ou abra a URL.")
    print("Pressione Ctrl+C para encerrar.\n")

    srv = ThreadingHTTPServer(("0.0.0.0", PORT), AppHandler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")


if __name__ == "__main__":
    main()

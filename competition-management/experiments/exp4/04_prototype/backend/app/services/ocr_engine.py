"""真实 OCR 引擎封装：RapidOCR（本地 ONNX）/ Tesseract / HTTP 服务，可自动选择。

- PDF 使用 PyMuPDF 按页渲染为 PNG 后逐页识别
- 图片直接识别
- 旧版 .doc 无法直接渲染，给出明确失败原因，保留人工回填通道
"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

from app.core.config import settings

_RAPIDOCR_ENGINE = None
_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}


class OcrEngineError(RuntimeError):
    pass


def _rapidocr_recognize(image_path: str) -> str:
    global _RAPIDOCR_ENGINE
    from rapidocr_onnxruntime import RapidOCR

    if _RAPIDOCR_ENGINE is None:
        _RAPIDOCR_ENGINE = RapidOCR()
    result, _elapse = _RAPIDOCR_ENGINE(image_path)
    if not result:
        return ""
    lines: list[str] = []
    for item in result:
        if isinstance(item, list | tuple) and len(item) >= 2:
            lines.append(str(item[1]))
    return "\n".join(lines)


def _tesseract_recognize(image_path: str) -> str:
    exe = shutil.which("tesseract")
    if not exe:
        raise OcrEngineError("未安装 tesseract 可执行文件")
    cmd = [exe, image_path, "stdout"]
    lang = getattr(settings, "ocr_tesseract_lang", "eng")
    if lang:
        cmd.extend(["-l", lang])
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        raise OcrEngineError(f"tesseract 执行失败：{proc.stderr.strip()[:300]}")
    return proc.stdout


async def _recognize_image_bytes(engine: str, image_bytes: bytes) -> str:
    if engine == "http":
        if not settings.ocr_http_url:
            raise OcrEngineError("OCR_HTTP_URL 未配置")
        headers: dict[str, str] = {}
        if settings.ocr_http_api_key:
            headers["Authorization"] = f"Bearer {settings.ocr_http_api_key}"
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(
                    settings.ocr_http_url,
                    headers=headers,
                    files={"file": ("page.png", image_bytes, "image/png")},
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            raise OcrEngineError(f"HTTP OCR 调用失败：{exc}") from exc
        text = data.get("text") or data.get("result") or ""
        if isinstance(text, list):
            text = "\n".join(str(t) for t in text)
        return str(text)

    if image_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        suffix = ".png"
    elif image_bytes[:2] == b"\xff\xd8":
        suffix = ".jpg"
    elif image_bytes[:2] == b"BM":
        suffix = ".bmp"
    else:
        suffix = ".png"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(image_bytes)
        tmp_path = tmp.name
    try:
        if engine == "rapidocr":
            return await asyncio.to_thread(_rapidocr_recognize, tmp_path)
        if engine == "tesseract":
            return await asyncio.to_thread(_tesseract_recognize, tmp_path)
        raise OcrEngineError(f"未知 OCR 引擎：{engine}")
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def _win_ocr_sync(path: Path, max_pages: int) -> str:
    script = Path(__file__).resolve().parents[2] / "scripts" / "win_ocr.ps1"
    if not script.is_file():
        raise OcrEngineError("缺少 Windows OCR 脚本 scripts/win_ocr.ps1")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise OcrEngineError(f"读取 OCR 源文件失败：{exc}") from exc
    payload = base64.b64encode(raw)
    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-MaxPages",
        str(max(1, max_pages)),
    ]
    proc = subprocess.run(
        cmd,
        input=payload,
        capture_output=True,
        timeout=240,
        check=False,
    )
    stdout = proc.stdout.decode("utf-8", errors="replace").strip()
    stderr = proc.stderr.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        raise OcrEngineError(f"Windows OCR 失败：{(stderr or stdout)[:400]}")
    if not stdout and stderr:
        # PowerShell 非终止异常时返回码可能仍为 0，把 stderr 作为失败原因
        raise OcrEngineError(f"Windows OCR 失败：{stderr[:400]}")
    return stdout


def _render_pdf_pages(path: Path) -> list[bytes]:
    max_pages = max(1, int(settings.ocr_max_pages))
    try:
        import fitz  # PyMuPDF（可选）
    except ImportError:
        fitz = None
    if fitz is not None:
        try:
            doc = fitz.open(str(path))
        except Exception as exc:
            raise OcrEngineError(f"PDF 打开失败：{exc}") from exc
        pages: list[bytes] = []
        try:
            total = min(len(doc), max_pages)
            for idx in range(total):
                page = doc.load_page(idx)
                pix = page.get_pixmap(dpi=max(72, int(settings.ocr_render_dpi)))
                pages.append(pix.tobytes("png"))
            return pages
        finally:
            doc.close()

    # 无 PyMuPDF 时退回 pypdf 提取 PDF 内嵌图片（常见扫描件均是整页图片）
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        images: list[bytes] = []
        for page in list(reader.pages)[:max_pages]:
            try:
                for img in page.images:
                    data = getattr(img, "data", b"")
                    if data:
                        images.append(bytes(data))
            except Exception:
                continue
        if images:
            return images
    except Exception as exc:
        raise OcrEngineError(f"PDF 图片提取失败：{exc}") from exc
    raise OcrEngineError(
        "未安装 PyMuPDF 且 PDF 中未提取到内嵌图片，无法渲染页面进行 OCR"
    )


def resolve_engine_name() -> str:
    configured = (settings.ocr_engine or "auto").strip().lower()
    if configured in {"rapidocr", "tesseract", "win_ocr", "http", "disabled"}:
        if configured == "disabled":
            raise OcrEngineError("OCR 引擎已被配置禁用（OCR_ENGINE=disabled）")
        return configured
    if importlib.util.find_spec("rapidocr_onnxruntime") is not None:
        return "rapidocr"
    if shutil.which("tesseract"):
        return "tesseract"
    if sys.platform == "win32" and shutil.which("powershell"):
        return "win_ocr"
    if settings.ocr_http_url:
        return "http"
    raise OcrEngineError(
        "未找到可用 OCR 引擎：请安装 rapidocr-onnxruntime / tesseract、"
        "在 Windows 使用内置 OCR，或配置 OCR_HTTP_URL"
    )


async def extract_text_from_document(path: Path, original_name: str | None) -> tuple[str, str]:
    """识别 PDF/图片正文，返回 (文本, 引擎名)。"""
    engine = resolve_engine_name()
    ext = Path(original_name or path.name or "").suffix.lower()

    if engine == "win_ocr":
        text = ""
        try:
            text = await asyncio.to_thread(_win_ocr_sync, path, int(settings.ocr_max_pages))
        except Exception:
            if ext != ".pdf":
                raise
        if text.strip():
            return text, "win_ocr"
        if ext == ".pdf":
            # Windows PDF API 不可用时，退回提取 PDF 内嵌图片再用 Windows OCR 识别
            try:
                pages = await asyncio.to_thread(_render_pdf_pages, path)
                parts: list[str] = []
                for page_bytes in pages:
                    suffix = ".png" if page_bytes[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
                    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                        tmp.write(page_bytes)
                        tmp_path = tmp.name
                    try:
                        page_text = await asyncio.to_thread(
                            _win_ocr_sync, Path(tmp_path), int(settings.ocr_max_pages)
                        )
                    finally:
                        Path(tmp_path).unlink(missing_ok=True)
                    if page_text.strip():
                        parts.append(page_text.strip())
                if parts:
                    return "\n\n".join(parts), "win_ocr"
            except Exception:
                pass
            # 最后回退到 pypdf 文本提取（适用于含文本层的 PDF）
            try:
                from pypdf import PdfReader

                reader = PdfReader(str(path))
                text = "\n".join(
                    (page.extract_text() or "") for page in list(reader.pages)[: int(settings.ocr_max_pages)]
                ).strip()
            except Exception:
                text = ""
            if text:
                return text, "pypdf-text"
        raise OcrEngineError("Windows OCR 未识别出有效文本")

    if ext == ".pdf":
        pages = await asyncio.to_thread(_render_pdf_pages, path)
        texts = [
            await _recognize_image_bytes(engine, page)
            for page in pages
        ]
        return "\n\n".join(t for t in texts if t.strip()).strip(), engine

    if ext in _IMAGE_EXT:
        raw = await asyncio.to_thread(path.read_bytes)
        return (await _recognize_image_bytes(engine, raw)).strip(), engine

    if ext == ".doc":
        raise OcrEngineError("旧版 .doc 无法自动渲染 OCR，请转换为 PDF/DOCX 或人工回填文本")

    raise OcrEngineError(f"暂不支持对该文件类型执行 OCR：{ext or '未知'}")

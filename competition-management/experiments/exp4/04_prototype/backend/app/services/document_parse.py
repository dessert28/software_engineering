"""文档解析：纯文本 / DOCX / PDF 正文提取，扫描件或失败文档标记 OCR_REQUIRED。

- 纯文本类直接解码（utf-8/utf-16/gb18030）
- DOCX 用标准库 zipfile + ElementTree 读取 word/document.xml
- PDF 用 pypdf 提取文本；正文过少视为扫描件，进入 OCR 队列
- 旧版 .doc / 图片标记为 OCR_REQUIRED；压缩包与表格标记 UNSUPPORTED

解析由上传路由通过 asyncio.to_thread 调用，不阻塞事件循环；解析结果写入
SubmissionVersion.parsed_text，供 AI 预评级与人工核对复用。
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from app.core.constants import ParseStatus

MAX_PARSED_CHARS = 200_000
MIN_PDF_TEXT_CHARS = 50

_PLAIN_TEXT_EXT = {".txt", ".md", ".csv", ".py", ".json", ".tex", ".log"}
_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


@dataclass
class ParseResult:
    text: str
    method: str | None
    status: str
    reason: str | None = None


def _decode_text(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _extract_docx(path: Path) -> ParseResult:
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            if "word/document.xml" not in names:
                return ParseResult("", "docx", ParseStatus.FAILED.value, "DOCX 缺少 word/document.xml")
            xml_bytes = zf.read("word/document.xml")
            extra_parts = [
                n
                for n in names
                if re.match(r"word/(header|footer)\d*\.xml$", n)
            ]
            contents = [xml_bytes] + [zf.read(n) for n in extra_parts]
    except (zipfile.BadZipFile, OSError) as exc:
        return ParseResult("", "docx", ParseStatus.FAILED.value, f"DOCX 解析失败：{exc}")

    paragraphs: list[str] = []
    for content in contents:
        try:
            root = ElementTree.fromstring(content)
        except ElementTree.ParseError as exc:
            return ParseResult("", "docx", ParseStatus.FAILED.value, f"DOCX XML 解析失败：{exc}")
        for para in root.iter(f"{{{_WORD_NS}}}p"):
            parts = [
                node.text or ""
                for node in para.iter(f"{{{_WORD_NS}}}t")
            ]
            if parts:
                paragraphs.append("".join(parts))
    text = "\n".join(paragraphs).strip()
    if not text:
        return ParseResult("", "docx", ParseStatus.OCR_REQUIRED.value, "DOCX 未提取到正文文本")
    return ParseResult(text[:MAX_PARSED_CHARS], "docx", ParseStatus.PARSED.value)


def _extract_pdf(path: Path) -> ParseResult:
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover - 依赖声明在 pyproject
        return ParseResult("", "pdf", ParseStatus.FAILED.value, "未安装 pypdf，无法解析 PDF")

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                return ParseResult("", "pdf", ParseStatus.FAILED.value, "PDF 已加密，无法提取正文")
        chunks: list[str] = []
        for page in reader.pages:
            try:
                chunks.append(page.extract_text() or "")
            except Exception:
                chunks.append("")
            if sum(len(c) for c in chunks) >= MAX_PARSED_CHARS:
                break
    except Exception as exc:
        return ParseResult("", "pdf", ParseStatus.FAILED.value, f"PDF 解析失败：{exc}")

    text = "\n".join(chunks).strip()
    compact = re.sub(r"\s+", "", text)
    if len(compact) < MIN_PDF_TEXT_CHARS:
        return ParseResult(
            text[:MAX_PARSED_CHARS],
            "pdf",
            ParseStatus.OCR_REQUIRED.value,
            "PDF 正文过少（可能是扫描件），需 OCR",
        )
    return ParseResult(text[:MAX_PARSED_CHARS], "pdf", ParseStatus.PARSED.value)


def parse_document(path: Path, original_name: str | None) -> ParseResult:
    name = (original_name or path.name or "").lower()
    ext = Path(name).suffix.lower()
    if not path.is_file():
        return ParseResult("", None, ParseStatus.FAILED.value, "文件不存在")

    if ext in _PLAIN_TEXT_EXT:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            return ParseResult("", "text", ParseStatus.FAILED.value, f"读取文件失败：{exc}")
        text = _decode_text(raw).strip()
        return ParseResult(text[:MAX_PARSED_CHARS], "text", ParseStatus.PARSED.value)

    if ext == ".docx":
        return _extract_docx(path)

    if ext == ".pdf":
        return _extract_pdf(path)

    if ext == ".doc":
        return ParseResult(
            "", "legacy-doc", ParseStatus.OCR_REQUIRED.value, "旧版 .doc 无法自动解析，需人工/OCR 处理"
        )

    if ext in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}:
        return ParseResult("", "image", ParseStatus.OCR_REQUIRED.value, "图片材料需要 OCR 识别")

    return ParseResult(
        "",
        None,
        ParseStatus.UNSUPPORTED.value,
        f"暂不支持自动提取 {ext or '未知'} 文件正文，请人工审阅",
    )


def parse_blob(blob, max_chars: int = MAX_PARSED_CHARS) -> ParseResult:
    """解析 BlobObject 对应文件；供上传路由与 AI 预评级共用。"""
    from app.services.storage import get_storage

    try:
        path = get_storage().path_of(blob.storage_key)
    except Exception as exc:
        return ParseResult("", None, ParseStatus.FAILED.value, f"存储路径不可用：{exc}")
    result = parse_document(path, blob.original_name)
    if len(result.text) > max_chars:
        result.text = result.text[:max_chars]
    return result

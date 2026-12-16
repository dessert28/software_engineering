"""上传文件策略：扩展名（由配置控制）之外的声明 MIME 类型校验。"""

from __future__ import annotations

# 每类扩展名允许的声明 Content-Type；octet-stream 视为客户端未提供具体类型，放行。
MIME_BY_EXT: dict[str, set[str]] = {
    ".pdf": {"application/pdf"},
    ".docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
    },
    ".doc": {"application/msword"},
    ".zip": {"application/zip", "application/x-zip-compressed", "multipart/x-zip"},
    ".rar": {"application/vnd.rar", "application/x-rar-compressed", "application/x-rar"},
    ".7z": {"application/x-7z-compressed"},
    ".xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
    },
    ".csv": {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"},
    ".py": {"text/x-python", "text/plain", "application/x-python-code"},
    ".md": {"text/markdown", "text/x-markdown", "text/plain"},
    ".txt": {"text/plain"},
}

_GENERIC_TYPES = {"", "application/octet-stream", "binary/octet-stream"}


def validate_content_type(ext: str, content_type: str | None) -> None:
    """声明 Content-Type 与扩展名不符时抛 ValueError。"""
    normalized = (content_type or "").split(";", 1)[0].strip().lower()
    if normalized in _GENERIC_TYPES:
        return
    allowed = MIME_BY_EXT.get(ext.lower())
    if not allowed:
        return
    if normalized not in allowed:
        raise ValueError(
            f"文件类型与扩展名不符：{ext} 不允许 Content-Type {normalized}"
        )

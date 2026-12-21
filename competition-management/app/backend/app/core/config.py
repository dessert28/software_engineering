"""应用配置：从环境变量或 .env 读取，全部集中在这里，业务代码不直接碰 os.environ。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.constants import (
    DEFAULT_AI_MODEL_ID,
    DEFAULT_AI_PROMPT_VERSION,
    DEFAULT_AI_RULE_VERSION,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "数学建模比赛管理系统"
    api_prefix: str = "/api"
    debug: bool = True

    database_url: str = "sqlite+aiosqlite:///./data/mmcm.db"

    secret_key: str = "dev-only-secret-change-me"
    access_token_expire_minutes: int = 480
    algorithm: str = "HS256"
    refresh_token_expire_days: int = 14
    login_max_failures: int = 5
    login_lock_minutes: int = 5

    storage_backend: str = "local"
    storage_local_root: str = "./data/uploads"

    max_upload_bytes: int = 52_428_800
    allowed_upload_extensions: str = ".pdf,.docx,.doc,.zip,.rar,.7z,.xlsx,.csv,.py,.md,.txt"

    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    seed_on_startup: bool = True
    # true：启动时执行 Alembic upgrade head；false：保留 create_all 自动建表（本地开发默认）
    auto_migrate: bool = False

    # ── 外部通知通道（EMAIL / WEBHOOK）────────────────────
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = "noreply@mmcm.local"
    smtp_use_tls: bool = True
    smtp_timeout_seconds: float = 10.0
    notification_webhook_url: str = ""
    notification_webhook_timeout_seconds: float = 10.0
    # 到期定时通知自动派发间隔（秒）；由 API 进程 lifespan 后台任务执行
    notification_dispatch_interval_seconds: float = 15.0

    # ── OCR 引擎与后台任务队列 ─────────────────────────────
    # ocr_engine: auto | rapidocr | tesseract | http | disabled
    ocr_engine: str = "auto"
    ocr_http_url: str = ""
    ocr_http_api_key: str = ""
    ocr_max_pages: int = 10
    ocr_render_dpi: int = 200
    ocr_min_chars: int = 5
    worker_poll_seconds: float = 1.0
    job_retry_base_seconds: int = 30

    # ── 论文库（按赛事分类收集论文 + 同赛事批量评级）────────────
    # 从 2027 年起为每年生成 5 类赛事档案（校预赛6月/校决赛6月/国赛9月/国赛决赛10月/美赛1月）
    paper_library_start_year: int = 2027
    paper_library_end_year: int = 2031

    # ── AI 预评级（评审侧）──────────────────────────────────
    # heuristic：离线启发式（默认，零依赖）；
    # ollama：本机 Ollama 模型（如 qwen3:8b），无需 API Key、断网可跑；
    # openai_compatible：OpenAI 兼容端点，需配 base_url/api_key/model_name。
    ai_provider: str = "heuristic"
    # 显式指定留档用的 model_id；留空时按 provider 自动推导（如 ollama:qwen3:8b）
    ai_model_id: str = ""
    ai_prompt_version: str = DEFAULT_AI_PROMPT_VERSION
    ai_rule_version: str = DEFAULT_AI_RULE_VERSION
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model_name: str = ""
    ai_timeout_seconds: float = 30.0
    ai_max_concurrency: int = 2
    ai_daily_budget: int = 2000

    # 本地 Ollama（AI_PROVIDER=ollama）
    ai_ollama_base_url: str = "http://127.0.0.1:11434"
    ai_ollama_model: str = "qwen3:8b"
    # 本地 8B 模型冷启动（加载权重到显存）可能要几十秒，超时给宽一点
    ai_ollama_timeout_seconds: float = 180.0
    # 11 个二级指标每个都要输出证据片段，输出预算放宽；上下文 16k 容纳提示词 + 正文 + JSON
    ai_ollama_num_ctx: int = 16384
    # 送入模型的正文上限：中文约 1 字 ≈ 1 token，8000 字覆盖摘要/模型/求解主体即可，避免挤爆上下文
    ai_ollama_max_input_chars: int = 8000
    ai_ollama_num_predict: int = 1800

    @property
    def resolved_ai_model_id(self) -> str:
        """留档与幂等键使用的模型标识：显式 AI_MODEL_ID 优先，否则按 provider 推导。"""
        if self.ai_model_id.strip():
            return self.ai_model_id.strip()
        provider = self.ai_provider.strip().lower()
        if provider == "ollama":
            return f"ollama:{self.ai_ollama_model}"
        if provider == "openai_compatible" and self.ai_model_name:
            return f"openai:{self.ai_model_name}"
        return DEFAULT_AI_MODEL_ID

    @property
    def allowed_extensions(self) -> set[str]:
        return {e.strip().lower() for e in self.allowed_upload_extensions.split(",") if e.strip()}

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def sqlite_path(self) -> Path | None:
        """SQLite 的库文件绝对路径；非 SQLite 返回 None。

        相对路径不能交给 SQLite 自己解析 —— 它按进程 CWD 算，换个启动目录就
        找不到文件（报「unable to open database file」）。统一在这里落到
        BACKEND_ROOT，保证从任何目录启动都指向同一个库。
        """
        if not self.is_sqlite:
            return None
        _, _, tail = self.database_url.partition(":///")
        if not tail or tail == ":memory:":
            return None
        p = Path(tail.split("?")[0])
        return p if p.is_absolute() else (BACKEND_ROOT / p)

    @property
    def resolved_database_url(self) -> str:
        """把 SQLite 相对路径替换为绝对路径后的连接串。"""
        p = self.sqlite_path
        if p is None:
            return self.database_url
        return f"sqlite+aiosqlite:///{p.as_posix()}"

    @property
    def resolved_sync_database_url(self) -> str:
        """Alembic 使用的同步驱动连接串。"""
        if self.is_sqlite:
            p = self.sqlite_path
            return f"sqlite:///{(p.as_posix() if p is not None else './data/mmcm.db')}"
        return self.database_url.replace("+asyncpg", "+psycopg")

    @property
    def storage_root(self) -> Path:
        p = Path(self.storage_local_root)
        return p if p.is_absolute() else (BACKEND_ROOT / p)

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def ensure_dirs(self) -> None:
        """启动前把库目录和存储目录建好，避免首次运行就报错。"""
        p = self.sqlite_path
        if p is not None:
            p.parent.mkdir(parents=True, exist_ok=True)
        self.storage_root.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Enterprise AI Agent Hub"
    app_env: Literal["local", "test", "staging", "production"] = "local"
    app_version: str = "0.8.0"
    procurement_demo_enabled: bool = False
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://localhost:8080"

    database_url: str = "postgresql+asyncpg://app:app@localhost:5432/enterprise_ai_agent_hub"
    checkpoint_database_url: str = ""
    database_pool_size: int = Field(default=5, ge=1)
    database_max_overflow: int = Field(default=10, ge=0)
    database_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)

    jwt_secret_key: str = "local-demo-change-me-before-deployment"
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_access_token_minutes: int = Field(default=60, ge=5, le=1440)
    auth_cookie_name: str = Field(
        default="eah_remember_session", min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )
    seed_demo_data: bool = True

    model_provider: Literal["mock", "ollama"] = "ollama"
    embedding_provider: Literal["mock", "ollama"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_chat_model: str = "qwen2.5:7b"
    ollama_embedding_model: str = "bge-m3:latest"
    ollama_keep_alive: str = "10m"
    embedding_batch_size: int = Field(default=32, ge=1, le=128)
    embedding_concurrency: int = Field(default=2, ge=1, le=8)

    openai_compatible_base_url: str = ""
    openai_compatible_api_key: str = ""
    openai_compatible_model: str = ""
    model_request_timeout_seconds: int = Field(default=120, ge=1, le=600)
    remote_embedding_base_url: str = ""
    remote_embedding_api_key: str = ""
    remote_embedding_model: str = ""
    embedding_dimensions: int = Field(default=256, ge=64, le=4096)
    embedding_request_timeout_seconds: int = Field(default=120, ge=1, le=600)

    knowledge_upload_dir: str = "./data/uploads"
    knowledge_max_file_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
    knowledge_split_mode: Literal["recursive", "fixed", "overlap", "paragraph", "semantic"] = (
        "recursive"
    )
    knowledge_chunk_size: int = Field(default=700, ge=100, le=4000)
    knowledge_chunk_overlap: int = Field(default=100, ge=0, le=1000)
    knowledge_max_upload_files: int = Field(default=20, ge=1, le=100)
    knowledge_max_batch_bytes: int = Field(default=100 * 1024 * 1024, ge=1024)
    knowledge_index_workers: int = Field(default=2, ge=1, le=4)
    knowledge_index_batch_size: int = Field(default=128, ge=1, le=1000)
    knowledge_index_timeout_seconds: int = Field(default=1800, ge=10, le=14400)
    knowledge_pdf_workers: int = Field(default=4, ge=1, le=4)
    knowledge_pdf_min_pages: int = Field(default=40, ge=1)
    knowledge_pdf_pages_per_worker: int = Field(default=60, ge=1)
    knowledge_ocr_enabled: bool = True
    knowledge_ocr_engine: Literal["paddleocr", "tesseract"] = "paddleocr"
    knowledge_ocr_languages: str = Field(
        default="chi_sim+eng", pattern=r"^[a-zA-Z0-9_]+(?:\+[a-zA-Z0-9_]+)*$"
    )
    knowledge_ocr_max_pages: int = Field(default=100, ge=1, le=1000)
    knowledge_ocr_tool_timeout_seconds: int = Field(default=20, ge=2, le=180)
    knowledge_paddleocr_timeout_seconds: int = Field(default=45, ge=2, le=180)
    knowledge_ocr_page_timeout_seconds: int = Field(default=90, ge=5, le=600)
    knowledge_ocr_vision_model: str = "qwen3-vl:2b"
    knowledge_ocr_vision_timeout_seconds: int = Field(default=30, ge=2, le=120)
    chroma_path: str = "./data/chroma"
    chroma_collection_name: str = "enterprise_ai_knowledge"
    rag_min_score: float = Field(default=0.12, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def valid_chunk_overlap(self) -> "Settings":
        if self.knowledge_chunk_overlap >= self.knowledge_chunk_size:
            raise ValueError("KNOWLEDGE_CHUNK_OVERLAP must be smaller than KNOWLEDGE_CHUNK_SIZE")
        return self

    tool_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    tool_max_result_items: int = Field(default=50, ge=1, le=100)
    tool_retry_max_attempts: int = Field(default=2, ge=1, le=3)
    tool_retry_backoff_ms: int = Field(default=50, ge=0, le=5000)

    mcp_server_module: str = "app.mcp.server"
    mcp_server_expected_name: str = "enterprise-ai-agent-hub-mcp"
    mcp_server_transport: Literal["stdio"] = "stdio"
    agent_max_steps: int = Field(default=12, ge=1, le=50)
    analysis_timeout_seconds: int = Field(default=900, ge=30, le=3600)
    analysis_agent_timeout_seconds: int = Field(default=150, ge=10, le=600)
    supplier_background_fixture_path: str = ""
    web_research_enabled: bool = True
    web_search_provider: Literal["bing_rss", "searxng", "tavily"] = "bing_rss"
    searxng_base_url: str = "http://localhost:8081"
    tavily_api_key: str = ""
    web_search_timeout_seconds: int = Field(default=10, ge=2, le=30)
    web_fetch_timeout_seconds: int = Field(default=10, ge=2, le=30)
    web_research_stage_timeout_seconds: int = Field(default=50, ge=5, le=120)
    web_research_max_results: int = Field(default=4, ge=1, le=8)
    web_research_max_pages: int = Field(default=3, ge=1, le=6)
    web_quote_max_age_hours: int = Field(default=24, ge=1, le=168)
    agent_total_timeout_seconds: float = Field(default=90.0, gt=0, le=300)
    agent_trace_summary_max_chars: int = Field(default=1200, ge=200, le=5000)

    @property
    def effective_ocr_vision_model(self) -> str:
        return self.knowledge_ocr_vision_model.strip() if self.model_provider == "ollama" else ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def effective_checkpoint_database_url(self) -> str:
        if self.checkpoint_database_url:
            return self.checkpoint_database_url
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)

    def validate_runtime_security(self) -> None:
        if self.app_env == "production" and self.jwt_secret_key.startswith("local-demo"):
            raise ValueError("JWT_SECRET_KEY must be replaced in production")
        if self.app_env == "production" and self.seed_demo_data:
            raise ValueError("SEED_DEMO_DATA must be disabled in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

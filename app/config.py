"""Runtime configuration, read from environment variables (or a .env file)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Core ---
    database_url: str = "sqlite:///./leadline.db"
    public_base_url: str = "http://localhost:8000"  # your ngrok URL when using Twilio
    brand_name: str = "LeadLine Rentals"

    # --- LLM ---
    llm_mode: str = "claude"  # "claude" (real) or "mock" (offline, rule-based, free)
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: str = "low"  # voice is latency-sensitive; raise for harder cases
    anthropic_fallbacks: bool = True  # server-side refusal fallback (beta)
    judge_model: str = "claude-haiku-5-5"
    max_tool_iterations: int = 6
    mock_llm_latency_ms: int = 0  # simulate model latency in mock mode (load tests)

    # --- RAG ---
    embedder: str = "hash"  # "minilm" (sentence-transformers, multilingual) or "hash"
    minilm_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    # --- Mock CRM ---
    crm_webhook_url: str = ""  # e.g. http://crm:8001/webhook/leads ; empty = local only
    crm_webhook_secret: str = "dev-secret"

    # --- Twilio ---
    twilio_auth_token: str = ""
    validate_twilio_signature: bool = False
    human_agent_number: str = ""  # E.164 number calls are transferred to on escalation
    voice_name: str = "Polly.Kajal-Neural"  # bilingual en-IN / hi-IN neural voice
    speech_confidence_threshold: float = 0.35
    max_silences: int = 2
    max_unclear: int = 2


@lru_cache
def get_settings() -> Settings:
    return Settings()

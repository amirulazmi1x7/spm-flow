"""The shared model gateway for marking, Ask and content ingestion."""

from app.llm.gateway import LlmError, LlmGateway, LlmResult, get_llm_gateway

__all__ = ["LlmError", "LlmGateway", "LlmResult", "get_llm_gateway"]

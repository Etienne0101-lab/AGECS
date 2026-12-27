"""Model registry mirroring MCA-X policy.

NO Gemma models anywhere — hard-excluded at registration and at
resolution, and covered by tests. The local extractive fallback is
honestly labelled and is never presented as an LLM.
"""
from __future__ import annotations

import os

BANNED_MODEL_SUBSTRINGS = ("gemma",)


class ModelPolicyError(Exception):
    pass


def is_banned_model(model_id: str) -> bool:
    return any(b in (model_id or "").lower() for b in BANNED_MODEL_SUBSTRINGS)


def check_model_allowed(model_id: str) -> None:
    if is_banned_model(model_id):
        raise ModelPolicyError(
            f"model '{model_id}' is excluded by policy (no Gemma)")


class ModelRegistry:
    def __init__(self):
        self.models: dict = {}
        for model in (
            {"model_id": "nvidia/nemotron-3.5-lightning", "provider": "nvidia",
             "base_url_env": "NVIDIA_BASE_URL", "api_key_env": "NVIDIA_API_KEY",
             "default_base_url": "https://integrate.api.nvidia.com/v1",
             "priority": 1},
            {"model_id": "minimax/m3.1-flash", "provider": "minimax",
             "base_url_env": "MINIMAX_BASE_URL", "api_key_env": "MINIMAX_API_KEY",
             "default_base_url": "https://api.minimax.io/v1", "priority": 2},
            {"model_id": "local/llama.cpp", "provider": "llama.cpp",
             "base_url_env": "LLAMACPP_BASE_URL",
             "api_key_env": "LLAMACPP_API_KEY",
             "default_base_url": "http://127.0.0.1:8080/v1", "priority": 3},
            {"model_id": "openai-compatible/custom", "provider": "custom",
             "base_url_env": "MCA_X_LLM_BASE_URL",
             "api_key_env": "MCA_X_LLM_API_KEY",
             "default_base_url": "", "priority": 4},
            {"model_id": "local/extractive-fallback", "provider": "local",
             "base_url_env": "", "api_key_env": "", "default_base_url": "",
             "priority": 99,
             "notes": "NOT an LLM. Extractive answer from retrieved records."},
        ):
            self.register(model)

    def register(self, model: dict) -> dict:
        check_model_allowed(model.get("model_id", ""))
        self.models[model["model_id"]] = model
        return model

    def list_models(self, env=None) -> list:
        env = os.environ if env is None else env
        out = []
        for m in sorted(self.models.values(), key=lambda x: x["priority"]):
            if m["provider"] == "local":
                configured = True
            elif m["provider"] in ("llama.cpp", "custom"):
                configured = bool(env.get(m["base_url_env"]))
            else:
                configured = bool(env.get(m["api_key_env"]))
            out.append({"model_id": m["model_id"], "provider": m["provider"],
                        "priority": m["priority"], "configured": configured,
                        "is_llm": m["provider"] != "local"})
        return out

    def resolve_order(self, requested: str | None = None) -> list:
        if requested:
            check_model_allowed(requested)
            if requested in self.models:
                return [self.models[requested]]
            return [{"model_id": requested, "provider": "custom",
                     "base_url_env": "MCA_X_LLM_BASE_URL",
                     "api_key_env": "MCA_X_LLM_API_KEY",
                     "default_base_url": "", "priority": 4}]
        return sorted(self.models.values(), key=lambda x: x["priority"])


REGISTRY = ModelRegistry()

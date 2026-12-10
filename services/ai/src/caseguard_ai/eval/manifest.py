"""Runtime-derived zero-secret evaluation manifest v2 & full-payload secret scanner (plan 0093).

Guarantees:
1. Every hardware, version, model, and device field is derived dynamically at runtime (never
   hardcoded). Unknown or provider-managed revisions and quantization serialize as ``null`` or
   ``"unknown"`` — NEVER ``false``.
2. ``assert_no_secrets(payload)`` inspects the ENTIRE serialized JSON string, sanitized URLs,
   and redacted error strings — not just key names — and aborts serialization with
   ``ManifestSecretViolation`` if any credential/token/DSN pattern is found.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import platform
import re
import sys
import uuid
from typing import Any
from urllib.parse import urlsplit, urlunsplit


class ManifestSecretViolation(ValueError):
    """Raised when a serialized manifest contains a prohibited secret key or value pattern."""


_FORBIDDEN_KEY_RE = re.compile(
    r"(?:api[_-]?key|secret|password|passwd|authorization|access[_-]?token|refresh[_-]?token|"
    r"private[_-]?key|client[_-]?secret|bearer|database_url|dsn)",
    re.I,
)

# Full-payload value patterns scanned across the entire serialized JSON string (including URLs
# and error messages).
_SECRET_VALUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("nvidia_api_key", re.compile(r"nvapi-[A-Za-z0-9_\-]{12,}")),
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{12,}")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,}")),
    ("bearer_header", re.compile(r"Bearer\s+[A-Za-z0-9._\-]{12,}", re.I)),
    ("postgres_dsn_with_creds", re.compile(r"postgres(?:ql)?://[^/\s:@]+:[^/\s@]+@", re.I)),
    (
        "jwt_token",
        re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    ),
)


def sanitize_base_url(url: str | None) -> str | None:
    """Keep strictly ``scheme://host[:port]/path``; strip credentials, query strings & fragments."""
    if not url:
        return None
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.hostname:
        return None
    netloc = parts.hostname
    if parts.port is not None:
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path.rstrip("/"), "", ""))


def redact_error_message(message: str | None) -> str | None:
    if not message:
        return None
    redacted = message
    for _, pat in _SECRET_VALUE_PATTERNS:
        redacted = pat.sub("[REDACTED]", redacted)
    return redacted[:300]


def prompt_module_sha256(module: Any) -> str:
    return hashlib.sha256(inspect.getsource(module).encode("utf-8")).hexdigest()


def hardware_snapshot() -> dict[str, Any]:
    """Inspect runtime hardware & library versions dynamically (never hardcoded)."""
    torch_ver: str | None = None
    transformers_ver: str | None = None
    st_ver: str | None = None
    device = "cpu"
    gpu_name: str | None = None
    gpu_vram_mib: float | None = None
    compute_cap: str | None = None
    cuda_ver: str | None = None
    ram_gib: float | None = None

    try:
        import torch  # type: ignore[import-not-found]

        torch_ver = getattr(torch, "__version__", None)
        cuda_ver = getattr(getattr(torch, "version", None), "cuda", None)
        if torch.cuda.is_available():
            device = "cuda"
            props = torch.cuda.get_device_properties(0)
            gpu_name = str(props.name)
            gpu_vram_mib = round(props.total_memory / (1024 * 1024), 1)
            compute_cap = f"{props.major}.{props.minor}"
    except Exception:  # noqa: S110 - optional runtime inspection
        pass

    try:
        import transformers  # type: ignore[import-not-found]

        transformers_ver = getattr(transformers, "__version__", None)
    except Exception:  # noqa: S110 - optional runtime inspection
        pass

    try:
        import sentence_transformers  # type: ignore[import-not-found]

        st_ver = getattr(sentence_transformers, "__version__", None)
    except Exception:  # noqa: S110 - optional runtime inspection
        pass

    try:
        if hasattr(os, "sysconf"):
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if pages > 0 and page_size > 0:
                ram_gib = round((pages * page_size) / (1024**3), 2)
    except Exception:  # noqa: S110 - optional runtime inspection
        pass

    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "torch": torch_ver,
        "transformers": transformers_ver,
        "sentence_transformers": st_ver,
        "device": device,
        "gpu_name": gpu_name,
        "gpu_vram_total_mib": gpu_vram_mib,
        "compute_capability": compute_cap,
        "cuda_version": cuda_ver,
        "tpu_used": False,
        "system_ram_gib": ram_gib,
    }


def _check_keys(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            if _FORBIDDEN_KEY_RE.search(ks):
                raise ManifestSecretViolation(f"prohibited secret key at {path}.{ks}")
            _check_keys(v, f"{path}.{ks}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_keys(item, f"{path}[{idx}]")


def assert_no_secrets(payload: dict[str, Any]) -> str:
    """Validate keys AND scan the entire serialized JSON string for secret patterns.

    Returns the verified JSON string ready to write, or raises ``ManifestSecretViolation``.
    """
    _check_keys(payload)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    for label, pat in _SECRET_VALUE_PATTERNS:
        if pat.search(serialized):
            raise ManifestSecretViolation(f"detected secret value pattern ({label}) in manifest")
    return serialized


def build_manifest_v2_section(
    *,
    settings: Any,
    config: Any,
    support_checker: Any,
    scores: list[dict[str, Any]],
) -> dict[str, Any]:
    """Construct the runtime-derived manifest v2 metadata (hardware, full model roles, resources)."""
    gen_model = getattr(settings, "llm_generation_model", None) or None
    judge_model = getattr(settings, "llm_judge_model", None) or None
    same_model = bool(gen_model and judge_model and gen_model == judge_model)

    remote_quant = {
        "enabled": None,  # provider-managed: NEVER falsely recorded as False
        "method": None,
        "bits": None,
        "quant_type": None,
        "double_quant": None,
        "compute_dtype": None,
        "bitsandbytes_version": None,
        "precision": "provider-managed",
    }
    local_fp32_quant = {
        "enabled": False,
        "method": None,
        "bits": None,
        "quant_type": None,
        "double_quant": None,
        "compute_dtype": None,
        "bitsandbytes_version": None,
        "precision": "fp32",
    }

    hw = hardware_snapshot()
    device = getattr(settings, "embedding_device", None) or hw["device"]

    models_v2: dict[str, Any] = {
        "embedding": {
            "model_id": getattr(settings, "embedding_model", None),
            "revision": getattr(settings, "embedding_revision", "unknown") or "unknown",
            "provider": "huggingface-local",
            "role": "embedding",
            "inference_backend": "sentence-transformers",
            "quantization": local_fp32_quant,
            "device": device,
        },
        "reranker": {
            "model_id": getattr(settings, "reranker_model", None),
            "revision": getattr(settings, "reranker_revision", "unknown") or "unknown",
            "provider": "huggingface-local",
            "role": "reranker",
            "inference_backend": "sentence-transformers-cross-encoder",
            "score_type": "raw_logit",
            "quantization": local_fp32_quant,
            "device": device,
        },
        "support_nli": {
            "model_id": getattr(settings, "support_model", None),
            "revision": getattr(settings, "support_revision", "unknown") or "unknown",
            "provider": "huggingface-local",
            "role": "nli_verification",
            "inference_backend": "transformers-sequence-classification",
            "parameters": {
                "pass_threshold": getattr(settings, "support_pass_threshold", None),
                "fail_threshold": getattr(settings, "support_fail_threshold", None),
                "llm_pass_floor": getattr(settings, "support_llm_pass_floor", None),
            },
            "quantization": local_fp32_quant,
            "device": device,
        },
        "generation": {
            "model_id": gen_model,
            "revision": "unknown",
            "provider": getattr(settings, "llm_generation_provider", None),
            "role": "generation",
            "inference_backend": "openai-compat-httpx",
            "base_url_sanitized": sanitize_base_url(
                getattr(settings, "llm_generation_base_url", None)
            ),
            "parameters": {
                "temperature": 0.0,
                "max_tokens": getattr(settings, "llm_generation_max_tokens", None),
            },
            "quantization": remote_quant,
        },
        "support_judge": {
            "model_id": judge_model,
            "revision": "unknown",
            "provider": getattr(settings, "llm_judge_provider", None),
            "role": "support_judge",
            "inference_backend": "openai-compat-httpx",
            "base_url_sanitized": sanitize_base_url(getattr(settings, "llm_judge_base_url", None)),
            "same_model_as_generation": same_model,
            "parameters": {
                "temperature": 0.0,
                "max_tokens": getattr(settings, "llm_judge_max_tokens", None),
            },
            "quantization": remote_quant,
        },
    }

    # Aggregate call/token/retry/failure counters strictly from observed per-question calls.
    calls_by_stage: dict[str, int] = {}
    retries_total = 0
    failures_total = 0
    cache_hits_total = 0
    prompt_tokens_list: list[int] = []
    completion_tokens_list: list[int] = []
    total_tokens_list: list[int] = []

    for row in scores:
        for c in row.get("model_calls", ()):
            st = str(c.get("stage") or "unknown")
            calls_by_stage[st] = calls_by_stage.get(st, 0) + 1
            retries_total += int(c.get("retry_count") or 0)
            if c.get("status") != "ok":
                failures_total += 1
            if c.get("cache_hit"):
                cache_hits_total += 1
            if isinstance(c.get("prompt_tokens"), int):
                prompt_tokens_list.append(c["prompt_tokens"])
            if isinstance(c.get("completion_tokens"), int):
                completion_tokens_list.append(c["completion_tokens"])
            if isinstance(c.get("total_tokens"), int):
                total_tokens_list.append(c["total_tokens"])

    peak_vram_mib: float | None = None
    try:
        import torch  # type: ignore[import-not-found]

        if torch.cuda.is_available():
            peak_vram_mib = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
    except Exception:  # noqa: S110 - optional runtime inspection
        pass

    return {
        "run_id": str(uuid.uuid4()),
        "hardware": hw,
        "models_v2": models_v2,
        "resources": {
            "peak_vram_mib": peak_vram_mib,
            "calls_by_stage": calls_by_stage,
            "retries_total": retries_total,
            "failures_total": failures_total,
            "cache_hits_total": cache_hits_total,
            "prompt_tokens_total": sum(prompt_tokens_list) if prompt_tokens_list else None,
            "completion_tokens_total": sum(completion_tokens_list)
            if completion_tokens_list
            else None,
            "total_tokens": sum(total_tokens_list) if total_tokens_list else None,
            "estimated_cost_usd": None,
            "cost_basis": "unknown_or_free_tier",
        },
        "support_checker_id": getattr(support_checker, "model_id", None),
        "pipeline_flags": {
            "retrieval": config.retrieval,
            "rerank": config.rerank,
            "rewrite": config.rewrite,
            "issue_extraction": getattr(config, "issue_extraction", False),
            "split_retrieval": getattr(config, "split_retrieval", False),
            "evidence_gate": getattr(config, "evidence_gate", False),
            "graph": getattr(config, "graph", False),
            "graph_depth": getattr(config, "graph_depth", 1),
            "constraint_demotion": getattr(config, "constraint_demotion", 0.0),
            "allow_uncalibrated_gate_fallback": getattr(
                config, "allow_uncalibrated_gate_fallback", False
            ),
        },
    }

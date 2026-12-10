"""Unit tests for runtime-derived zero-secret manifest v2 & full-payload secret scanner (plan 0093)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from caseguard_ai.eval.manifest import (
    ManifestSecretViolation,
    assert_no_secrets,
    build_manifest_v2_section,
    redact_error_message,
    sanitize_base_url,
)
from caseguard_ai.research.answer import DEFAULT_PIPELINE


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"config": {"api_key": "plain"}},
        {
            "nested": {
                "url": "https://" + "usr" + ":" + "pwd" + "@example.com/v1",
                "note": "postgresql://" + "u" + ":" + "p" + "@127.0.0.1:5432/db",
            }
        },
        {"error_message_redacted": "Failed with " + "nv" + "api-" + "AbCdEf1234567890xyz"},
        {"error_message_redacted": "Authorization: " + "Bearer " + "supersecretoken123456789"},
        {"error_message_redacted": "token " + "hf" + "_" + "abcdefghijklm123456"},
        {"error_message_redacted": "key " + "sk" + "-proj" + "1234567890abcdef"},
    ],
)
def test_full_payload_secret_scanner_blocks_keys_urls_and_error_strings(bad_payload) -> None:
    with pytest.raises(ManifestSecretViolation):
        assert_no_secrets(bad_payload)


def test_sanitize_base_url_strips_creds_and_query() -> None:
    raw = "https://" + "usr" + ":" + "pwd" + "@integrate.api.nvidia.com/v1?token=abc#frag"
    assert sanitize_base_url(raw) == "https://integrate.api.nvidia.com/v1"
    assert sanitize_base_url(None) is None


def test_redact_error_message_scrubs_leaked_tokens() -> None:
    fake_bearer = "Bearer " + "abcdef1234567890"
    fake_nim = "nv" + "api-" + "1234567890abcdef"
    msg = redact_error_message(f"Upstream failed: {fake_bearer} and {fake_nim}")
    assert msg is not None
    assert "abcdef1234567890" not in msg
    assert ("nv" + "api-") not in msg
    assert "[REDACTED]" in msg


def test_manifest_v2_records_provider_managed_quantization_as_null_never_false() -> None:
    settings = SimpleNamespace(
        embedding_model="BAAI/bge-m3",
        embedding_revision="rev-emb",
        embedding_device="cpu",
        reranker_model="BAAI/bge-reranker-v2-m3",
        reranker_revision="rev-rr",
        support_model="MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7",
        support_revision="rev-nli",
        support_pass_threshold=0.7,
        support_fail_threshold=0.7,
        support_llm_pass_floor=0.2,
        llm_generation_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        llm_generation_provider="nvidia-nim",
        llm_generation_base_url="https://integrate.api.nvidia.com/v1",
        llm_generation_max_tokens=4096,
        llm_judge_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        llm_judge_provider="nvidia-nim",
        llm_judge_base_url="https://integrate.api.nvidia.com/v1",
        llm_judge_max_tokens=1024,
    )
    m = build_manifest_v2_section(
        settings=settings,
        config=DEFAULT_PIPELINE,
        support_checker=SimpleNamespace(model_id="nli"),
        scores=[
            {
                "id": "dev-001",
                "model_calls": [
                    {
                        "stage": "generation",
                        "status": "ok",
                        "retry_count": 0,
                        "cache_hit": False,
                        "prompt_tokens": 100,
                        "completion_tokens": 50,
                        "total_tokens": 150,
                    },
                    {
                        "stage": "evidence_gate",
                        "status": "error",
                        "retry_count": 1,
                        "cache_hit": False,
                    },
                ],
            }
        ],
    )
    assert m["models_v2"]["generation"]["quantization"]["enabled"] is None
    assert m["models_v2"]["generation"]["quantization"]["precision"] == "provider-managed"
    assert m["models_v2"]["support_judge"]["same_model_as_generation"] is True
    assert m["resources"]["calls_by_stage"] == {"generation": 1, "evidence_gate": 1}
    assert m["resources"]["retries_total"] == 1
    assert m["resources"]["failures_total"] == 1
    assert m["resources"]["total_tokens"] == 150
    assert m["resources"]["estimated_cost_usd"] is None
    # Serializes cleanly through the full-payload secret scanner.
    serialized = assert_no_secrets(m)
    assert '"run_id"' in serialized

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "label_sample.py"
SPEC = importlib.util.spec_from_file_location("label_sample", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
label_sample = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = label_sample
SPEC.loader.exec_module(label_sample)


def test_reads_matching_full_text_from_local_partition_jsonl(tmp_path: Path) -> None:
    corpus = tmp_path / "partitions"
    documents = corpus / "shc-civil" / "documents"
    documents.mkdir(parents=True)
    record_path = documents / "shc_caselaw.jsonl"
    record_path.write_text(
        '{"id":"shc_caselaw-target","full_text":"  Judgment text\\nfrom local corpus.  "}\n'
        '{"id":"shc_caselaw-other","full_text":"Not this row."}\n',
        encoding="utf-8",
    )
    label_sample.LOCAL_PARTITIONS = corpus

    index = label_sample.index_texts(None, {"shc_caselaw-target"})
    text = label_sample.read_text(
        {"document_id": "doc-id", "collector_id": "shc_caselaw-target"}, index
    )

    assert text == "Judgment text from local corpus."


def test_explicit_text_directory_is_an_additional_lookup_source(tmp_path: Path) -> None:
    folder = tmp_path / "text"
    folder.mkdir()
    (folder / "doc-id.txt").write_text("Judgment from text file.", encoding="utf-8")
    label_sample.LOCAL_PARTITIONS = tmp_path / "missing-partitions"

    index = label_sample.index_texts(folder, {"doc-id"})

    assert (
        label_sample.read_text({"document_id": "doc-id", "collector_id": "collector-id"}, index)
        == "Judgment from text file."
    )


def test_official_http_url_is_rendered_as_a_clickable_terminal_link() -> None:
    url = "https://example.test/judgment"

    link = label_sample.clickable_url(url)

    assert link == f"\x1b]8;;{url}\x1b\\{url}\x1b]8;;\x1b\\"


def test_missing_text_display_uses_the_clickable_official_url(capsys) -> None:
    url = "https://example.test/judgment"

    label_sample.show(
        {"official_url": url},
        pos=0,
        total=1,
        done=0,
        text=None,
        chars=1200,
    )

    output = capsys.readouterr().out
    assert "No local judgment text found" in output
    assert label_sample.clickable_url(url) in output


def test_invalid_or_control_character_url_is_not_wrapped_as_a_terminal_link() -> None:
    assert label_sample.clickable_url("file:///private/judgment") == "file:///private/judgment"
    assert label_sample.clickable_url("https://example.test/\x1b]8;;evil") == (
        "https://example.test/\x1b]8;;evil"
    )

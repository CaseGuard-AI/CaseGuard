"""The Urdu / Roman-Urdu flow (#281, PRD §8.3, FR-LANG-1).

Fakes only, no network: detection on the test set's own phrasings, the translate step, the
dense / sparse query split, answer-v2 parsing with and without English claims, the trust layer
reading the English claim, and (with AI_TEST_DATABASE_URL) the route end to end.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine

from caseguard_ai.eval.testset import ROOT as TESTSET
from caseguard_ai.research import answer
from caseguard_ai.research.language import detect
from caseguard_ai.research.parse import parse_reply
from caseguard_ai.research.prompts import answer_v1, answer_v2, translate_v1, translate_v2
from caseguard_ai.retrieval import hybrid
from caseguard_ai.retrieval.hybrid import Passage, Retrieval, Scope
from caseguard_ai.trust import existence, verify
from caseguard_ai.trust.support import StubSupportChecker, SupportResult
from tests.test_answer import AI_URL, _rows, conforms, p
from tests.test_answer import ask as ask  # noqa: F401  (fixture)
from tests.test_answer import engine as engine  # noqa: F401  (fixture)
from tests.test_eval_run import FakeEmbedder, FakeGateway, FakeReranker

# ── detection ──────────────────────────────────────────────────────────────────────────────


def _phrasings() -> list[tuple[str, str, str]]:
    out = []
    for split in ("dev", "heldout"):
        for line in (TESTSET / f"{split}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            out.append((row["id"], row["question"], "en"))
            if "urdu" in row:
                out.append((row["id"], row["urdu"], "ur"))
                out.append((row["id"], row["roman_urdu"], "roman_ur"))
    return out


def test_every_test_set_phrasing_is_detected() -> None:
    rows = _phrasings()
    wrong = [(rid, want, detect(q)) for rid, q, want in rows if detect(q) != want]
    assert wrong == []
    assert sum(w == "ur" for _, _, w in rows) == sum(w == "roman_ur" for _, _, w in rows) >= 15


@pytest.mark.parametrize(
    "question",
    [
        "What is the punishment of qatl-i-amd?",
        "bail refused in qatl-i-amd case",
        "Is bail available per se under section 497 CrPC?",
        "Can a decree be set aside ex parte, and who may apply?",
        "What does the Qanun-e-Shahadat Order say about a confession to a police officer?",
        "Can the wali waive the right of qisas?",
        "Is a writ of habeas corpus maintainable for a minor?",
        "",
        "302",
    ],
)
def test_english_legal_questions_stay_english(question: str) -> None:
    assert detect(question) == "en"


@pytest.mark.parametrize(
    ("question", "want"),
    [
        ("Kya bail mil sakti hai?", "roman_ur"),
        ("zamanat kaise milti hai", "roman_ur"),
        ("دفعہ 302 PPC کے تحت سزا کیا ہے؟", "ur"),
    ],
)
def test_urdu_and_roman_urdu(question: str, want: str) -> None:
    assert detect(question) == want


# ── the translate step and the query split ─────────────────────────────────────────────────

ROMAN = "Chori ki saza kya hai?"
URDU = "چوری کی سزا کیا ہے؟"
ENGLISH = "What is the punishment for theft?"


class _Engine:
    def connect(self) -> Any:
        return self

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


def _scripted(messages: list[dict[str, str]]) -> str:
    if messages[0]["content"] == translate_v2.SYSTEM:
        return f"English: {ENGLISH}\n"
    return "NOT_ANSWERABLE"


def _translations(gateway: FakeGateway) -> list[Any]:
    """The translate calls; production also makes a rewrite call (#303), tested elsewhere."""
    return [c for c in gateway.calls if c[0]["content"] == translate_v2.SYSTEM]


def _generate(
    monkeypatch: pytest.MonkeyPatch, question: str, language: str | None = None
) -> tuple[answer.Generated, FakeGateway, dict[str, Any]]:
    seen: dict[str, Any] = {}

    def fake_retrieve(_conn: Any, q: str, *_: Any, **kwargs: Any) -> Retrieval:
        seen["question"] = q
        seen.update(kwargs)
        return Retrieval(passages=[])

    monkeypatch.setattr(answer, "retrieve", fake_retrieve)
    gateway = FakeGateway(_scripted)
    q = answer.Question(
        uuid.uuid4(), question, Scope(uuid.uuid4(), uuid.uuid4()), language=language
    )
    g = answer.generate(
        _Engine(),  # type: ignore[arg-type]
        q,
        gateway=gateway,  # type: ignore[arg-type]
        embedder=FakeEmbedder(),  # type: ignore[arg-type]
        reranker=FakeReranker(),  # type: ignore[arg-type]
        support_checker=StubSupportChecker(),
    )
    return g, gateway, seen


def test_a_roman_urdu_question_is_translated_and_both_versions_are_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    g, gateway, seen = _generate(monkeypatch, ROMAN)
    (call,) = _translations(gateway)
    assert call[0]["content"] == translate_v2.SYSTEM
    assert call[1]["content"] == f"Question (Roman Urdu): {ROMAN}\nEnglish:"
    assert g.language == "roman_ur" and g.translation == ENGLISH
    assert g.models["question_language"] == "roman_ur"
    assert g.models["question_original"] == ROMAN and g.models["question_en"] == ENGLISH
    assert g.models["translate_prompt"] == "translate-v2"
    assert g.models["prompt"] == "answer-v2" and g.models["language"] == "roman_ur"
    # Every search reads the English: bge-m3 embeds Roman Urdu poorly (#292).
    assert seen["question"] == ENGLISH


def test_an_urdu_script_question_is_searched_in_english(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    g, _, seen = _generate(monkeypatch, URDU)
    assert g.language == "ur" and g.translation == ENGLISH
    # Every search reads the English, the dense one included: embedding the Urdu script
    # missed PPC s.447 where the translation ranked it first (#303).
    assert seen["question"] == ENGLISH and "dense_question" not in seen


def test_an_english_question_is_never_translated(monkeypatch: pytest.MonkeyPatch) -> None:
    g, gateway, seen = _generate(monkeypatch, "What is the punishment of qatl-i-amd?")
    assert _translations(gateway) == []
    assert g.language == "en" and g.translation is None
    assert seen["question"] == "What is the punishment of qatl-i-amd?"
    assert g.models["prompt"] == "answer-v1"
    assert not {"language", "question_language", "question_original"} & set(g.models)


def test_the_callers_language_wins_but_english_text_is_not_translated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    g, gateway, _ = _generate(monkeypatch, "What is the punishment of qatl-i-amd?", "ur")
    assert _translations(gateway) == [] and g.language == "ur" and g.models["prompt"] == "answer-v2"
    g, gateway, _ = _generate(monkeypatch, ROMAN, "en")  # answered in English, still translated
    assert (
        len(_translations(gateway)) == 1
        and g.language == "en"
        and g.models["prompt"] == "answer-v1"
    )
    assert g.translation == ENGLISH


def test_an_empty_translation_falls_back_to_the_question(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(answer, "retrieve", lambda *_a, **_k: Retrieval(passages=[]))
    q = answer.Question(uuid.uuid4(), ROMAN, Scope(uuid.uuid4(), uuid.uuid4()))
    english, model = answer.translate(FakeGateway(lambda _m: "  \n"), q, "roman_ur")  # type: ignore[arg-type]
    assert (english, model) == (ROMAN, "qwen2.5:7b")


def test_translate_v2_names_the_legal_terms_v1_got_wrong() -> None:
    # #303: v1 read "dad rasi" as evidence and "mudakhlat-e-beja" as interference.
    assert "dad rasi = relief" in translate_v2.SYSTEM
    assert "mudakhlat-e-beja = trespass" in translate_v2.SYSTEM
    assert "داد رسی" in translate_v2.SYSTEM and "مداخلت بے جا" in translate_v2.SYSTEM
    # Only the instructions changed: the message and the reply parsing are v1's.
    assert translate_v2.parse is translate_v1.parse
    assert translate_v2.user_message("x", "roman_ur") == translate_v1.user_message("x", "roman_ur")
    assert translate_v1.VERSION == "translate-v1" and translate_v2.VERSION == "translate-v2"


def test_translate_v1_reads_one_line() -> None:
    assert translate_v1.parse('English: "What is bail?"\nNote: x') == "What is bail?"
    assert translate_v1.parse("\n\nWhat is bail?") == "What is bail?"
    assert translate_v1.parse("") == ""


def test_every_search_reads_the_question_it_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    embedded: list[str] = []
    sparse_q: list[str] = []
    reranked: list[str] = []

    class Embedder(FakeEmbedder):
        def embed(self, texts: list[str]) -> list[list[float]]:
            embedded.extend(texts)
            return [[0.0] for _ in texts]

    class Reranker(FakeReranker):
        def score(self, question: str, texts: list[str]) -> list[float]:
            reranked.append(question)
            return [0.0 for _ in texts]

    monkeypatch.setattr(hybrid, "check_corpus", lambda *_: None)
    monkeypatch.setattr(hybrid, "dense_search", lambda *_a, **_k: [])

    def sparse(_c: Any, q: str, *_a: Any, **_k: Any) -> list[Any]:
        sparse_q.append(q)
        return []

    monkeypatch.setattr(hybrid, "sparse_search", sparse)
    monkeypatch.setattr(hybrid, "_passages", lambda *_: {})
    scope = Scope(uuid.uuid4(), uuid.uuid4())
    hybrid.retrieve(None, ENGLISH, scope, Embedder(), Reranker())  # type: ignore[arg-type]
    # One query for all three (#303): the dense search no longer takes a separate original.
    assert (embedded, sparse_q, reranked) == ([ENGLISH], [ENGLISH], [ENGLISH])


# ── answer-v2 ──────────────────────────────────────────────────────────────────────────────

V2_REPLY = """ANSWER:
Qatl-e-amd (qatl-i-amd) ki saza maut (death) hai [[p:1]]. Is mein qisas bhi hai [[p:2]] [[p:1]].
QUOTES:
[p:1] "punished with death as qisas"
[p:2] "qisas"
ENGLISH CLAIMS:
[p:1] Qatl-i-amd is punished with death.
[p:2] [p:1] "It also includes qisas [[p:2]]."
"""


def test_answer_v2_glosses_go_to_their_markers() -> None:
    reply = parse_reply(V2_REPLY)
    assert reply.answerable and reply.quotes == {1: '"punished with death as qisas"', 2: '"qisas"'}
    assert [(m.passage, m.gloss) for m in reply.markers] == [
        (1, "Qatl-i-amd is punished with death."),
        (2, "It also includes qisas."),
        (1, "It also includes qisas."),
    ]
    assert reply.markers[0].claim == "Qatl-e-amd (qatl-i-amd) ki saza maut (death) hai."
    assert "ENGLISH" not in reply.text


def test_answer_v2_without_glosses_still_parses() -> None:
    reply = parse_reply(V2_REPLY.split("ENGLISH CLAIMS:")[0])
    assert reply.answerable and len(reply.markers) == 3
    assert all(m.gloss is None for m in reply.markers) and reply.glosses == {}


def test_an_answer_v1_reply_is_read_as_before() -> None:
    reply = parse_reply('ANSWER:\nDeath as qisas [[p:1]].\nQUOTES:\n[p:1] "death as qisas"')
    assert reply.markers[0].gloss is None and reply.quotes == {1: '"death as qisas"'}
    assert reply.glosses == {}


def test_answer_v2_asks_for_english_claims_and_verbatim_quotes() -> None:
    msg = answer_v2.user_message("Chori ki saza?", [("PPC — s. 379", "text")], "roman_ur", ENGLISH)
    assert "Write the ANSWER in Roman Urdu" in msg and "ENGLISH CLAIMS" in msg
    assert f"Question in English: {ENGLISH}" in msg
    assert "Never translate a quote" in answer_v2.SYSTEM
    assert answer_v2.VERSION == "answer-v2" and answer_v1.VERSION == "answer-v1"


# ── the trust layer reads the English claim ────────────────────────────────────────────────


class Recording:
    model_id = "fake/support"

    def __init__(self) -> None:
        self.claims: list[str] = []

    def check(self, claim: str, evidence: str, **_: Any) -> SupportResult:
        self.claims.append(claim)
        return SupportResult("pass", 0.9, "scripted")


def _verify(
    monkeypatch: pytest.MonkeyPatch, raw: str, language: str | None
) -> tuple[verify.Verified, Recording]:
    class Checked:
        passed, span, reason = True, "punished with death as qisas", None

    monkeypatch.setattr(existence, "check", lambda *_: Checked())
    numbered = {
        n: Passage("corpus", uuid.uuid4(), uuid.uuid4(), "t", "s. 302", "302", False, False)
        for n in (1, 2)
    }
    support = Recording()
    out = verify.verify_markers(
        None,  # type: ignore[arg-type]
        parse_reply(raw),
        numbered,
        support_checker=support,
        allowed_providers=None,
        languages={},
        now=datetime.now(UTC),
        stale_days=None,
        answer_language=language,
    )
    return out, support


def test_the_support_check_reads_the_english_gloss(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = V2_REPLY.replace('[p:2] [p:1] "It also includes qisas [[p:2]]."', "")
    out, support = _verify(monkeypatch, raw, "roman_ur")
    assert support.claims[0] == "Qatl-i-amd is punished with death."
    assert support.claims[1] == "Is mein qisas bhi hai."  # no gloss: the user-language claim
    first, second, _ = out.citations
    assert first.claim == "Qatl-e-amd (qatl-i-amd) ki saza maut (death) hai."  # shown as written
    assert first.checks["claim_language"] == "en"
    assert first.checks["claim_en"] == "Qatl-i-amd is punished with death."
    assert second.checks["claim_language"] == "roman_ur" and "claim_en" not in second.checks


def test_english_answers_record_nothing_new(monkeypatch: pytest.MonkeyPatch) -> None:
    for language in (None, "en"):
        out, support = _verify(monkeypatch, V2_REPLY, language)
        assert support.claims[0] == "Qatl-e-amd (qatl-i-amd) ki saza maut (death) hai."
        assert all("claim_language" not in c.checks for c in out.citations)


# ── the route, end to end ──────────────────────────────────────────────────────────────────


def _roman_reply(messages_last: str) -> str:
    if messages_last.startswith("Question (Roman Urdu)"):
        return "What is the punishment of qatl-i-amd?"
    n = p(messages_last, "s. 302")
    return (
        f"ANSWER:\nQatl-e-amd ki saza qisas ke taur par maut hai [[p:{n}]].\n"
        f'QUOTES:\n[p:{n}] "be punished with death as qisas"\n'
        f"ENGLISH CLAIMS:\n[p:{n}] Qatl-i-amd is punished with death as qisas.\n"
    )


@pytest.mark.skipif(not AI_URL, reason="needs AI_TEST_DATABASE_URL (set in CI)")
def test_a_roman_urdu_question_end_to_end(ask: Any, engine: Engine) -> None:  # noqa: F811
    question = "Qatl-e-amd ki saza kya hai?"
    body = ask(_roman_reply, question=question).json()
    conforms("Answer", body)
    assert body["answerable"] is True and body["language"] == "roman_ur"
    (citation,) = body["citations"]
    assert citation["claim"] == "Qatl-e-amd ki saza qisas ke taur par maut hai."
    assert citation["quote"] == "be punished with death as qisas"  # verbatim (FR-RES-10)
    assert citation["verification"]["checks"]["claim_language"] == "en"
    assert ask.support.calls[0][0] == "Qatl-i-amd is punished with death as qisas."
    translate_call, answer_call = ask.gateways[-1].calls
    assert translate_call[0]["content"] == translate_v2.SYSTEM
    assert answer_call[0]["content"] == answer_v2.SYSTEM
    (trace,) = _rows(
        engine, "SELECT models FROM ai.answer_traces WHERE request_id = :r", r=body["requestId"]
    )
    assert trace.models["prompt"] == "answer-v2" and trace.models["translate_prompt"] == (
        "translate-v2"
    )
    assert trace.models["question_original"] == question
    assert trace.models["question_en"] == "What is the punishment of qatl-i-amd?"


# ── eval: --language and compare-lang (FR-LANG-1) ──────────────────────────────────────────

ROW_UR: dict[str, Any] = {
    "id": "dev-902",
    "question": "What is the punishment of qatl-i-amd?",
    "urdu": "قتل عمد کی سزا کیا ہے؟",
    "roman_urdu": "Qatl-e-amd ki saza kya hai?",
    "needs_native_review": True,
    "domain": "criminal",
    "answerable": True,
    "gold": [{"act": "PPC", "section": "302", "heading": "Punishment of qatl-i-amd"}],
    "reference_answer": "be punished with death as qisas",
    "as_of": None,
}


def test_question_for_uses_the_rows_phrasing() -> None:
    from caseguard_ai.eval import run as ev

    assert ev.question_for(ROW_UR, None).question == ROW_UR["question"]
    q = ev.question_for(ROW_UR, None, "roman_ur")
    assert (q.question, q.language) == (ROW_UR["roman_urdu"], "roman_ur")
    q = ev.question_for(ROW_UR, None, "ur")
    assert (q.question, q.language) == (ROW_UR["urdu"], "ur")


def test_a_language_run_records_its_language_and_prompts(tmp_path: Any) -> None:
    from caseguard_ai.eval import run as ev
    from tests.test_eval_run import FakeSettings

    config = ev.configuration(
        "B2", ev.BASELINES["B2"], FakeSettings(), StubSupportChecker(), language="ur"
    )
    assert config["language"] == "ur"
    assert config["prompts"] == {
        "answer": "answer-v2",
        "translate": "translate-v2",
        "support": "support-v1",
        "rewrite": "rewrite-v1",
    }
    english = ev.configuration("B2", ev.BASELINES["B2"], FakeSettings(), StubSupportChecker())
    assert "language" not in english and english["prompts"]["answer"] == "answer-v1"
    started = datetime(2026, 11, 29, 10, 0, 0, tzinfo=UTC)
    assert ev.run_file_name(started, "B2", language="roman_ur").endswith("-B2-roman_ur.json")
    assert ev.run_file_name(started, "B2").endswith("Z-B2.json")
    args = ev.parse_args(["--language", "roman_ur"])
    assert args.language == "roman_ur" and ev.parse_args([]).language is None


def test_cmd_run_asks_only_the_rows_with_that_phrasing(tmp_path: Any) -> None:
    from caseguard_ai.eval import run as ev
    from tests.test_eval_run import ROW_302, FakeSettings, NoEngine

    root = tmp_path / "testset"
    root.mkdir()
    (root / "dev.jsonl").write_text(
        json.dumps(ROW_302) + "\n" + json.dumps(ROW_UR, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    gateways: list[FakeGateway] = []

    def build(config: Any, providers: Any) -> tuple[Any, Any]:
        gateway = FakeGateway(lambda _m: "ANSWER:\nSection 302 of the Pakistan Penal Code.")
        gateways.append(gateway)
        return (
            ev.Pipeline(
                NoEngine(), gateway, FakeEmbedder(), FakeReranker(), StubSupportChecker(), config
            ),
            FakeSettings(),
        )

    out = tmp_path / "runs"
    args = ev.parse_args(["--baseline", "B0", "--language", "roman_ur", "--out", str(out)])
    assert ev.cmd_run(args, build=build, root=root) == 0
    (path,) = out.glob("*-B0-roman_ur.json")
    run = json.loads(path.read_text(encoding="utf-8"))
    assert [q["id"] for q in run["questions"]] == ["dev-902"]
    assert run["config"]["language"] == "roman_ur"
    (call,) = gateways[0].calls  # B0 retrieves nothing, so nothing is translated
    assert ROW_UR["roman_urdu"] in call[-1]["content"]


def test_cmd_run_ids_picks_those_rows_and_refuses_unknown_ones(
    tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    from caseguard_ai.eval import run as ev
    from tests.test_eval_run import ROW_302, FakeSettings, NoEngine

    root = tmp_path / "testset"
    root.mkdir()
    (root / "dev.jsonl").write_text(
        json.dumps(ROW_302) + "\n" + json.dumps(ROW_UR, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    def build(config: Any, providers: Any) -> tuple[Any, Any]:
        gateway = FakeGateway(lambda _m: "ANSWER:\nSection 302 of the Pakistan Penal Code.")
        return (
            ev.Pipeline(
                NoEngine(), gateway, FakeEmbedder(), FakeReranker(), StubSupportChecker(), config
            ),
            FakeSettings(),
        )

    out = tmp_path / "runs"
    ids = ROW_UR["id"]
    args = ev.parse_args(["--baseline", "B0", "--ids", f"{ids}, {ids}", "--out", str(out)])
    assert args.ids == [ids]
    assert ev.cmd_run(args, build=build, root=root) == 0
    (path,) = out.glob("*-B0.json")
    run = json.loads(path.read_text(encoding="utf-8"))
    assert [q["id"] for q in run["questions"]] == [ids]  # asked in English: no --language
    assert run["testset"]["ids"] == [ids]

    bad = ev.parse_args(["--baseline", "B0", "--ids", "dev-999", "--out", str(out)])
    assert ev.cmd_run(bad, build=build, root=root) != 0
    assert "dev-999" in capsys.readouterr().err
    assert ev.parse_args([]).ids is None
    with pytest.raises(SystemExit):
        ev.parse_args(["--ids", " , "])


def _lang_run(language: str | None, cited: dict[str, list[tuple[str, str]]]) -> dict[str, Any]:
    return {
        "config": {"baseline": "B2", **({"language": language} if language else {})},
        "code": {"commit": "abc"},
        "corpus": {"label": "eval-frozen-2"},
        "questions": [
            {
                "id": rid,
                "error": None,
                "citations": [
                    {"act": a, "section": s, "status": "verified", "correct": True}
                    for a, s in pairs
                ],
            }
            for rid, pairs in cited.items()
        ],
    }


def test_compare_lang_reports_per_row_whether_the_citations_match(tmp_path: Any) -> None:
    from caseguard_ai.eval import run as ev

    english = _lang_run(
        None,
        {
            "dev-008": [("PPC", "379")],
            "dev-017": [("PPC", "506"), ("PPC", "503")],
            "dev-019": [],
        },
    )
    urdu = _lang_run(
        "ur",
        {
            "dev-008": [("PPC", "379")],
            "dev-017": [("PPC", "503")],
            "dev-019": [],
            "dev-099": [("CA", "10")],
        },
    )
    result = ev.compare_languages(english, urdu)
    status = {r["id"]: r["status"] for r in result["rows"]}
    assert status == {
        "dev-008": "match",
        "dev-017": "differs",
        "dev-019": "match",
        "dev-099": "not in the English run",
    }
    assert (result["matched"], result["compared"], result["match_rate"]) == (2, 3, 0.6667)
    assert result["notes"] == []
    text_ = ev.format_languages(result)
    assert "matched 2/3" in text_ and "dev-017" in text_
    a, b = tmp_path / "en.json", tmp_path / "ur.json"
    a.write_text(json.dumps(english), encoding="utf-8")
    b.write_text(json.dumps(urdu), encoding="utf-8")
    assert ev.main(["compare-lang", str(a), str(b)]) == 0
    assert ev.main(["compare-lang", str(a), str(tmp_path / "nope.json")]) == 1


def test_compare_lang_notes_runs_that_are_not_comparable() -> None:
    from caseguard_ai.eval import run as ev

    english = _lang_run("roman_ur", {"dev-008": []})
    urdu = _lang_run("ur", {"dev-008": []})
    urdu["config"]["baseline"] = "B1"
    notes = ev.compare_languages(english, urdu)["notes"]
    assert any("baselines" in n for n in notes) and any("not English" in n for n in notes)

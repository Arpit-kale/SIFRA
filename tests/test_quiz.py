"""Focused tests for the structured MCQ parser, quiz shuffling and conversational streaming."""
import random

from sifra.ai import EngineConfig, SifraEngine
from sifra.textutils import parse_quiz, shuffle_quiz_options


def _quiz_md(n: int = 8, answer: str = "B") -> str:
    """A quiz whose correct answers all cluster on one letter (like the old LLM output)."""
    blocks = ["## Lecture Quiz", ""]
    for i in range(1, n + 1):
        blocks += [f"### {i}. Question {i}?", f"A) Option A{i}", f"B) Option B{i}",
                   f"C) Option C{i}", f"D) Option D{i}", "", f"**Correct answer:** {answer}",
                   "**Explanation:** The right option is correct.", ""]
    return "\n".join(blocks)


def _correct_text(q: dict) -> str:
    letter = str(q["answer"])
    return next(o["text"] for o in q["options"] if o["letter"] == letter)


def test_shuffle_distributes_correct_positions_across_a_b_c_d():
    """Correct answers that all clustered on B must be spread over A/B/C/D by the shuffler."""
    original = parse_quiz(_quiz_md(8, answer="B"))
    assert {q["answer"] for q in original} == {"B"}  # the problem being fixed

    positions: list[str] = []
    for seed in range(40):
        shuffled = parse_quiz(shuffle_quiz_options(_quiz_md(8, answer="B"), rng=random.Random(seed)))
        assert len(shuffled) == 8
        positions += [str(q["answer"]) for q in shuffled]
        for before, after in zip(original, shuffled):
            # The answer key still points to the SAME correct option text after shuffling.
            assert _correct_text(after) == _correct_text(before)
            assert after["question"] == before["question"]
            # Options were genuinely reordered but keep exactly A-D once each.
            assert [o["letter"] for o in after["options"]] == ["A", "B", "C", "D"]
            assert sorted(o["text"] for o in after["options"]) == sorted(o["text"] for o in before["options"])
    counts = {letter: positions.count(letter) for letter in "ABCD"}
    assert all(counts[letter] > 0 for letter in "ABCD"), counts
    assert set(counts.values()) == {80}  # perfectly balanced over 40 runs x 8 questions


def test_shuffle_keeps_answer_key_in_sync_for_every_question():
    """After shuffling, the option at the answer letter must equal the originally correct option."""
    original = parse_quiz(_quiz_md(6, answer="B"))
    for seed in range(25):
        out_md = shuffle_quiz_options(_quiz_md(6, answer="B"), rng=random.Random(seed))
        shuffled = parse_quiz(out_md)
        assert len(shuffled) == 6
        assert f"**Correct answer:** {shuffled[0]['answer']}" in out_md
        for before, after in zip(original, shuffled):
            assert _correct_text(after) == _correct_text(before)
            # The explanation never points at a stale letter: it names no letter at all here.
            assert after["explanation"] == before["explanation"]
            assert "(A)" not in out_md and "(B)" not in out_md


def test_shuffle_remaps_letter_references_in_explanations():
    md = _quiz_md(4, answer="B").replace("The right option is correct.", "Option B is correct.")
    for seed in range(10):
        shuffled = parse_quiz(shuffle_quiz_options(md, rng=random.Random(seed)))
        for q in shuffled:
            assert f"Option {q['answer']} is correct." in q["explanation"]


def test_shuffle_no_immediate_repeat_of_correct_letter():
    for seed in range(30):
        shuffled = parse_quiz(shuffle_quiz_options(_quiz_md(8, answer="A"), rng=random.Random(seed)))
        answers = [q["answer"] for q in shuffled]
        assert all(a != b for a, b in zip(answers, answers[1:])), answers


def test_shuffle_leaves_unparseable_text_untouched():
    assert shuffle_quiz_options("## Lecture Summary\n\nJust prose.") == "## Lecture Summary\n\nJust prose."


def test_generate_section_quizzes_are_programmatically_shuffled(monkeypatch):
    """Even if the LLM copies one answer letter, generate_section('quizzes') returns balanced A-D."""
    engine = SifraEngine(EngineConfig(api_keys=["k"], models=["m"]))
    monkeypatch.setattr(engine, "_with_key", lambda op, timeout_ms=0: op(None))
    monkeypatch.setattr(engine, "_generate", lambda client, prompt, max_tokens, temperature=0.2: _quiz_md(8, answer="B"))
    out = engine.generate_section("quizzes", "Plants convert light energy into chemical energy.")
    qs = parse_quiz(out)
    assert len(qs) == 8
    answers = [q["answer"] for q in qs]
    assert {letter: answers.count(letter) for letter in "ABCD"} == {"A": 2, "B": 2, "C": 2, "D": 2}
    for i, q in enumerate(qs, 1):
        assert _correct_text(q) == f"Option B{i}"  # original correct text still under the new answer key


def test_shuffled_questions_store_answer_text_and_index_explicitly():
    from sifra.textutils import quiz_answer_distribution
    original = parse_quiz(_quiz_md(8, answer="B"))
    assert quiz_answer_distribution(_quiz_md(8, answer="B")) == {"A": 0, "B": 8, "C": 0, "D": 0}
    for seed in range(12):
        out_md = shuffle_quiz_options(_quiz_md(8, answer="B"), rng=random.Random(seed))
        shuffled = parse_quiz(out_md)
        dist = quiz_answer_distribution(out_md)
        assert sum(dist.values()) == 8 and set(dist) == {"A", "B", "C", "D"}
        assert all(v > 0 for v in dist.values())
        for before, after in zip(original, shuffled):
            expected = _correct_text(before)
            letter, text = after["answer"], after["answer_text"]
            assert text == expected
            assert after["answer_index"] == "ABCD".index(letter)
            assert after["options"][after["answer_index"]] == {"letter": letter, "text": expected}
            # Four plausible, non-empty, distinct options survive the shuffle.
            texts = [o["text"] for o in after["options"]]
            assert len(texts) == len(set(texts)) == 4
            assert f"{letter}) {text}" in out_md


def test_parse_mcq_with_inline_answers():
    md = """## Lecture Quiz

### 1. Where do the light reactions take place?
A) Chloroplast stroma
B) Thylakoid membranes
C) Cytoplasm
D) Mitochondria

**Correct answer:** B
**Explanation:** The light reactions occur in the thylakoid membranes.

### 2. Which molecules do the light reactions produce?
A) ATP and NADPH
B) Glucose
C) Oxygen only
D) Carbon dioxide

**Correct answer:** A
**Explanation:** They supply energy for the Calvin cycle.
"""
    qs = parse_quiz(md)
    assert len(qs) == 2
    assert qs[0]["answer"] == "B"
    assert qs[0]["options"][1] == {"letter": "B", "text": "Thylakoid membranes"}
    assert "thylakoid membranes" in qs[0]["explanation"].lower()
    assert qs[1]["answer"] == "A"


def test_parse_mcq_with_list_markers_and_separate_answer_key():
    md = """## Lecture Quiz

1. What does the Calvin cycle fix?
- **A)** Oxygen
- **B)** Carbon dioxide
- **C)** Nitrogen
- **D)** Water

## Answer Key
1. B
"""
    qs = parse_quiz(md)
    assert len(qs) == 1
    assert qs[0]["answer"] == "B"
    assert [o["letter"] for o in qs[0]["options"]] == ["A", "B", "C", "D"]


def test_incomplete_or_non_quiz_text_is_not_returned():
    assert parse_quiz("## Lecture Quiz\n\n1. A single open question?") == []
    assert parse_quiz("## Lecture Summary\n\nPlants turn light into sugar.") == []


def test_parse_flashcards_accepts_front_back_and_question_answer_pairs():
    from sifra.textutils import parse_flashcards

    deck = """## Lecture Flashcards

- **Front:** What is produced by the light reactions?
  **Back:** ATP and NADPH

- **Front:** Where does the Calvin cycle happen?
  **Back:** In the stroma
"""
    cards = parse_flashcards(deck)
    assert cards == [
        {"front": "What is produced by the light reactions?", "back": "ATP and NADPH"},
        {"front": "Where does the Calvin cycle happen?", "back": "In the stroma"},
    ]
    qa = "## Flashcards\n\nQ: What is chlorophyll?\nA: The green pigment that absorbs light.\n\n" \
         "Q: What fixes carbon dioxide?\nA: The Calvin cycle.\n"
    assert [c["front"] for c in parse_flashcards(qa)] == ["What is chlorophyll?", "What fixes carbon dioxide?"]
    assert parse_flashcards("## Lecture Summary\n\nJust prose.") == []
    assert parse_flashcards("") == []


def test_stream_chat_falls_back_when_chat_is_patched(monkeypatch):
    engine = SifraEngine(EngineConfig(api_keys=["k"], models=["m"]))
    monkeypatch.setattr(SifraEngine, "chat", lambda self, messages, context: "patched reply")
    assert "".join(engine.stream_chat([{"role": "user", "content": "hi"}], "ctx")) == "patched reply"


def test_stream_chat_does_not_duplicate_partial_text_on_midstream_error(monkeypatch):
    """If a model fails after streaming some text, surface the error instead of restarting the reply."""
    import pytest

    class Chunk:
        def __init__(self, text):
            self.text = text

    class Models:
        def __init__(self):
            self.calls = 0

        def generate_content_stream(self, **kwargs):
            self.calls += 1
            yield Chunk("Partial answer")
            raise RuntimeError("connection reset by peer")

    class Client:
        def __init__(self):
            self.models = Models()

    client = Client()
    engine = SifraEngine(EngineConfig(api_keys=["k"], models=["m", "m-fallback"]))
    monkeypatch.setattr(engine, "_client", lambda key, timeout: client)
    chunks = []
    with pytest.raises(RuntimeError):
        for chunk in engine.stream_chat([{"role": "user", "content": "hi"}], "lecture context"):
            chunks.append(chunk)
    assert chunks == ["Partial answer"]
    assert client.models.calls == 1                     # no silent second model / duplicated reply


def test_stream_chat_yields_gemini_chunks(monkeypatch):
    class Chunk:
        def __init__(self, text):
            self.text = text

    class Models:
        def generate_content_stream(self, **kwargs):
            assert kwargs["model"] == "m"
            yield Chunk("Hello")
            yield Chunk(" from")
            yield Chunk(" Gemini")

    class Client:
        models = Models()

    engine = SifraEngine(EngineConfig(api_keys=["k"], models=["m"]))
    monkeypatch.setattr(engine, "_client", lambda key, timeout: Client())
    chunks = list(engine.stream_chat([{"role": "user", "content": "hi"}], "lecture context"))
    assert chunks == ["Hello", " from", " Gemini"]

"""Markdown cleaning, topic extraction and a tiny block parser shared by the exporters."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

from .config import GENERIC_HEADINGS

_FENCE_OPEN = re.compile(r"^```(?:markdown|md|text)?\s*", re.I)
_FENCE_CLOSE = re.compile(r"\s*```$")
_SPACES = re.compile(r"[ \t\u00a0\u2000-\u200b\u202f\u205f\u3000]+")
_ZERO_WIDTH = re.compile(r"[\u200b-\u200f\u2060\ufeff]")
_SOFT_HYPHEN = re.compile(r"\u00ad")


def clean_markdown(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").strip()
    text = _FENCE_OPEN.sub("", text)
    text = _FENCE_CLOSE.sub("", text)
    return text.strip()


def clean_extracted_text(text: str) -> str:
    """Deterministic cleanup shared by pasted text, uploaded documents, web pages and PDFs.

    Fixes line endings, invisible characters, spacing, wrapped-word hyphenation and excessive
    blank lines while preserving wording, order and paragraph breaks.
    """
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _SOFT_HYPHEN.sub("", text)
    text = _ZERO_WIDTH.sub("", text)
    # Re-join words hyphenated across a line break ("photosyn-\nthesis" -> "photosynthesis").
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    lines = []
    for line in text.split("\n"):
        line = _SPACES.sub(" ", line).strip()
        lines.append(line)
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def clean_transcript(text: str) -> str:
    return clean_markdown(clean_extracted_text(text))


def chunk_text(text: str, max_chars: int = 12_000) -> list[str]:
    """Split long text into ordered chunks at paragraph/sentence boundaries for AI cleanup."""
    text = (text or "").strip()
    if not text:
        return []
    max_chars = max(500, int(max_chars))
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for para in re.split(r"\n{2,}", text):
        para = para.strip()
        if not para:
            continue
        pieces = [para] if len(para) <= max_chars else _split_long_paragraph(para, max_chars)
        for piece in pieces:
            extra = len(piece) + (2 if current else 0)
            if current and size + extra > max_chars:
                chunks.append("\n\n".join(current))
                current, size = [], 0
            current.append(piece)
            size += len(piece) + (2 if len(current) > 1 else 0)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _split_long_paragraph(para: str, max_chars: int) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", para)
    out: list[str] = []
    buf = ""
    for sentence in sentences:
        while len(sentence) > max_chars:
            if buf:
                out.append(buf)
                buf = ""
            out.append(sentence[:max_chars])
            sentence = sentence[max_chars:]
        if buf and len(buf) + 1 + len(sentence) > max_chars:
            out.append(buf)
            buf = sentence
        else:
            buf = f"{buf} {sentence}".strip()
    if buf:
        out.append(buf)
    return out


def extract_topic(notes_md: str, summary_md: str, fallback: str) -> str:
    note_heading = re.search(r"^#\s+(.+)$", notes_md or "", re.M)
    summary_heading = re.search(r"^#{1,2}\s+(.+)$", summary_md or "", re.M)
    for match in (note_heading, summary_heading):
        if not match:
            continue
        value = re.sub(r"[*_`#]", "", match.group(1)).strip()
        if len(value) > 2 and value.lower() not in GENERIC_HEADINGS:
            return value[:120]
    return fallback[:120]


def title_from_filename(name: str) -> str:
    base = re.sub(r"\.[^.]+$", "", name)
    base = re.sub(r"[_-]+", " ", base).strip()
    return re.sub(r"\b\w", lambda m: m.group(0).upper(), base) if base else "Untitled lecture"


def strip_markdown(md: str) -> str:
    text = re.sub(r"^#{1,6}\s*", "", md or "", flags=re.M)
    text = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*>\s?", "", text, flags=re.M)
    text = re.sub(r"(\*\*|__|\*|_|`)", "", text)
    return text.strip()


def count_words(md: str) -> int:
    text = strip_markdown(md)
    return len(text.split()) if text else 0


def format_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 ** 3:
        return f"{n / (1024 * 1024):.1f} MB"
    return f"{n / 1024 ** 3:.2f} GB"


def format_clock(seconds: float) -> str:
    if not seconds or seconds < 0:
        return "0:00"
    m, s = divmod(int(seconds), 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


# ------------------------------------------------------------------ quiz parser
_QUIZ_Q = re.compile(
    r"^\s*(?:#{2,4}\s*)?(?:\*\*|__)?\s*(?:Q(?:uestion)?\s*)?(\d{1,2})\s*[).:\-]\s*"
    r"(?:(\*\*|__))?\s*(.+?)\s*(?:\*\*|__)?\s*$",
    re.I,
)
_QUIZ_OPT = re.compile(
    r"^\s*(?:[-*+]\s*)?(?:\[[ xX]\]\s*)?(?:\*\*|__)?\s*([A-Da-d])\s*[).:\-]\s*"
    r"(?:\*\*|__)?\s*(.+?)\s*(?:\*\*|__)?\s*$"
)
_QUIZ_ANSWER = re.compile(
    r"^\s*(?:\*\*|__)?\s*(?:correct\s+)?answer(?:\s+key)?\s*[:\-]\s*(?:\*\*|__)?\s*"
    r"([A-Da-d])(?:\s*[).:\-]\s*(.*?))?\s*(?:\*\*|__)?\s*$",
    re.I,
)
_QUIZ_EXPLAIN = re.compile(
    r"^\s*(?:\*\*|__)?\s*(?:explanation|why|reason(?:ing)?)\s*[:\-]\s*(?:\*\*|__)?\s*(.*)$",
    re.I,
)
_QUIZ_KEY_HEAD = re.compile(r"^\s*#{1,4}\s*(?:answer\s*key|answers)\s*$", re.I)
_QUIZ_KEY_ROW = re.compile(r"^\s*(\d{1,2})\s*[).:\-]\s*([A-Da-d])\b\s*(.*)$")


def _clean_quiz_text(text: str) -> str:
    text = re.sub(r"(?:\*\*|__)", "", text or "")
    text = re.sub(r"^\s*(?:[-*+]\s*)?(?:\[[ xX]\]\s*)?", "", text)
    return text.strip()


def parse_quiz(md: str) -> list[dict[str, object]]:
    """Extract multiple-choice questions from the quiz Markdown.

    The prompt asks for a strict shape, but this parser is deliberately tolerant of common
    model variations (heading levels, bold labels, list markers and a separate answer key).
    A question is only returned when it has at least two options and a known answer letter.
    """
    lines = clean_markdown(md).split("\n")
    questions: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    in_explanation = False
    answer_key_mode = False
    key_answers: dict[int, str] = {}

    def finish() -> None:
        nonlocal current, in_explanation
        if current and len(current.get("options", [])) >= 2:
            questions.append(current)
        current = None
        in_explanation = False

    for raw in lines:
        line = raw.strip()
        if not line:
            if in_explanation and current:
                current["explanation"] = (str(current.get("explanation") or "") + "\n").strip()
            continue
        if _QUIZ_KEY_HEAD.match(line):
            finish()
            answer_key_mode = True
            continue
        if answer_key_mode:
            m = _QUIZ_KEY_ROW.match(line)
            if m:
                key_answers[int(m.group(1))] = m.group(2).upper()
            continue
        if line.startswith("#") and "quiz" in line.lower() and current is None:
            continue
        m_opt = _QUIZ_OPT.match(line)
        m_ans = _QUIZ_ANSWER.match(line)
        m_exp = _QUIZ_EXPLAIN.match(line)
        m_q = _QUIZ_Q.match(line)
        # An option/answer/explanation must belong to the question being built.
        if m_opt and current is not None:
            letter = m_opt.group(1).upper()
            if not any(o["letter"] == letter for o in current["options"]):  # type: ignore[index]
                current["options"].append({"letter": letter, "text": _clean_quiz_text(m_opt.group(2))})  # type: ignore[index]
            in_explanation = False
            continue
        if m_ans and current is not None:
            current["answer"] = m_ans.group(1).upper()
            if m_ans.group(2):
                current["explanation"] = _clean_quiz_text(m_ans.group(2))
            in_explanation = False
            continue
        if m_exp and current is not None:
            current["explanation"] = _clean_quiz_text(m_exp.group(1))
            in_explanation = True
            continue
        if m_q and not m_opt:
            number = int(m_q.group(1))
            question = _clean_quiz_text(m_q.group(3))
            # Ignore the answer-key style rows that happen to look like questions.
            if not question or _QUIZ_KEY_ROW.fullmatch(line):
                continue
            finish()
            current = {"number": number, "question": question, "options": [], "answer": "", "explanation": ""}
            continue
        if current is not None:
            if in_explanation:
                current["explanation"] = (str(current.get("explanation") or "") + " " + line).strip()
            elif not current.get("options") and not current.get("answer"):
                # A wrapped question line.
                current["question"] = (str(current["question"]) + " " + line).strip()
    finish()

    if key_answers:
        for q in questions:
            if not q.get("answer"):
                q["answer"] = key_answers.get(int(q["number"]), "")
    result: list[dict[str, object]] = []
    for q in questions:
        options = q.get("options", [])
        if not q.get("answer") or len(options) < 2:
            continue
        letter = str(q["answer"]).upper()
        q["answer"] = letter
        q["answer_text"] = next(
            (str(o["text"]) for o in options if o["letter"] == letter), ""
        )
        q["answer_index"] = "ABCD".index(letter) if letter in "ABCD" else -1
        result.append(q)
    return result


# ------------------------------------------------------------------ quiz shuffle + render
_QUIZ_LETTERS = ("A", "B", "C", "D")
_EXPLANATION_LETTER_PATTERNS = (
    re.compile(r"\b(option|choice|answer)\s+([A-Da-d])\b", re.I),
    re.compile(r"\(([A-Da-d])\)"),
    re.compile(r"\b([A-D])\)"),
)


def _remap_explanation(explanation: str, mapping: dict[str, str]) -> str:
    """Keep letter references inside an explanation in sync with shuffled options."""
    text = explanation or ""

    def repl_word(match: re.Match) -> str:
        old = match.group(2)
        new = mapping.get(old.upper(), old.upper())
        return f"{match.group(1)} {new if old.isupper() else new.lower()}"

    text = _EXPLANATION_LETTER_PATTERNS[0].sub(repl_word, text)
    text = _EXPLANATION_LETTER_PATTERNS[1].sub(
        lambda m: f"({mapping.get(m.group(1).upper(), m.group(1).upper())})", text)
    text = _EXPLANATION_LETTER_PATTERNS[2].sub(
        lambda m: f"{mapping.get(m.group(1), m.group(1))})", text)
    return text


def _balanced_targets(count: int, rng: random.Random) -> list[str]:
    """A shuffled, evenly balanced bag of target positions (e.g. 8 questions -> 2x A-D)."""
    if count <= 0:
        return []
    base = [_QUIZ_LETTERS[i % len(_QUIZ_LETTERS)] for i in range(count)]
    for _ in range(200):
        bag = base[:]
        rng.shuffle(bag)
        if all(a != b for a, b in zip(bag, bag[1:])):
            return bag
    return base


def quiz_answer_distribution(md: str) -> dict[str, int]:
    """Count how many correct answers sit in each position (A–D) for a quiz (test/QA helper)."""
    counts = {letter: 0 for letter in _QUIZ_LETTERS}
    for q in parse_quiz(md):
        letter = str(q.get("answer", "")).upper()
        if letter in counts:
            counts[letter] += 1
    return counts


def shuffle_quiz_options(md: str, rng: random.Random | None = None) -> str:
    """Programmatically randomize correct-answer positions in a generated MCQ quiz.

    For every question:
      1. Capture the correct answer TEXT explicitly from the parsed quiz.
      2. ``random.shuffle`` the four options into a fresh order.
      3. Recompute the correct index/letter from the shuffled list and keep a balanced,
         non-repeating spread of answer positions across the quiz, so the answer key,
         explanation references and option text always agree.
    """
    questions = parse_quiz(md)
    if not questions:
        return md
    rng = rng or random.Random()
    targets = _balanced_targets(len(questions), rng)
    out_questions: list[dict] = []
    for idx, q in enumerate(questions):
        options = [dict(o) for o in q.get("options", [])]  # type: ignore[arg-type]
        letters = [str(o.get("letter", "")).upper() for o in options]
        answer_letter = str(q.get("answer", "")).upper()
        if len(options) != len(_QUIZ_LETTERS) or letters != list(_QUIZ_LETTERS):
            return md  # unrecognised shape: leave the teacher's/original text untouched
        correct_obj = next((o for o in options if o["letter"] == answer_letter), None)
        correct_text = str(correct_obj.get("text", "")).strip() if correct_obj else ""
        if not correct_text:
            return md

        # 1) store the correct answer text explicitly, 2) shuffle the four options
        rng.shuffle(options)
        # 3) recompute the correct position/letter from the shuffled list
        try:
            answer_index = next(i for i, opt in enumerate(options) if opt is correct_obj)
        except StopIteration:
            return md
        target_letter = targets[idx]
        target_index = _QUIZ_LETTERS.index(target_letter)
        # Move the correct option into the balanced target slot (swapping, never duplicating).
        if answer_index != target_index:
            options[answer_index], options[target_index] = options[target_index], options[answer_index]
            answer_index = target_index
        new_letter = _QUIZ_LETTERS[answer_index]
        mapping = {
            str(opt.get("letter", "")).upper(): _QUIZ_LETTERS[i]
            for i, opt in enumerate(options)
        }
        ordered = [
            {"letter": _QUIZ_LETTERS[i], "text": str(opt.get("text", "")).strip()}
            for i, opt in enumerate(options)
        ]
        out_questions.append({
            "number": q.get("number") or idx + 1,
            "question": q.get("question", ""),
            "options": ordered,
            "answer": new_letter,
            "answer_index": answer_index,
            "answer_text": correct_text,
            "explanation": _remap_explanation(str(q.get("explanation") or ""), mapping),
        })
    return render_quiz(out_questions)


def render_quiz(questions: list[dict], title: str = "Lecture Quiz") -> str:
    """Render parsed/shuffled quiz questions into the canonical Markdown quiz shape."""
    lines = [f"## {title}", ""]
    for i, q in enumerate(questions, 1):
        number = q.get("number") or i
        lines.append(f"### {number}. {str(q.get('question', '')).strip()}")
        for opt in q.get("options", []):
            lines.append(f'{opt["letter"]}) {str(opt["text"]).strip()}')
        lines.append("")
        lines.append(f"**Correct answer:** {str(q.get('answer', '')).upper()}")
        explanation = str(q.get("explanation") or "").strip()
        if explanation:
            lines.append(f"**Explanation:** {explanation}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


# ------------------------------------------------------------------ flashcard parser
_FLASH_FRONT = re.compile(
    r"^\s*(?:[-*+]\s*)?(?:\*\*|__)?\s*(?:front|question|q)\s*(?:\*\*|__)?\s*[:\-]\s*(.*)$",
    re.I,
)
_FLASH_BACK = re.compile(
    r"^\s*(?:[-*+]\s*)?(?:\*\*|__)?\s*(?:back|answer|a)\s*(?:\*\*|__)?\s*[:\-]\s*(.*)$",
    re.I,
)


def parse_flashcards(md: str) -> list[dict[str, str]]:
    """Parse Front/Back (or Question/Answer) card pairs from generated flashcard Markdown."""
    cards: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    field: str | None = None

    def finish() -> None:
        nonlocal current, field
        if current and current.get("front", "").strip() and current.get("back", "").strip():
            cards.append({
                "front": current["front"].strip(),
                "back": current["back"].strip(),
            })
        current = None
        field = None

    for raw in clean_markdown(md).splitlines():
        line = raw.strip()
        if not line:
            field = None
            continue
        if line.startswith("#"):
            if current and (field in {"front", "back"}) and current.get("back"):
                finish()
            continue
        m_front = _FLASH_FRONT.match(line)
        m_back = _FLASH_BACK.match(line)
        if m_front:
            if current and current.get("back"):
                finish()
            if current is None:
                current = {"front": "", "back": ""}
            current["front"] = (current["front"] + " " + _clean_quiz_text(m_front.group(1))).strip()
            field = "front"
        elif m_back:
            if current is None:
                current = {"front": "", "back": ""}
            current["back"] = (current["back"] + " " + _clean_quiz_text(m_back.group(1))).strip()
            field = "back"
        elif current is not None and field in {"front", "back"}:
            # Wrapped continuation line of the current side.
            current[field] = (current[field] + " " + _clean_quiz_text(line)).strip()
    finish()
    return cards


# ------------------------------------------------------------------ block parser
@dataclass
class Token:
    text: str
    bold: bool = False
    italic: bool = False


@dataclass
class Block:
    kind: str  # heading | paragraph | bullet | number | quote | rule
    tokens: list[Token] = field(default_factory=list)
    level: int = 0
    index: int = 0


_INLINE = re.compile(r"(\*\*\*.+?\*\*\*|\*\*.+?\*\*|__.+?__|\*[^*\s][^*]*?\*|_[^_\s][^_]*?_)")


def parse_inline(text: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            tokens.append(Token(text[pos:m.start()]))
        raw = m.group(0)
        if raw.startswith("***"):
            tokens.append(Token(raw[3:-3], True, True))
        elif raw.startswith(("**", "__")):
            tokens.append(Token(raw[2:-2], bold=True))
        else:
            tokens.append(Token(raw[1:-1], italic=True))
        pos = m.end()
    if pos < len(text):
        tokens.append(Token(text[pos:]))
    return [t for t in tokens if t.text]


def parse_blocks(md: str) -> list[Block]:
    blocks: list[Block] = []
    para: list[str] = []

    def flush():
        if para:
            blocks.append(Block("paragraph", parse_inline(" ".join(para).strip())))
            para.clear()

    for line in clean_markdown(md).split("\n"):
        s = line.strip()
        if not s:
            flush()
            continue
        if re.fullmatch(r"[-*_]{3,}", s):
            flush(); blocks.append(Block("rule")); continue
        if m := re.match(r"^(#{1,6})\s+(.*)$", s):
            flush()
            blocks.append(Block("heading", parse_inline(m.group(2)), level=min(len(m.group(1)), 3)))
        elif m := re.match(r"^[-*+]\s+(.*)$", s):
            flush(); blocks.append(Block("bullet", parse_inline(m.group(1))))
        elif m := re.match(r"^(\d+)[.)]\s+(.*)$", s):
            flush(); blocks.append(Block("number", parse_inline(m.group(2)), index=int(m.group(1))))
        elif m := re.match(r"^>\s?(.*)$", s):
            flush(); blocks.append(Block("quote", parse_inline(m.group(1))))
        else:
            para.append(s)
    flush()
    return blocks


def transcript_paragraphs(text: str) -> list[str]:
    return [p.strip().replace("\n", " ") for p in re.split(r"\n{2,}", clean_transcript(text)) if p.strip()]


def highlight_html(paragraphs: list[str], query: str) -> tuple[str, int]:
    """HTML-escape transcript paragraphs and wrap case-insensitive matches in <mark>."""
    import html

    count = 0
    out = []
    pat = re.compile(re.escape(query), re.I) if query else None
    for p in paragraphs:
        esc = html.escape(p)
        if pat:
            esc, n = pat.subn(lambda m: f"<mark>{m.group(0)}</mark>", esc)
            count += n
        out.append(f"<p>{esc}</p>")
    return "".join(out), count

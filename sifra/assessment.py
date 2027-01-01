"""AI quiz & assessment studio: generation prompts, robust parsing, question bank and
automatic grading for MCQ, short-answer and long-answer questions.

Streamlit-free so it can be unit-tested directly.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

from . import cache
from .textutils import count_words, strip_markdown

QUIZ_TYPES = ("mcq", "short", "long")
TYPE_LABELS = {"mcq": "MCQ", "short": "Short answer", "long": "Long answer"}
DIFFICULTIES = ("easy", "medium", "hard")
STOPWORDS = set("""a an the and or but if then than so of to in on for with as by at from is are was were be been being
this that these those it its their his her our your my we you they he she i not no do does did have has had will would
can could should may might about into over under between during before after while which who whom whose what when where
why how also such very more most much many some any each other there here just only own same too""".split())

DEFAULT_MARKS = {"mcq": 1, "short": 3, "long": 6}


def _level_marks(qtype: str) -> int:
    return int(DEFAULT_MARKS.get(qtype, 1))


def _split_types(qtypes: list[str] | tuple[str, ...], count: int) -> list[str]:
    selected = [t for t in QUIZ_TYPES if t in set(qtypes or ())]
    if not selected:
        selected = ["mcq"]
    n = max(1, min(int(count or 5), 30))
    return [selected[i % len(selected)] for i in range(n)]


def build_quiz_prompt(source_text: str, qtypes: list[str], count: int, difficulty: str,
                      *, subject: str = "", grade: str = "", focus: str = "") -> str:
    plan = _split_types(qtypes, count)
    counts = {t: plan.count(t) for t in QUIZ_TYPES if plan.count(t)}
    plan_text = ", ".join(f"{n} {TYPE_LABELS[t]}" for t, n in counts.items())
    diff = difficulty if difficulty in DIFFICULTIES else "medium"
    marks = "MCQ = 1 mark, Short answer = 3 marks, Long answer = 6 marks"
    return (
        "You are Sifra, an expert assessment designer. Create a fair, source-grounded quiz from the study material.\n"
        f"Subject: {subject or 'not specified'}. Class / level: {grade or 'not specified'}.\n"
        f"Difficulty: {diff}. Question mix: {plan_text}. Keep answers unambiguous and answerable ONLY from the material.\n"
        f"{'Focus especially on: ' + focus.strip() + '.' if focus and focus.strip() else ''}\n\n"
        "Use EXACTLY this Markdown format for every question (number them consecutively):\n\n"
        "### 1. [MCQ] The question text\n"
        "A) First option\nB) Second option\nC) Third option\nD) Fourth option\n"
        "**Correct answer:** B\n**Explanation:** Why B is right and the others are not.\n**Marks:** 1\n\n"
        "### 2. [Short answer] The question text\n"
        "**Model answer:** A concise model answer.\n**Explanation:** Marking guidance and key points.\n**Marks:** 3\n\n"
        "### 3. [Long answer] The question text\n"
        "**Model answer:** A fuller model answer.\n**Explanation:** Marking guidance and key points.\n**Marks:** 6\n\n"
        f"Rules: exactly {len(plan)} questions ({plan_text}); {marks}; vary the correct MCQ letters; "
        "no hints or answer leaks in the question text. Return only the quiz Markdown.\n\n"
        f"STUDY MATERIAL:\n{source_text[:45_000]}"
    )


# ------------------------------------------------------------------ parsing
_HEAD = re.compile(r"^\s*#{1,4}\s*(\d+)\s*[.)]\s*(?:\[(MCQ|Short answer|Long answer|Short|Long)\]\s*)?(.+?)\s*$", re.I)
_HEAD_PLAIN = re.compile(r"^\s*#{1,4}\s*(?:Q(?:uestion)?\s*)?(\d+)\s*[.):-]\s*(.+?)\s*$", re.I)
_OPTION = re.compile(r"^\s*(?:[-*]\s*)?\(?([A-Da-d])[).:]\s+(.+?)\s*$")
_FIELD = re.compile(r"^\s*\*\*\s*(Correct answer|Answer|Model answer|Expected answer|Explanation|Marks)\s*:?\s*\*\*\s*:?\s*(.*)$", re.I)


def _norm_type(label: str | None) -> str:
    low = (label or "").strip().lower()
    if low.startswith("mcq") or "multiple" in low:
        return "mcq"
    if low.startswith("short"):
        return "short"
    if low.startswith("long") or "essay" in low or "descriptive" in low:
        return "long"
    return ""


def _finish_question(cur: dict, blocks: list[dict]) -> None:
    if not cur or not cur.get("question"):
        return
    options = cur.get("options") or []
    body_lines = cur.pop("_body", [])
    joined = "\n".join(body_lines).strip()
    if not cur.get("type"):
        cur["type"] = "mcq" if len(options) >= 2 else "short"
    if cur["type"] == "mcq":
        ans = str(cur.get("answer") or "").strip()
        m = re.search(r"\b([A-Da-d])\b", ans)
        if m:
            cur["answer"] = m.group(1).upper()
        cur["marks"] = int(cur.get("marks") or 1)
    else:
        if not cur.get("model_answer") and joined:
            cur["model_answer"] = joined
        cur["marks"] = int(cur.get("marks") or _level_marks(cur["type"]))
        cur.setdefault("answer", "")
    cur["marks"] = max(1, int(cur.get("marks") or 1))
    cur["question"] = re.sub(r"\s+", " ", cur["question"]).strip()
    cur.pop("_body", None)
    blocks.append(cur)


def parse_assessment(markdown: str) -> list[dict]:
    """Parse the structured quiz Markdown into question dictionaries."""
    text = str(markdown or "").replace("\r\n", "\n")
    questions: list[dict] = []
    cur: dict | None = None
    mode = ""  # body mode for multi-line model answers
    for raw in text.splitlines():
        head = _HEAD.match(raw) or _HEAD_PLAIN.match(raw)
        if head and (raw.lstrip().startswith("#") or (cur is not None or raw.lstrip().lower().startswith("q"))):
            _finish_question(cur, questions)
            label = head.group(2) if head.lastindex and head.lastindex >= 2 else ""
            qtype = _norm_type(label) if label in ("MCQ", "Short answer", "Long answer", "Short", "Long") else ""
            cur = {"number": len(questions) + 1, "type": qtype, "question": head.group(3).strip(),
                   "options": [], "answer": "", "model_answer": "", "explanation": "",
                   "marks": 0, "_body": [], "difficulty": ""}
            mode = ""
            continue
        if cur is None:
            continue
        stripped = raw.strip()
        if not stripped:
            continue
        field = _FIELD.match(stripped)
        if field:
            key = field.group(1).lower()
            val = field.group(2).strip()
            if key == "correct answer" or key == "answer":
                if cur.get("type") in ("short", "long"):
                    cur["model_answer"] = val
                    mode = "model_answer"
                else:
                    cur["answer"] = val
                    mode = ""
            elif key in ("model answer", "expected answer"):
                cur["model_answer"] = val
                mode = "model_answer"
            elif key == "explanation":
                cur["explanation"] = val
                mode = "explanation"
            elif key == "marks":
                m = re.search(r"\d+", val)
                if m:
                    cur["marks"] = int(m.group(0))
                mode = ""
            continue
        opt = _OPTION.match(raw)
        if opt and cur.get("type") in ("", "mcq"):
            letter = opt.group(1).upper()
            val = opt.group(2).strip()
            if not any(o["letter"] == letter for o in cur["options"]):
                cur["options"].append({"letter": letter, "text": val})
            continue
        if stripped.startswith("###") or re.match(r"^#{1,2}\s", stripped):
            continue
        if mode == "model_answer":
            cur["model_answer"] = (str(cur.get("model_answer", "")) + " " + stripped).strip()
        elif mode == "explanation":
            cur["explanation"] = (str(cur.get("explanation", "")) + " " + stripped).strip()
        elif not cur.get("type") and not cur.get("options"):
            cur["_body"].append(stripped)
    _finish_question(cur, questions)
    # Normalise MCQ options to dictionaries and drop incomplete entries.
    out: list[dict] = []
    for q in questions:
        qtype = q.get("type") if q.get("type") in QUIZ_TYPES else "short"
        q["type"] = qtype
        if qtype == "mcq":
            opts = q.get("options") or []
            if not opts:
                continue
            q["options"] = [{"letter": o["letter"], "text": o["text"]} for o in opts[:4]]
            if not q.get("answer"):
                q["answer"] = q["options"][0]["letter"]
        else:
            q["options"] = []
        q.setdefault("difficulty", "")
        out.append(q)
    return out


def render_assessment(questions: list[dict], title: str = "Assessment") -> str:
    lines = [f"# {title}", ""]
    for i, q in enumerate(questions, 1):
        qtype = q.get("type", "short")
        label = TYPE_LABELS.get(qtype, "Short answer")
        lines.append(f"### {i}. [{label}] {q.get('question', '').strip()}")
        if qtype == "mcq":
            for opt in q.get("options") or []:
                lines.append(f"{opt['letter']}) {opt['text']}")
            lines.append(f"**Correct answer:** {q.get('answer', 'A')}")
        else:
            lines.append(f"**Model answer:** {q.get('model_answer', '').strip()}")
        if q.get("explanation"):
            lines.append(f"**Explanation:** {q['explanation'].strip()}")
        lines.append(f"**Marks:** {int(q.get('marks') or DEFAULT_MARKS.get(qtype, 1))}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def generate_assessment(engine, source_text: str, qtypes: list[str], count: int, difficulty: str,
                        *, subject: str = "", grade: str = "", focus: str = "") -> tuple[str, list[dict]]:
    """Ask Gemini for a quiz, parse into structured questions and return (markdown, questions)."""
    prompt = build_quiz_prompt(source_text, qtypes, count, difficulty, subject=subject, grade=grade, focus=focus)
    raw = engine.chat([{"role": "user", "content": prompt}], context="")
    questions = parse_assessment(raw)
    if not questions:
        raise ValueError("The generated quiz could not be read. Try again or choose fewer question types.")
    for i, q in enumerate(questions, 1):
        q["number"] = i
        if not q.get("difficulty"):
            q["difficulty"] = difficulty if difficulty in DIFFICULTIES else "medium"
    markdown = render_assessment(questions, title=f"Quiz - {subject or 'Study material'}")
    return markdown, questions


# ------------------------------------------------------------------ grading
def _keywords(text: str) -> list[str]:
    seen: list[str] = []
    for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]+", (text or "").lower()):
        word = word.strip("'-")
        if len(word) < 3 or word in STOPWORDS:
            continue
        if word.endswith("s") and len(word) > 4:
            word = word[:-1]
        if word not in seen:
            seen.append(word)
    return seen


def grade_mcq(question: dict, response: str) -> dict:
    correct = str(question.get("answer") or "").strip().upper()[:1]
    chosen = ""
    m = re.search(r"\b([A-Da-d])\b", str(response or "").strip())
    if m:
        chosen = m.group(1).upper()
    ok = bool(chosen and chosen == correct)
    marks = int(question.get("marks") or 1)
    return {"correct": ok, "awarded": marks if ok else 0, "marks": marks,
            "chosen": chosen, "correct_answer": correct,
            "feedback": "Correct." if ok else f"Not quite - the correct answer is {correct}."}


def grade_open_answer(question: dict, response: str) -> dict:
    """Deterministic keyword + completeness grading for short/long answers."""
    marks = int(question.get("marks") or _level_marks(question.get("type", "short")))
    response = str(response or "").strip()
    if not response:
        return {"correct": False, "awarded": 0, "marks": marks, "coverage": 0.0, "matched": [],
                "missing": _keywords(question.get("model_answer", ""))[:8],
                "feedback": "No answer was written for this question."}
    model = " ".join(filter(None, [question.get("model_answer", ""), question.get("explanation", "")]))
    keys = _keywords(model)
    resp_low = response.lower()
    resp_words = _keywords(response)
    matched = [k for k in keys if k in resp_low or (len(k) > 4 and k[:5] in resp_low)]
    missing = [k for k in keys if k not in matched]
    coverage = (len(matched) / len(keys)) if keys else 0.0
    target_words = max(8, min(120, len(_keywords(question.get("model_answer", ""))) * 3))
    length_factor = min(1.0, len(resp_words) / target_words)
    if keys and coverage >= 0.9:
        ratio = 1.0   # covers the model answer's key points; conciseness is not penalised
    else:
        ratio = max(0.0, min(1.0, 0.82 * coverage + 0.18 * length_factor))
    if coverage < 0.15 and len(resp_words) >= target_words:
        ratio = max(ratio, 0.25)   # a substantive answer with different wording still earns partial credit
    awarded = int(round(ratio * marks))
    if ratio >= 0.6 and awarded == 0:
        awarded = 1
    awarded = max(0, min(marks, awarded))
    if ratio >= 0.78:
        feedback = "Strong answer - it covers the key ideas."
    elif ratio >= 0.45:
        feedback = "Partly correct - include more of the expected points."
    elif ratio > 0:
        feedback = "Needs improvement - revisit the model answer and key terms."
    else:
        feedback = "This does not address the expected answer yet."
    return {"correct": ratio >= 0.78, "awarded": awarded, "marks": marks, "coverage": round(coverage, 2),
            "matched": matched[:10], "missing": missing[:8], "feedback": feedback}


def _ai_grade_open(engine, question: dict, response: str) -> dict | None:
    marks = int(question.get("marks") or _level_marks(question.get("type", "short")))
    prompt = (
        "You are a fair teacher grading one answer. Award marks between 0 and the maximum using the model answer "
        "and explanation. Reply only in the form:\nScore: X/" + str(marks) + "\nFeedback: one or two sentences.\n\n"
        f"Question: {question.get('question', '')}\nMaximum marks: {marks}\n"
        f"Model answer: {question.get('model_answer', '')}\nExplanation / rubric: {question.get('explanation', '')}\n"
        f"Student answer: {response}"
    )
    try:
        raw = engine.chat([{"role": "user", "content": prompt}], context="")
    except Exception:
        return None
    m = re.search(r"Score\s*:\s*(\d+(?:\.\d+)?)\s*(?:/\s*(\d+))?", raw or "", re.I)
    if not m:
        return None
    awarded = int(round(max(0.0, min(float(m.group(1)), float(marks)))))
    fb = re.search(r"Feedback\s*:\s*(.+)", raw or "", re.I | re.S)
    feedback = re.sub(r"\s+", " ", fb.group(1)).strip()[:400] if fb else "Graded by AI."
    return {"correct": awarded >= math.ceil(marks * 0.78), "awarded": awarded, "marks": marks,
            "feedback": feedback, "ai_graded": True}


def grade_attempt(questions: list[dict], responses: dict | list, engine=None, use_ai: bool = False) -> dict:
    """Grade a full attempt and recommend the next difficulty (automatic difficulty adjustment)."""
    items: list[dict] = []
    total_awarded = 0
    total_marks = 0
    for idx, q in enumerate(questions):
        if isinstance(responses, dict):
            response = str(responses.get(idx, responses.get(str(idx), "")) or "")
        else:
            response = str(responses[idx] if idx < len(responses) else "")
        qtype = q.get("type", "mcq")
        if qtype == "mcq":
            result = grade_mcq(q, response)
        else:
            result = None
            if use_ai and engine is not None and getattr(engine, "generation_configured", False) and response.strip():
                result = _ai_grade_open(engine, q, response)
            if result is None:
                result = grade_open_answer(q, response)
        result = {**result, "index": idx, "type": qtype, "question": q.get("question", "")}
        items.append(result)
        total_awarded += int(result["awarded"])
        total_marks += int(result["marks"])
    percent = round(100 * total_awarded / total_marks, 1) if total_marks else 0.0
    difficulty = next((q.get("difficulty") for q in questions if q.get("difficulty") in DIFFICULTIES), "medium")
    if percent < 50:
        next_diff = {"hard": "medium", "medium": "easy", "easy": "easy"}.get(difficulty, "easy")
    elif percent > 80:
        next_diff = {"easy": "medium", "medium": "hard", "hard": "hard"}.get(difficulty, "hard")
    else:
        next_diff = difficulty
    return {"items": items, "total_awarded": total_awarded, "total_marks": total_marks,
            "percent": percent, "difficulty": difficulty, "next_difficulty": next_diff}


# ------------------------------------------------------------------ question bank
def _bank_dir() -> Path:
    return cache.CACHE_DIR / "quizbank"


def _qid(q: dict) -> str:
    raw = f"{q.get('type')}|{q.get('question')}|{q.get('answer')}|{q.get('model_answer')}"
    return "q_" + hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:14]


def save_to_bank(questions: list[dict], *, subject: str = "", grade: str = "",
                 difficulty: str = "", source_title: str = "") -> list[dict]:
    """Save questions into the persistent question bank (deduplicated by content)."""
    directory = _bank_dir()
    directory.mkdir(parents=True, exist_ok=True)
    saved: list[dict] = []
    for q in questions:
        rec = {
            "id": _qid(q), "type": q.get("type", "short"), "question": q.get("question", ""),
            "options": q.get("options") or [], "answer": q.get("answer", ""),
            "model_answer": q.get("model_answer", ""), "explanation": q.get("explanation", ""),
            "marks": int(q.get("marks") or _level_marks(q.get("type", "short"))),
            "difficulty": q.get("difficulty") or difficulty or "medium",
            "subject": subject, "grade": grade, "source_title": source_title,
            "created_at": time.time(),
        }
        if not rec["question"]:
            continue
        rec["created_at_iso"] = datetime.fromtimestamp(rec["created_at"]).isoformat(timespec="seconds")
        path = directory / f"{rec['id']}.json"
        try:
            fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, ensure_ascii=False)
            os.replace(tmp, path)
            saved.append(rec)
        except Exception:
            continue
    return saved


def list_bank(*, qtype: str = "", difficulty: str = "", subject: str = "", query: str = "",
              limit: int = 300) -> list[dict]:
    directory = _bank_dir()
    if not directory.exists():
        return []
    needle = (query or "").strip().lower()
    records: list[dict] = []
    for path in directory.glob("*.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(rec, dict) or not rec.get("question"):
            continue
        if qtype and rec.get("type") != qtype:
            continue
        if difficulty and rec.get("difficulty") != difficulty:
            continue
        if subject and rec.get("subject") != subject:
            continue
        if needle and needle not in str(rec.get("question", "")).lower():
            continue
        records.append(rec)
    records.sort(key=lambda r: float(r.get("created_at") or 0), reverse=True)
    return records[: max(1, int(limit))]


def delete_bank_question(question_id: str) -> bool:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "", str(question_id or ""))
    if not safe:
        return False
    path = _bank_dir() / f"{safe}.json"
    try:
        if path.exists():
            path.unlink()
            return True
    except OSError:
        pass
    return False


def bank_to_questions(records: list[dict]) -> list[dict]:
    """Convert bank records to the question format used by grading/rendering."""
    out = []
    for rec in records:
        out.append({
            "number": len(out) + 1, "type": rec.get("type", "short"), "question": rec.get("question", ""),
            "options": rec.get("options") or [], "answer": rec.get("answer", ""),
            "model_answer": rec.get("model_answer", ""), "explanation": rec.get("explanation", ""),
            "marks": int(rec.get("marks") or 1), "difficulty": rec.get("difficulty", "medium"),
            "bank_id": rec.get("id", ""),
        })
    return out

"""Landing page content, brand copy and contact details for Sifra.

Company/contact details live here so they are easy to update in one place.
"""
from __future__ import annotations

from . import ui

SIFRA = {
    "name": "Sifra",
    "tagline": "Prepared with care. Decided by you.",
    "product_line": "AI Teaching Workspace",
}

COMPANY = {
    "name": "IR Ideate OPC Pvt Ltd",
    "cin": "U85500MH2023OPC415822",
    "website": "https://www.ir-ideate.com",
    "website_label": "www.ir-ideate.com",
    "address_lines": ["H4, Madhuban CHS, Gyan Vikas Road, Sector 22,", "Koparkhairane, Navi Mumbai - 400709"],
    "careers_email": "karthik@ir-ideate.com",
    "support_email": "support@ir-ideate.com",
    "phones": ["+91 98864 50621", "+91 89042 99849"],
}

CONTACT = {
    "careers_email": COMPANY["careers_email"],
    "support_email": COMPANY["support_email"],
    "phones": COMPANY["phones"],
    "address": " ".join(COMPANY["address_lines"]),
    "website": COMPANY["website"],
    "website_label": COMPANY["website_label"],
    "cin": COMPANY["cin"],
    "company": COMPANY["name"],
    "contact_line": (
        f"{COMPANY['careers_email']}  |  {COMPANY['website_label']} |  {COMPANY['support_email']}"
    ),
    "contact_numbers": "Contact Numbers: " + " / ".join(COMPANY["phones"]),
    "contact_block_lines": [
        COMPANY["name"],
        *COMPANY["address_lines"],
        f"CIN: {COMPANY['cin']}",
        f"{COMPANY['careers_email']}  |  {COMPANY['website_label']} |  {COMPANY['support_email']}",
        "Contact Numbers: " + " / ".join(COMPANY["phones"]),
    ],
}


def contact_details() -> dict:
    """Public dict other pages (careers/contact) can reuse."""
    return dict(CONTACT)


def landing_html(logo_uri: str | None = None) -> str:
    logo = logo_uri if logo_uri is not None else ui._logo_data_uri()
    icon = ui.icon
    ic = ui.esc
    co = COMPANY

    nav_links = [
        ("#home", "Home"), ("#what-is-sifra", "What is Sifra"), ("#features", "Features"),
        ("#how-it-works", "How it works"), ("#about", "About"), ("#careers", "Careers"), ("#contact", "Contact"),
    ]
    nav_html = "".join(f'<a href="{href}">{label}</a>' for href, label in nav_links)

    bars = "".join(
        f'<i class="{"on" if i >= 12 else ""}" style="height:{[10, 18, 26, 14, 30, 22, 12, 28, 20, 34, 16, 26, 12, 24, 18, 30, 14, 22, 10, 26, 18, 12, 24, 16][i]}px"></i>'
        for i in range(24)
    )

    values = [
        ("shield", "Source-faithful", "Sifra stays close to your material, flags uncertainty instead of inventing facts, and keeps the original untouched."),
        ("check-circle", "Teacher-led", "Nothing is generated automatically and nothing is exported without approval. You edit, approve and decide."),
        ("sparkles", "One calm workspace", "Recordings, PDFs, documents, chat, assessments and mind maps live together in one focused place."),
        ("zap", "Fast, free-friendly AI", "Uploads are compressed before processing, and the assistant can run on free open-source models when you prefer."),
    ]
    values_html = "".join(
        f'<div class="ld-value"><div class="ic">{icon(ic_name, 17)}</div><b>{title}</b><span>{body}</span></div>'
        for ic_name, title, body in values
    )

    features = [
        ("message", "", "Sifra AI Assistant", "Chat with full teaching context. Ask questions, simplify ideas, plan lessons and get answers grounded in your uploaded material.",
         ["Slash command palette", "Voice input & read-aloud", "History & saved prompts", "Free open-source model option"]),
        ("clipboard", "gold", "AI Quiz & Assessment Generator", "Create MCQ, short-answer and long-answer questions with answer keys, explanations and automatic grading.",
         ["MCQ • short • long", "Adaptive difficulty", "Question bank", "Auto evaluation & feedback"]),
        ("library", "", "Advanced Document Intelligence", "Upload PDF, DOCX, PPTX, TXT, Markdown, CSV and HTML files. Organise them by subject and class, then search and chat across them.",
         ["By subject & class", "Full-text search", "Chat with multiple documents", "Summaries & key points"]),
        ("network", "gold", "AI Mind Map & Concept Generator", "Turn a chapter into an interactive mind map, discover related concepts and generate flowcharts that make complex topics visual.",
         ["Interactive mind maps", "Related concepts", "Flowcharts", "Markdown & JSON export"]),
        ("file-text", "", "Teacher-Reviewed Learning Workspace", "Bring a lecture recording, PDF, link or text. Get a transcript, structured notes, summary, flashcards and quizzes on demand.",
         ["Transcript & notes", "Summary & flashcards", "Quiz with explanations", "PDF, Word, Markdown & JSON export"]),
        ("mic", "gold", "Voice-to-Text with Smart Compression", "Record or upload audio/video, compress it before processing, transcribe long sessions in parallel and keep a searchable transcript library.",
         ["Upload compression", "Long-recording chunks", "Searchable library", "Rename & reuse transcripts"]),
    ]
    features_html = ""
    for ic_name, tone, title, body, tags in features:
        tags_html = "".join(f"<span>{t}</span>" for t in tags)
        features_html += (
            f'<div class="ld-feature {tone}"><div class="ic">{icon(ic_name, 19)}</div>'
            f'<h3>{title}</h3><p>{body}</p><div class="tagrow">{tags_html}</div></div>'
        )

    steps = [
        ("01", "Bring your material", "Upload audio or video, PDF, DOCX, PPTX or text. Sifra compresses the upload first, then extracts clean text."),
        ("02", "Review &amp; approve", "Check the transcript or extracted text. Edit if you wish and approve the exact source every output will use."),
        ("03", "Learn, chat &amp; create", "Generate notes, summaries, flashcards and quizzes on demand, chat with the assistant, build assessments and visualise mind maps."),
        ("04", "Approve &amp; export", "Review the result, approve it and export PDF, Word, Markdown, text or JSON. Nothing leaves without your approval."),
    ]
    steps_html = "".join(
        f'<div class="ld-step"><span class="n">{n}</span><h3>{title}</h3><p>{body}</p></div>' for n, title, body in steps
    )

    roles = ["AI / ML Engineering", "Full-stack &amp; Streamlit", "Product Design", "Educator Partnerships", "Content &amp; Community"]
    roles_html = "".join(f"<span>{r}</span>" for r in roles)
    phones_html = "".join(
        f'<div class="ld-contact-item"><div class="ic">{icon("phone", 16)}</div><div><b>Phone</b>'
        f'<a href="tel:{p.replace(" ", "")}">{p}</a></div></div>' for p in co["phones"]
    )
    address_html = "<br>".join(co["address_lines"])
    contact_block_html = "<br>".join(ic(line) for line in CONTACT["contact_block_lines"])

    faq_items = [
        ("What does Sifra do?",
         "Sifra turns lecture recordings, PDFs, slides and text documents into teacher-reviewed classroom material — transcript, "
         "structured notes, summary, flashcards and quizzes. It also gives you an AI teaching assistant, a quiz and assessment "
         "generator, a multi-document library with search, and mind map and flowchart generators."),
        ("Does Sifra generate materials automatically?",
         "No. Sifra generates only what you ask for, one output at a time. You review and approve the source first, and export "
         "stays locked until the material is approved."),
        ("Which file types can I upload?",
         "Audio and video recordings (MP3, WAV, M4A, AAC, MP4, MOV, MKV, WEBM, AVI, M4V), PDF, DOCX, PPTX, TXT, Markdown, CSV "
         "and HTML. Uploads are compressed before processing to keep them fast and light."),
        ("Is the AI assistant free and open source?",
         "Sifra can run its chat assistant on free, open-source models through any OpenAI-compatible endpoint such as Ollama "
         "locally, vLLM, LM Studio or hosted open models. If Google Gemini is connected, Sifra can use it too."),
        ("How does the quiz generator grade answers?",
         "Multiple-choice answers are graded instantly. Short and long answers are evaluated automatically using keyword and "
         "completeness checks, with optional AI feedback, and Sifra recommends a difficulty for your next quiz."),
        ("How do I contact Sifra or share my resume?",
         f"Email your resume to {co['careers_email']} and reach the team at {co['support_email']} or "
         f"{' / '.join(co['phones'])}. Sifra is built by {co['name']}, {co['address_lines'][0]} {co['address_lines'][1]}."),
    ]
    faq_html = "".join(
        f'<details{" open" if i == 0 else ""}><summary>{q}</summary><p>{a}</p></details>'
        for i, (q, a) in enumerate(faq_items)
    )

    html = f"""
<div class="sf-landing">
  <nav class="ld-nav" aria-label="Sifra landing navigation">
    <div class="inner">
      <a class="ld-brand" href="#home"><img src="{logo}" alt="Sifra logo"><b>Sifra</b></a>
      <div class="ld-links">{nav_html}</div>
      <a class="ld-cta gold" href="?page=workspace">Try Sifra {icon("arrow-right", 14)}</a>
    </div>
  </nav>

  <header class="ld-hero" id="home">
    <div class="ld-wrap">
      <div class="ld-hero-grid">
        <div>
          <span class="ld-eyebrow">{icon("sparkles", 13)} AI Teaching Workspace</span>
          <h1>Prepared with care.<br><span class="grad">Decided by you.</span></h1>
          <p class="ld-lead">Sifra turns a lecture recording, PDF or document into teacher-reviewed classroom material —
          transcript, structured notes, summary, flashcards and quizzes — and adds an AI assistant, assessments,
          document intelligence and mind maps. Export as PDF or Word when you approve.</p>
          <div class="ld-actions">
            <a class="ld-cta" href="?page=workspace">Try Sifra {icon("arrow-right", 15)}</a>
            <a class="ld-cta ghost" href="#what-is-sifra">What is Sifra?</a>
          </div>
          <div class="ld-formats">
            <span>MP3 · WAV · M4A · AAC</span><span>MP4 · MOV · WEBM</span>
            <span>PDF · DOCX · PPTX · TXT</span><span>PDF &amp; Word export</span><span>Light &amp; dark mode</span>
          </div>
        </div>
        <div class="ld-mock" aria-label="Sifra workspace preview">
          <div class="ld-mock-top"><b>Workspace preview · Photosynthesis</b><span class="ld-pill">Teacher reviewed</span></div>
          <div class="ld-wave">
            <span class="play">▶</span>
            <span class="bars">{bars}</span>
            <span class="t">1.0x</span>
          </div>
          <div class="ld-tabs"><span class="on">Notes</span><span>Summary</span><span>Quiz</span><span>Flashcards</span></div>
          <div class="ld-doc">
            <h4>Photosynthesis: how plants make food</h4>
            <ul>
              <li><strong>Photosynthesis</strong> converts light energy into chemical energy.</li>
              <li><strong>Chloroplasts</strong> contain <strong>chlorophyll</strong>, which absorbs red and blue light.</li>
              <li>Inputs: carbon dioxide, water, light. Outputs: glucose, oxygen.</li>
            </ul>
            <span class="flag">For teacher review: one passage was unclear in the audio and is marked [unclear].</span>
          </div>
        </div>
      </div>
      <div class="ld-badge-row">
        <span>Teacher-approved exports</span><span>7 guided slash commands</span>
        <span>Upload compression before processing</span><span>Chat with multiple documents</span>
        <span>Auto-graded assessments</span><span>Interactive mind maps</span>
      </div>
    </div>
  </header>

  <section class="alt" id="what-is-sifra">
    <div class="ld-wrap">
      <div class="ld-sec-head">
        <span class="kicker">What is Sifra</span>
        <h2>One workspace that turns <em>talk and text into teaching.</em></h2>
        <p>Sifra is an AI teaching workspace for educators, tutors and students. It is designed around one belief:
        AI should do the heavy lifting, while the teacher keeps the final say.</p>
      </div>
      <div class="ld-about-grid">
        <div class="ld-about-copy">
          <p><strong>Sifra starts where your material already is.</strong> Upload a recorded lecture, a PDF chapter,
          a presentation or plain text. Sifra compresses the upload, extracts clean text, and turns your approved
          source into the study material you choose — never a pile of auto-generated clutter.</p>
          <p><strong>It does more than summarise.</strong> The AI assistant answers questions grounded in your uploaded
          documents, listens to voice input and reads replies aloud. The assessment studio creates MCQ, short-answer and
          long-answer questions with answer keys, explanations, a question bank and automatic grading. A document library
          organises files by subject and class, searches inside them, summarises them and chats across several at once.
          And the mind map studio turns a chapter into an interactive concept map, related-concept list and flowchart.</p>
          <p><strong>It is calm by design.</strong> A soft, two-column workspace with light and dark modes keeps the focus on
          the work. Every output is generated on demand; every export waits for your approval. The original source is
          always preserved, and unclear passages are flagged for review rather than silently guessed.</p>
          <p><strong>It works with AI you choose.</strong> Google Gemini powers source cleanup, learning material and
          transcription when connected. The chat assistant can run on free, open-source models through Ollama or any
          OpenAI-compatible endpoint, so Sifra stays useful even without a paid AI key.</p>
        </div>
        <div class="ld-values">{values_html}</div>
      </div>
    </div>
  </section>

  <section id="features">
    <div class="ld-wrap">
      <div class="ld-sec-head">
        <span class="kicker">Features</span>
        <h2>Everything you need to <em>teach, study and create.</em></h2>
        <p>From a single recording to a full study kit — each feature is built to work on its own and together.</p>
      </div>
      <div class="ld-features">{features_html}</div>
    </div>
  </section>

  <section class="alt" id="how-it-works">
    <div class="ld-wrap">
      <div class="ld-sec-head">
        <span class="kicker">How it works</span>
        <h2>Four calm steps from <em>source to study kit.</em></h2>
        <p>Sifra keeps the teacher in control at every stage: compress, extract, review, approve, create and export.</p>
      </div>
      <div class="ld-steps">{steps_html}</div>
    </div>
  </section>

  <section id="about">
    <div class="ld-wrap">
      <div class="ld-sec-head">
        <span class="kicker">About Sifra</span>
        <h2>Technology that works <em>for the teacher.</em></h2>
        <p>Sifra is built by {ic(co['name'])}, an Indian technology company (CIN {ic(co['cin'])}). We design tools that
        respect the craft of teaching: faithful to the source, clear about uncertainty, and always reviewable by a human.</p>
      </div>
      <div class="ld-about-grid">
        <div class="ld-about-copy">
          <p><strong>Our mission.</strong> Teachers spend hours turning lectures into notes, quizzes and revision material.
          Sifra gives that time back without taking editorial control away. It is equally useful for students who want to
          revise from their own class material and for tutors building lessons.</p>
          <p><strong>What we believe.</strong> AI should be a careful assistant, not an authority. That is why Sifra marks
          unclear audio, preserves the original source, never overwrites your edits, and requires explicit approval before
          anything is exported.</p>
          <p><strong>Where we are.</strong> Sifra is an early-stage product from {ic(co['name'])}, based in Navi Mumbai,
          India. We are a small team of engineers, designers and educators, and we would love to hear from teachers and
          collaborators. <a href="#contact">Talk to us</a> or visit <a href="{ic(co['website'])}" target="_blank"
          rel="noopener">{ic(co['website_label'])}</a>.</p>
        </div>
        <div class="ld-career-card">
          <h3>At a glance</h3>
          <div class="ld-contact-list">
            <div class="ld-contact-item"><div class="ic">{icon("briefcase", 16)}</div><div><b>Company</b>
              <span>{ic(co['name'])}</span></div></div>
            <div class="ld-contact-item"><div class="ic">{icon("pin", 16)}</div><div><b>Office</b>
              <span>{address_html}</span></div></div>
            <div class="ld-contact-item"><div class="ic">{icon("shield", 16)}</div><div><b>CIN</b>
              <span>{ic(co['cin'])}</span></div></div>
            <div class="ld-contact-item"><div class="ic">{icon("globe", 16)}</div><div><b>Website</b>
              <a href="{ic(co['website'])}" target="_blank" rel="noopener">{ic(co['website_label'])}</a></div></div>
          </div>
        </div>
      </div>
    </div>
  </section>

  <section class="alt" id="careers">
    <div class="ld-wrap">
      <div class="ld-sec-head">
        <span class="kicker">Careers</span>
        <h2>Help us build the <em>teacher's companion.</em></h2>
        <p>We are hiring curious, kind people who care about education and craft. Join us at {ic(co['name'])}.</p>
      </div>
      <div class="ld-careers">
        <div class="ld-career-card">
          <h3>About Sifra, briefly</h3>
          <p>Sifra is an AI teaching workspace that turns lecture recordings, PDFs, presentations and documents into
          teacher-reviewed notes, summaries, flashcards, quizzes and assessments. It adds a context-aware AI assistant
          with voice input and read-aloud, a multi-document library with search and summaries, and mind map and flowchart
          generators. The product is built by {ic(co['name'])} in Navi Mumbai, with one guiding rule: AI prepares, the
          teacher decides.</p>
          <p>If you are excited by thoughtful AI products for education, we would love to read your resume. Tell us what
          you have built, what you care about, and how you would make Sifra better for teachers and students.</p>
          <div class="ld-roles">{roles_html}</div>
          <p style="margin-top:14px;display:flex;gap:10px;flex-wrap:wrap">
            <a class="ld-cta gold" href="mailto:{ic(co['careers_email'])}?subject=Application%20for%20Sifra%20-%20Resume">
              {icon("mail", 15)} Email your resume</a>
            <a class="ld-cta ghost" href="mailto:{ic(co['support_email'])}?subject=Hello%20Sifra%20team">
              {icon("message", 14)} Contact the team</a>
          </p>
        </div>
        <div class="ld-career-card">
          <h3>Send us your resume</h3>
          <p>Email your resume to <a href="mailto:{ic(co['careers_email'])}"><strong>{ic(co['careers_email'])}</strong></a>.
          Please include a short note about the role you are interested in and a link to your portfolio, GitHub or
          anything you are proud of. You can also copy <a href="mailto:{ic(co['support_email'])}">{ic(co['support_email'])}</a>
          for general enquiries.</p>
          <div class="ld-contact-list">
            <div class="ld-contact-item"><div class="ic">{icon("mail", 16)}</div><div><b>Careers — resume &amp; roles</b>
              <a href="mailto:{ic(co['careers_email'])}">{ic(co['careers_email'])}</a></div></div>
            <div class="ld-contact-item"><div class="ic">{icon("message", 16)}</div><div><b>General support</b>
              <a href="mailto:{ic(co['support_email'])}">{ic(co['support_email'])}</a></div></div>
            <div class="ld-contact-item"><div class="ic">{icon("globe", 16)}</div><div><b>Company website</b>
              <a href="{ic(co['website'])}" target="_blank" rel="noopener">{ic(co['website_label'])}</a></div></div>
            <div class="ld-contact-item"><div class="ic">{icon("pin", 16)}</div><div><b>Registered office · {ic(co['name'])}</b>
              <span>{address_html}</span></div></div>
            <div class="ld-contact-item"><div class="ic">{icon("shield", 16)}</div><div><b>CIN</b>
              <span>{ic(co['cin'])}</span></div></div>
          </div>
          <p class="tiny" aria-label="{ic(co['name'])}, {' '.join(co['address_lines'])}" style="margin-top:12px;line-height:1.65;white-space:pre-wrap">{contact_block_html}</p>
        </div>
      </div>
    </div>
  </section>

  <section id="contact">
    <div class="ld-wrap">
      <div class="ld-sec-head">
        <span class="kicker">Contact</span>
        <h2>Let's <em>talk.</em></h2>
        <p>Questions about Sifra, a demo for your school, feedback or a partnership idea — we would love to hear from you.</p>
      </div>
      <div class="ld-contact-list" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr))">
        <div class="ld-contact-item"><div class="ic">{icon("mail", 16)}</div><div><b>General &amp; support</b>
          <a href="mailto:{ic(co['support_email'])}">{ic(co['support_email'])}</a></div></div>
        <div class="ld-contact-item"><div class="ic">{icon("briefcase", 16)}</div><div><b>Careers &amp; resumes</b>
          <a href="mailto:{ic(co['careers_email'])}">{ic(co['careers_email'])}</a></div></div>
        {phones_html}
        <div class="ld-contact-item"><div class="ic">{icon("pin", 16)}</div><div><b>{ic(co['name'])}</b>
          <span>{address_html}</span></div></div>
        <div class="ld-contact-item"><div class="ic">{icon("shield", 16)}</div><div><b>CIN</b>
          <span>{ic(co['cin'])}</span></div></div>
        <div class="ld-contact-item"><div class="ic">{icon("globe", 16)}</div><div><b>Website</b>
          <a href="{ic(co['website'])}" target="_blank" rel="noopener">{ic(co['website_label'])}</a></div></div>
      </div>
      <div class="ld-career-card" style="margin-top:16px">
        <p class="tiny" aria-label="{ic(co['name'])}, {' '.join(co['address_lines'])}" style="margin:0;line-height:1.75;white-space:pre-wrap">{contact_block_html}</p>
      </div>
    </div>
  </section>

  <section class="alt" id="faq">
    <div class="ld-wrap">
      <div class="ld-sec-head">
        <span class="kicker">FAQ</span>
        <h2>Questions, <em>answered.</em></h2>
      </div>
      <div class="ld-faq">{faq_html}</div>
    </div>
  </section>

  <section id="start">
    <div class="ld-wrap">
      <div class="ld-cta-band">
        <div>
          <h2>Bring your next lecture to life.</h2>
          <p>Open the workspace, add a recording or document, and let Sifra prepare the first draft. You stay in charge
          of what gets used and what gets shared.</p>
        </div>
        <a class="ld-cta gold" href="?page=workspace">Open Sifra workspace {icon("arrow-up-right", 15)}</a>
      </div>
    </div>
  </section>

  <footer class="ld-footer">
    <div class="inner">
      <div>
        <b class="brand"><img src="{logo}" alt="Sifra">Sifra</b>
        <p>Sifra is an AI teaching workspace that turns lecture recordings and documents into teacher-reviewed learning
        material, with a context-aware AI assistant, assessments, document intelligence and mind maps.</p>
        <p style="margin-top:12px">A product of {ic(co['name'])} · CIN {ic(co['cin'])}</p>
      </div>
      <div>
        <h5>Product</h5>
        <a href="#what-is-sifra">What is Sifra</a>
        <a href="#features">Features</a>
        <a href="#how-it-works">How it works</a>
        <a href="?page=workspace">Open workspace</a>
      </div>
      <div>
        <h5>Company</h5>
        <a href="#about">About</a>
        <a href="#careers">Careers</a>
        <a href="#contact">Contact</a>
        <a href="{ic(co['website'])}" target="_blank" rel="noopener">{ic(co['website_label'])}</a>
      </div>
    </div>
    <div class="ld-copy">
      <span>© 2027 Sifra · {ic(co['name'])} · All rights reserved.</span>
      <span>{ic(co['address_lines'][0])} {ic(co['address_lines'][1])} · {ic(co['careers_email'])} · {' / '.join(co['phones'])}</span>
    </div>
  </footer>
</div>
"""
    return ui.h(html)

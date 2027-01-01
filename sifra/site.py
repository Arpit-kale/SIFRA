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

    def kw(text: str, tone: str = "") -> str:
        cls = f"kw {tone}".strip()
        return f'<span class="{cls}">{text}</span>'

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
        ("shield", "Source-faithful", f"Stays close to your {kw('material')}, flags {kw('uncertainty')} instead of inventing facts, and keeps the {kw('original untouched')}."),
        ("check-circle", "Teacher-led", f"Nothing is generated {kw('automatically')} and nothing is {kw('exported')} without your {kw('approval')}."),
        ("sparkles", "One calm workspace", f"{kw('Recordings')}, {kw('PDFs')}, {kw('chat')}, {kw('assessments')} and {kw('mind maps')} live together in one focused place."),
        ("zap", "Fast, free-friendly AI", f"Uploads are {kw('compressed')} first, and chat runs on free {kw('open-source')} models when you prefer."),
    ]
    values_html = "".join(
        f'<div class="ld-value"><div class="ic">{icon(ic_name, 16)}</div><b>{title}</b><span>{body}</span></div>'
        for ic_name, title, body in values
    )

    features = [
        ("message", "", "Sifra AI Assistant", f"Chat with full {kw('teaching context')}. {kw('Simplify ideas')}, {kw('plan lessons')} and get answers {kw('grounded')} in your material.",
         ["Slash commands", "Voice &amp; read-aloud", "Open-source option"]),
        ("clipboard", "gold", "AI Quiz &amp; Assessment Generator", f"Create {kw('MCQ')}, {kw('short and long-answer')} questions with {kw('answer keys')}, explanations and {kw('auto-grading')}.",
         ["Adaptive difficulty", "Question bank", "Auto evaluation"]),
        ("library", "", "Advanced Document Intelligence", f"Upload {kw('PDF, DOCX, PPTX')}, TXT, CSV and HTML. Organise by {kw('subject')} and {kw('chat across files')}.",
         ["Subject &amp; class", "Full-text search", "Summaries"]),
        ("network", "gold", "AI Mind Map &amp; Concept Generator", f"Turn any chapter into an interactive {kw('mind map')}, {kw('related concepts')} and visual {kw('flowcharts')}.",
         ["Interactive maps", "Flowcharts", "MD &amp; JSON export"]),
        ("file-text", "", "Teacher-Reviewed Learning Workspace", f"Turn a lecture or PDF into a {kw('transcript')}, {kw('structured notes')}, {kw('summary')}, {kw('flashcards')} and {kw('quizzes')}.",
         ["Transcript &amp; notes", "Flashcards", "PDF &amp; Word export"]),
        ("mic", "gold", "Voice-to-Text with Smart Compression", f"{kw('Compress')} audio and video before processing, transcribe {kw('long sessions')} and keep a {kw('searchable library')}.",
         ["Smart compression", "Parallel chunks", "Searchable library"]),
    ]
    features_html = ""
    for ic_name, tone, title, body, tags in features:
        tags_html = "".join(f"<span>{t}</span>" for t in tags)
        features_html += (
            f'<div class="ld-feature {tone}"><div class="ic">{icon(ic_name, 18)}</div>'
            f'<h3>{title}</h3><p>{body}</p><div class="tagrow">{tags_html}</div></div>'
        )

    steps = [
        ("01", "Bring your material", f"Upload {kw('audio, video')}, {kw('PDF, DOCX, PPTX')} or text. {kw('Sifra')} compresses first and extracts {kw('clean text')}."),
        ("02", "Review &amp; approve", f"Check the {kw('transcript')} or text, {kw('edit')} if you like, and {kw('approve')} the exact source every output uses."),
        ("03", "Learn, chat &amp; create", f"Generate {kw('notes')}, summaries, {kw('flashcards')}, {kw('quizzes')} and {kw('mind maps')} on demand — never clutter."),
        ("04", "Approve &amp; export", f"Review the result, {kw('approve')} it and export {kw('PDF')}, {kw('Word')}, {kw('Markdown')} or {kw('JSON')} when ready."),
    ]
    steps_html = "".join(
        f'<div class="ld-step"><span class="n">{n}</span><h3>{title}</h3><p>{body}</p></div>' for n, title, body in steps
    )

    roles = ["AI / ML Engineering", "Full-stack &amp; Streamlit", "Product Design", "Educator Partnerships", "Content &amp; Community"]
    roles_html = "".join(f"<span>{r}</span>" for r in roles)
    phones_html = "".join(
        f'<div class="ld-contact-item"><div class="ic">{icon("phone", 15)}</div><div><b>Phone</b>'
        f'<a href="tel:{p.replace(" ", "")}">{p}</a></div></div>' for p in co["phones"]
    )
    address_html = "<br>".join(co["address_lines"])
    contact_block_html = "<br>".join(ic(line) for line in CONTACT["contact_block_lines"])

    faq_items = [
        ("What does Sifra do?",
         f"Sifra turns {kw('lecture recordings')}, PDFs, slides and text documents into {kw('teacher-reviewed classroom material')} — "
         f"{kw('transcript')}, {kw('structured notes')}, summary, {kw('flashcards')} and {kw('quizzes')}. It also gives you an "
         f"{kw('AI teaching assistant')}, a quiz and assessment generator, a {kw('multi-document library')} with search, and "
         f"{kw('mind map')} and flowchart generators."),
        ("Does Sifra generate materials automatically?",
         f"No. Sifra generates only what you ask for, {kw('one output at a time')}. You {kw('review and approve')} the source first, "
         f"and {kw('export stays locked')} until the material is approved."),
        ("Which file types can I upload?",
         f"Audio and video recordings ({kw('MP3, WAV, M4A, AAC')}, {kw('MP4, MOV, MKV, WEBM')}, AVI, M4V), "
         f"{kw('PDF, DOCX, PPTX')}, TXT, Markdown, CSV and HTML. Uploads are {kw('compressed before processing')} to keep them fast and light."),
        ("Is the AI assistant free and open source?",
         f"Sifra can run its chat assistant on free, {kw('open-source models')} through any OpenAI-compatible endpoint such as "
         f"{kw('Ollama')} locally, {kw('vLLM')}, {kw('LM Studio')} or hosted open models. If {kw('Google Gemini')} is connected, Sifra can use it too."),
        ("How does the quiz generator grade answers?",
         f"{kw('Multiple-choice')} answers are graded {kw('instantly')}. Short and long answers are evaluated automatically using "
         f"{kw('keyword and completeness checks')}, with optional {kw('AI feedback')}, and Sifra recommends a {kw('difficulty')} for your next quiz."),
        ("How do I contact Sifra or share my resume?",
         f"Email your resume to {kw(co['careers_email'])} and reach the team at {kw(co['support_email'])} or "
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
      <a class="ld-brand" href="#home"><img src="{logo}" alt="Sifra logo"><span class="ld-brand-text"><b>Sifra</b><small>AI Teaching Workspace</small></span></a>
      <div class="ld-links">{nav_html}</div>
      <a class="ld-cta gold" href="?page=workspace">Try Sifra {icon("arrow-right", 14)}</a>
    </div>
  </nav>

  <header class="ld-hero" id="home">
    <div class="ld-wrap">
      <div class="ld-hero-grid">
        <div>
          <span class="ld-eyebrow">{icon("sparkles", 13)} AI Teaching Workspace</span>
          <h1>Prepared with {kw("care")}.<br><span class="grad">Decided by you.</span></h1>
          <p class="ld-lead">Turn any {kw("lecture recording")}, {kw("PDF")} or {kw("slide deck")} into {kw("teacher-reviewed", "gold")}
          {kw("notes")}, {kw("flashcards")}, {kw("quizzes", "gold")} and {kw("mind maps")}.
          Powered by {kw("AI")}. {kw("Approved by you", "gold")}.</p>
          <div class="ld-actions">
            <a class="ld-cta" href="?page=workspace">Try Sifra {icon("arrow-right", 15)}</a>
            <a class="ld-cta ghost" href="#what-is-sifra">Explore Sifra</a>
          </div>
          <div class="ld-formats">
            <span>MP3 · WAV · M4A</span><span>MP4 · MOV · WEBM</span>
            <span>PDF · DOCX · PPTX</span><span>PDF &amp; Word export</span>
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
              <li><strong>Chloroplasts</strong> contain <strong>chlorophyll</strong>, absorbing red and blue light.</li>
              <li>Inputs: carbon dioxide, water, light. Outputs: glucose, oxygen.</li>
            </ul>
            <span class="flag">For teacher review: one passage was marked [unclear] in the audio.</span>
          </div>
        </div>
      </div>
      <div class="ld-badge-row">
        <span>Teacher-approved exports</span><span>7 slash commands</span>
        <span>Smart upload compression</span><span>Multi-document chat</span>
        <span>Auto-graded assessments</span><span>Interactive mind maps</span>
      </div>
    </div>
  </header>

  <section class="alt" id="what-is-sifra">
    <div class="ld-wrap">
      <div class="ld-sec-head">
        <span class="kicker">What is Sifra</span>
        <h2>Turn {kw("talk and text")} into <em>calm teaching.</em></h2>
        <p>Built for {kw("educators")}, {kw("tutors")} and {kw("students")} around one belief: {kw("AI prepares")}, the teacher keeps the {kw("final say")}.</p>
      </div>
      <div class="ld-about-grid">
        <div class="ld-about-copy">
          <p><strong>Start with what you already have.</strong> Upload a {kw("recorded lecture")}, {kw("PDF chapter")}, {kw("presentation")} or text. {kw("Sifra")} compresses it, extracts {kw("clean text")}, and creates only the material you ask for.</p>
          <p><strong>More than a summary.</strong> Use the {kw("AI assistant")} grounded in your files, build auto-graded {kw("assessments")}, search across a {kw("multi-document library")}, and turn chapters into visual {kw("mind maps")}.</p>
          <p><strong>Calm and open by design.</strong> {kw("Unclear passages")} are flagged instead of guessed, {kw("originals are preserved")}, and chat runs on {kw("Google Gemini")} or free {kw("open-source")} models like {kw("Ollama")}.</p>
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
        <p>From a {kw("single recording")} to a {kw("full study kit")} — each feature is built to work on its own and {kw("together")}.</p>
      </div>
      <div class="ld-features">{features_html}</div>
    </div>
  </section>

  <section class="alt" id="how-it-works">
    <div class="ld-wrap">
      <div class="ld-sec-head">
        <span class="kicker">How it works</span>
        <h2>Four calm steps from <em>source to study kit.</em></h2>
        <p>Sifra keeps the teacher in control at every stage: {kw("compress")}, {kw("extract")}, {kw("review")}, {kw("approve")}, {kw("create")} and {kw("export")}.</p>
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
        respect the {kw("craft of teaching")}: {kw("faithful to the source")}, clear about {kw("uncertainty")}, and always reviewable by a {kw("human")}.</p>
      </div>
      <div class="ld-about-grid">
        <div class="ld-about-copy">
          <p><strong>Our mission.</strong> Teachers spend hours turning lectures into {kw("notes")}, {kw("quizzes")} and revision material.
          Sifra gives that {kw("time back")} without taking {kw("editorial control")} away. It is equally useful for students who want to
          revise from their own class material and for tutors building lessons.</p>
          <p><strong>What we believe.</strong> AI should be a {kw("careful assistant")}, not an authority. That is why Sifra {kw("marks unclear audio")},
          preserves the original source, {kw("never overwrites")} your edits, and requires {kw("explicit approval")} before
          anything is exported.</p>
          <p><strong>Where we are.</strong> Sifra is an early-stage product from {ic(co['name'])}, based in {kw("Navi Mumbai, India")}.
          We are a small team of {kw("engineers, designers and educators")}, and we would love to hear from teachers and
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
              <span>CIN: {ic(co['cin'])}</span></div></div>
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
        <p>We are hiring {kw("curious, kind people")} who care about {kw("education and craft")}. Join us at {ic(co['name'])}.</p>
      </div>
      <div class="ld-careers">
        <div class="ld-career-card">
          <h3>About Sifra, briefly</h3>
          <p>Sifra is an {kw("AI teaching workspace")} that turns lecture recordings, PDFs, presentations and documents into
          {kw("teacher-reviewed notes")}, summaries, flashcards, quizzes and assessments. It adds a context-aware {kw("AI assistant")}
          with voice input and read-aloud, a multi-document library with search and summaries, and {kw("mind map")} and flowchart
          generators. The product is built by {ic(co['name'])} in Navi Mumbai, with one guiding rule: {kw("AI prepares, the teacher decides")}.</p>
          <p>If you are excited by {kw("thoughtful AI products")} for education, we would love to read your {kw("resume")}. Tell us what
          you have built, what you care about, and how you would make Sifra better for teachers and students.</p>
          <div class="ld-roles">{roles_html}</div>
          <p style="margin-top:16px">
            <a class="ld-cta gold" href="mailto:{ic(co['careers_email'])}?subject=Application%20for%20Sifra%20-%20Resume">
              {icon("mail", 15)} Email your resume</a>
          </p>
        </div>
        <div class="ld-career-card">
          <h3>Send us your resume</h3>
          <p>Email your {kw("resume")} to <a href="mailto:{ic(co['careers_email'])}"><strong>{ic(co['careers_email'])}</strong></a>.
          Please include a short note about the {kw("role")} you are interested in and a link to your {kw("portfolio, GitHub")}, or
          anything you are proud of.</p>
          <div class="ld-contact-list">
            <div class="ld-contact-item"><div class="ic">{icon("mail", 16)}</div><div><b>Careers &amp; resumes</b>
              <a href="mailto:{ic(co['careers_email'])}">{ic(co['careers_email'])}</a></div></div>
          </div>
        </div>
      </div>
    </div>
  </section>

  <section id="contact">
    <div class="ld-wrap">
      <div class="ld-sec-head">
        <span class="kicker">Contact</span>
        <h2>Let's <em>talk.</em></h2>
        <p>{kw("Questions")} about Sifra, a {kw("demo for your school")}, {kw("feedback")} or a {kw("partnership idea")} — we would love to hear from you.</p>
      </div>
      <div class="ld-contact-list" style="grid-template-columns:repeat(auto-fit,minmax(300px,1fr))">
        <div class="ld-contact-item"><div class="ic">{icon("mail", 16)}</div><div><b>Support</b>
          <a href="mailto:{ic(co['support_email'])}">{ic(co['support_email'])}</a></div></div>
        {phones_html}
        <div class="ld-contact-item"><div class="ic">{icon("pin", 16)}</div><div><b>Office · {ic(co['name'])}</b>
          <span>{address_html}</span></div></div>
        <div class="ld-contact-item"><div class="ic">{icon("globe", 16)}</div><div><b>Website</b>
          <a href="{ic(co['website'])}" target="_blank" rel="noopener">{ic(co['website_label'])}</a></div></div>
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
          <h2>Bring your {kw("next lecture")} to life.</h2>
          <p>Open the workspace, add a {kw("recording or document")}, and let Sifra prepare the {kw("first draft")}. You stay {kw("in charge")}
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

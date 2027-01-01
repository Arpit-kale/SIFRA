"""Optional React 18 + Tailwind CSS landing page for Streamlit.

Runs natively inside Streamlit via st.components.v1.html using CDN React/Tailwind
so no Node.js build step or separate server is required.
"""
from __future__ import annotations

import json

import streamlit.components.v1 as components

from . import site, ui


def react_landing_html(theme: str = "light", logo_uri: str | None = None) -> str:
    """Return a self-contained HTML document mounting the React + Tailwind landing page."""
    logo = logo_uri if logo_uri is not None else ui._logo_data_uri()
    data = {
        "theme": "dark" if theme == "dark" else "light",
        "logo": logo,
        "sifra": site.SIFRA,
        "company": site.COMPANY,
        "phones": site.COMPANY["phones"],
        "address": " ".join(site.COMPANY["address_lines"]),
    }
    payload = json.dumps(data).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en" class="{"dark" if theme == "dark" else ""}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Sifra — AI Teaching Workspace</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&display=swap" rel="stylesheet" />
  <script src="https://cdn.tailwindcss.com"></script>
  <script>
    tailwind.config = {{
      darkMode: 'class',
      theme: {{
        extend: {{
          fontFamily: {{
            sans: ['Inter', 'system-ui', 'sans-serif'],
            display: ['Plus Jakarta Sans', 'system-ui', 'sans-serif'],
          }},
          colors: {{
            canvas: {{ light: '#F8FAFC', dark: '#0B0F19' }},
            surface: {{ light: '#FFFFFF', dark: '#111827' }},
          }},
        }},
      }},
    }};
  </script>
  <script crossorigin src="https://unpkg.com/react@18/umd/react.production.min.js"></script>
  <script crossorigin src="https://unpkg.com/react-dom@18/umd/react-dom.production.min.js"></script>
  <script src="https://unpkg.com/@babel/standalone/babel.min.js"></script>
  <style>
    html {{ scroll-behavior: smooth; }}
    body {{ margin: 0; font-family: 'Inter', system-ui, sans-serif; transition: background-color 250ms ease, color 250ms ease; }}
    .kw {{
      display: inline; padding: 1px 4px; margin: 0 -1px; border-radius: 6px;
      background-repeat: no-repeat; background-position: 0 96%; background-size: 100% 2px;
      transition: color 220ms cubic-bezier(.22,1,.36,1), background-size 280ms cubic-bezier(.22,1,.36,1), background-position 280ms cubic-bezier(.22,1,.36,1);
    }}
    .kw:hover {{ background-position: 0 100%; background-size: 100% 100%; }}
    .reveal {{ opacity: 0; transform: translateY(16px); transition: opacity 500ms cubic-bezier(.22,1,.36,1), transform 500ms cubic-bezier(.22,1,.36,1); }}
    .reveal.in {{ opacity: 1; transform: translateY(0); }}
    @media (prefers-reduced-motion: reduce) {{
      .reveal {{ opacity: 1; transform: none; transition: none; }}
      html {{ scroll-behavior: auto; }}
    }}
  </style>
</head>
<body class="bg-[#F8FAFC] text-[#0F172A] dark:bg-[#0B0F19] dark:text-[#F8FAFC]">
  <div id="root"></div>
  <script>window.__SIFRA_DATA__ = {payload};</script>
  <script type="text/babel">
    const {{ useState, useEffect }} = React;
    const DATA = window.__SIFRA_DATA__;
    const CO = DATA.company;

    const SECTIONS = [
      ["#home", "Home"],
      ["#what-is-sifra", "What is Sifra"],
      ["#features", "Features"],
      ["#how-it-works", "How it works"],
      ["#about", "About"],
      ["#careers", "Careers"],
      ["#contact", "Contact"],
    ];

    const KW = ({{ children, color = "blue" }}) => {{
      const map = {{
        blue: "bg-[linear-gradient(120deg,rgba(29,78,216,.16),rgba(59,130,246,.08))] hover:text-[#1D4ED8] dark:hover:text-[#60A5FA]",
        teal: "bg-[linear-gradient(120deg,rgba(13,148,136,.16),rgba(20,184,166,.08))] hover:text-[#0F766E] dark:hover:text-[#2DD4BF]",
        violet: "bg-[linear-gradient(120deg,rgba(109,40,217,.15),rgba(139,92,246,.08))] hover:text-[#6D28D9] dark:hover:text-[#A78BFA]",
        amber: "bg-[linear-gradient(120deg,rgba(245,158,11,.22),rgba(251,191,36,.11))] hover:text-[#B45309] dark:hover:text-[#FBBF24]",
        emerald: "bg-[linear-gradient(120deg,rgba(16,185,129,.16),rgba(52,211,153,.08))] hover:text-[#047857] dark:hover:text-[#34D399]",
        rose: "bg-[linear-gradient(120deg,rgba(225,29,72,.14),rgba(244,63,94,.07))] hover:text-[#BE123C] dark:hover:text-[#FB7185]",
        sky: "bg-[linear-gradient(120deg,rgba(2,132,199,.16),rgba(14,165,233,.08))] hover:text-[#0369A1] dark:hover:text-[#38BDF8]",
      }};
      return <span className={{"kw " + (map[color] || map.blue)}}>{{children}}</span>;
    }};

    const FEATURES = [
      ["Sifra AI Assistant", "Chat with full teaching context. Simplify ideas, plan lessons and get answers grounded in your material.", ["Slash commands", "Voice & read-aloud", "Open-source option"]],
      ["AI Quiz & Assessment Generator", "Create MCQ, short and long-answer questions with answer keys, explanations and auto-grading.", ["Adaptive difficulty", "Question bank", "Auto evaluation"]],
      ["Advanced Document Intelligence", "Upload PDF, DOCX, PPTX, TXT, CSV and HTML. Organise by subject and chat across files.", ["Subject & class", "Full-text search", "Summaries"]],
      ["AI Mind Map & Concept Generator", "Turn any chapter into an interactive mind map, related concepts and visual flowcharts.", ["Interactive maps", "Flowcharts", "MD & JSON export"]],
      ["Teacher-Reviewed Learning Workspace", "Turn a lecture or PDF into a transcript, structured notes, summary, flashcards and quizzes.", ["Transcript & notes", "Flashcards", "PDF & Word export"]],
      ["Voice-to-Text with Smart Compression", "Compress audio and video before processing, transcribe long sessions and keep a searchable library.", ["Smart compression", "Parallel chunks", "Searchable library"]],
    ];

    const STEPS = [
      ["01", "Bring your material", "Upload audio, video, PDF, DOCX, PPTX or text. Sifra compresses first and extracts clean text."],
      ["02", "Review & approve", "Check the transcript or text, edit if you like, and approve the exact source every output uses."],
      ["03", "Learn, chat & create", "Generate notes, summaries, flashcards, quizzes and mind maps on demand — never clutter."],
      ["04", "Approve & export", "Review the result, approve it and export PDF, Word, Markdown or JSON when ready."],
    ];

    const FAQS = [
      ["What does Sifra do?", "Sifra turns lecture recordings, PDFs, slides and text documents into teacher-reviewed classroom material — transcript, structured notes, summary, flashcards and quizzes."],
      ["Does Sifra generate materials automatically?", "No. Sifra generates only what you ask for, one output at a time. Export stays locked until you approve."],
      ["Which file types can I upload?", "MP3, WAV, M4A, AAC, MP4, MOV, MKV, WEBM, AVI, M4V, PDF, DOCX, PPTX, TXT, Markdown, CSV and HTML."],
      ["Is the AI assistant free and open source?", "Yes — run on free open-source models via Ollama, vLLM or LM Studio, or connect Google Gemini."],
      ["How do I contact Sifra or share my resume?", `Email your resume to ${{CO.careers_email}} and reach the team at ${{CO.support_email}} or ${{DATA.phones.join(" / ")}}.`],
    ];

    function App() {{
      const [dark, setDark] = useState(() => {{
        try {{
          const saved = localStorage.getItem("sifra-theme");
          return saved ? saved === "dark" : DATA.theme === "dark";
        }} catch {{
          return DATA.theme === "dark";
        }}
      }});
      const [openFaq, setOpenFaq] = useState(0);

      useEffect(() => {{
        document.documentElement.classList.toggle("dark", dark);
        try {{ localStorage.setItem("sifra-theme", dark ? "dark" : "light"); }} catch {{}}
      }}, [dark]);

      useEffect(() => {{
        const els = document.querySelectorAll(".reveal");
        const io = new IntersectionObserver((entries) => {{
          entries.forEach((e) => {{ if (e.isIntersecting) e.target.classList.add("in"); }});
        }}, {{ threshold: 0.08 }});
        els.forEach((el) => io.observe(el));
        return () => io.disconnect();
      }}, []);

      const navTo = (e, id) => {{
        e.preventDefault();
        const el = document.querySelector(id);
        if (el) el.scrollIntoView({{ behavior: "smooth", block: "start" }});
      }};

      const openWorkspace = (e) => {{
        e.preventDefault();
        try {{
          const target = new URL(window.top.location.href);
          target.searchParams.set("page", "workspace");
          window.top.location.assign(target.toString());
        }} catch {{
          try {{
            window.parent.location.search = "?page=workspace";
          }} catch {{
            window.open("?page=workspace", "_top");
          }}
        }}
      }};

      return (
        <div className="min-h-screen bg-[#F8FAFC] text-[#0F172A] dark:bg-[#0B0F19] dark:text-[#F8FAFC] transition-colors duration-300">
          <nav className="sticky top-0 z-50 backdrop-blur-md bg-[#F8FAFC]/80 dark:bg-[#0B0F19]/80 border-b border-[#E2E8F0] dark:border-white/10">
            <div className="max-w-6xl mx-auto px-6 h-[68px] flex items-center justify-between gap-4">
              <a href="#home" onClick={{(e) => navTo(e, "#home")}} className="flex items-center gap-2.5 no-underline">
                {{DATA.logo && <img src={{DATA.logo}} alt="Sifra logo" className="w-9 h-9 rounded-xl object-cover shadow" />}}
                <div className="leading-tight">
                  <div className="font-display font-extrabold text-lg tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">Sifra</div>
                  <div className="text-[10px] font-semibold tracking-widest uppercase text-[#64748B]">AI Teaching Workspace</div>
                </div>
              </a>
              <div className="hidden lg:flex items-center gap-6 text-[13px] font-medium text-[#475569] dark:text-[#94A3B8]">
                {{SECTIONS.map(([href, label]) => (
                  <a key={{href}} href={{href}} onClick={{(e) => navTo(e, href)}} className="hover:text-[#1D4ED8] dark:hover:text-[#60A5FA] transition-colors">{{label}}</a>
                ))}}
              </div>
              <div className="flex items-center gap-2.5">
                <button
                  onClick={{() => setDark(!dark)}}
                  title={{dark ? "Switch to light mode" : "Switch to dark mode"}}
                  className="w-9 h-9 rounded-full border border-[#E2E8F0] dark:border-white/15 bg-white dark:bg-[#111827] flex items-center justify-center text-sm hover:scale-105 active:scale-95 transition-transform"
                >
                  {{dark ? "☀" : "☾"}}
                </button>
                <a
                  href="?page=workspace"
                  onClick={{openWorkspace}}
                  className="inline-flex items-center gap-1.5 rounded-full bg-[#F59E0B] hover:bg-[#D97706] dark:bg-[#FBBF24] dark:hover:bg-[#F59E0B] text-[#0B0F19] font-display font-bold text-[13px] px-4 py-2 shadow-sm hover:-translate-y-0.5 active:scale-95 transition-all"
                >
                  Try Sifra →
                </a>
              </div>
            </div>
          </nav>

          <header id="home" className="scroll-mt-20 py-20 lg:py-28">
            <div className="max-w-6xl mx-auto px-6 grid lg:grid-cols-2 gap-12 items-center">
              <div className="reveal in">
                <span className="inline-flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.12em] px-3.5 py-1.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200 dark:bg-amber-400/10 dark:text-amber-300 dark:border-amber-400/20 mb-6">
                  AI Teaching Workspace
                </span>
                <h1 className="font-display font-extrabold text-5xl lg:text-6xl tracking-[-0.03em] leading-[1.04] mb-5">
                  Prepared with <KW color="blue">care</KW>.<br />
                  <span className="text-[#1D4ED8] dark:text-[#60A5FA]">Decided by you.</span>
                </h1>
                <p className="text-[17px] leading-[1.65] text-[#475569] dark:text-[#94A3B8] max-w-[54ch] mb-8">
                  Turn any <KW color="blue">lecture recording</KW>, <KW color="violet">PDF</KW> or slide deck into{" "}
                  <KW color="amber">teacher-reviewed</KW> notes, <KW color="teal">flashcards</KW>, <KW color="rose">quizzes</KW> and{" "}
                  <KW color="emerald">mind maps</KW>.
                </p>
                <div className="flex flex-wrap gap-3">
                  <a href="?page=workspace" onClick={{openWorkspace}} className="rounded-full bg-[#1D4ED8] hover:bg-[#1E40AF] dark:bg-[#3B82F6] dark:hover:bg-[#2563EB] text-white font-semibold text-sm px-6 py-3 shadow hover:-translate-y-0.5 active:scale-95 transition-all">
                    Try Sifra →
                  </a>
                  <a href="#what-is-sifra" onClick={{(e) => navTo(e, "#what-is-sifra")}} className="rounded-full border border-[#E2E8F0] dark:border-white/15 px-6 py-3 text-sm font-semibold hover:border-[#1D4ED8] dark:hover:border-[#60A5FA] transition-colors">
                    Explore Sifra
                  </a>
                </div>
              </div>
              <div className="reveal in rounded-2xl bg-white dark:bg-[#111827] border border-[#E2E8F0] dark:border-white/10 p-6 shadow-xl">
                <div className="flex items-center justify-between mb-4">
                  <span className="font-display font-bold text-sm">Workspace preview · Photosynthesis</span>
                  <span className="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 dark:bg-emerald-400/10 dark:text-emerald-300">Teacher reviewed</span>
                </div>
                <div className="rounded-xl bg-[#F8FAFC] dark:bg-[#172033] border border-[#E2E8F0] dark:border-white/10 p-4 text-sm leading-relaxed text-[#475569] dark:text-[#CBD5E1]">
                  <div className="font-display font-bold text-[#0F172A] dark:text-[#F8FAFC] mb-2">Photosynthesis: how plants make food</div>
                  <ul className="list-disc pl-5 space-y-1">
                    <li><strong>Photosynthesis</strong> converts light energy into chemical energy.</li>
                    <li><strong>Chloroplasts</strong> contain <strong>chlorophyll</strong>, absorbing red and blue light.</li>
                    <li>Inputs: carbon dioxide, water, light. Outputs: glucose, oxygen.</li>
                  </ul>
                </div>
              </div>
            </div>
          </header>

          <section id="what-is-sifra" className="scroll-mt-20 py-24 border-y border-[#E2E8F0] dark:border-white/10 bg-white dark:bg-[#0E1322]">
            <div className="max-w-6xl mx-auto px-6 reveal">
              <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-[#0F766E] dark:text-[#2DD4BF] mb-3">What is Sifra</div>
              <h2 className="font-display font-extrabold text-3xl lg:text-4xl tracking-[-0.03em] mb-4">Turn <KW color="teal">talk and text</KW> into calm teaching.</h2>
              <p className="text-[#475569] dark:text-[#94A3B8] max-w-[65ch] leading-[1.65]">
                Built for <KW color="teal">educators</KW>, tutors and students around one belief: <KW color="amber">AI prepares</KW>, the teacher keeps the final say.
              </p>
            </div>
          </section>

          <section id="features" className="scroll-mt-20 py-24">
            <div className="max-w-6xl mx-auto px-6">
              <div className="reveal mb-12">
                <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-[#6D28D9] dark:text-[#A78BFA] mb-3">Features</div>
                <h2 className="font-display font-extrabold text-3xl lg:text-4xl tracking-[-0.03em]">Everything you need to <KW color="violet">teach, study and create</KW>.</h2>
              </div>
              <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-5 items-stretch">
                {{FEATURES.map(([title, body, tags], i) => (
                  <div key={{title}} style={{{{ transitionDelay: `${{i * 60}}ms` }}}} className="reveal rounded-2xl bg-white dark:bg-[#111827] border border-[#E2E8F0] dark:border-white/10 p-7 hover:-translate-y-1 hover:border-[#6D28D9]/40 dark:hover:border-[#A78BFA]/40 transition-all shadow-sm flex flex-col">
                    <h3 className="font-display font-bold text-lg mb-2">{{title}}</h3>
                    <p className="text-sm text-[#475569] dark:text-[#94A3B8] leading-[1.6] mb-4 flex-1">{{body}}</p>
                    <div className="flex flex-wrap gap-1.5">
                      {{tags.map((t) => (
                        <span key={{t}} className="text-[11px] px-2.5 py-0.5 rounded-full bg-[#F1F5F9] dark:bg-white/5 text-[#475569] dark:text-[#CBD5E1]">{{t}}</span>
                      ))}}
                    </div>
                  </div>
                ))}}
              </div>
            </div>
          </section>

          <section id="how-it-works" className="scroll-mt-20 py-24 border-y border-[#E2E8F0] dark:border-white/10 bg-white dark:bg-[#0E1322]">
            <div className="max-w-6xl mx-auto px-6">
              <div className="reveal mb-12">
                <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-[#B45309] dark:text-[#FBBF24] mb-3">How it works</div>
                <h2 className="font-display font-extrabold text-3xl lg:text-4xl tracking-[-0.03em]">Four calm steps from <KW color="amber">source to study kit</KW>.</h2>
              </div>
              <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-5 items-stretch">
                {{STEPS.map(([n, title, body], i) => (
                  <div key={{n}} style={{{{ transitionDelay: `${{i * 60}}ms` }}}} className="reveal rounded-2xl bg-[#F8FAFC] dark:bg-[#111827] border border-[#E2E8F0] dark:border-white/10 p-7 hover:-translate-y-1 hover:border-[#F59E0B]/50 transition-all">
                    <div className="font-display font-extrabold text-2xl text-[#CBD5E1] dark:text-[#334155] mb-3">{{n}}</div>
                    <h3 className="font-display font-bold text-base mb-2">{{title}}</h3>
                    <p className="text-sm text-[#475569] dark:text-[#94A3B8] leading-[1.6]">{{body}}</p>
                  </div>
                ))}}
              </div>
            </div>
          </section>

          <section id="about" className="scroll-mt-20 py-24">
            <div className="max-w-6xl mx-auto px-6 grid lg:grid-cols-2 gap-10 items-start reveal">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-[#047857] dark:text-[#34D399] mb-3">About Sifra</div>
                <h2 className="font-display font-extrabold text-3xl tracking-[-0.03em] mb-4">Technology that works <KW color="emerald">for the teacher</KW>.</h2>
                <p className="text-[#475569] dark:text-[#94A3B8] leading-[1.65] max-w-[65ch]">
                  Built by <strong>{{CO.name}}</strong> in Navi Mumbai, India (CIN: {{CO.cin}}). Faithful to the source, clear about uncertainty, and always reviewable by a human.
                </p>
              </div>
              <div className="rounded-2xl bg-white dark:bg-[#111827] border border-[#E2E8F0] dark:border-white/10 p-7 space-y-3 text-sm">
                <div><span className="text-xs uppercase tracking-wider text-[#64748B] block">Company</span><strong>{{CO.name}}</strong></div>
                <div><span className="text-xs uppercase tracking-wider text-[#64748B] block">Office</span>{{DATA.address}}</div>
                <div><span className="text-xs uppercase tracking-wider text-[#64748B] block">CIN</span>CIN: {{CO.cin}}</div>
                <div><span className="text-xs uppercase tracking-wider text-[#64748B] block">Website</span><a href={{CO.website}} target="_blank" rel="noopener" className="text-[#1D4ED8] dark:text-[#60A5FA] hover:underline">{{CO.website_label}}</a></div>
              </div>
            </div>
          </section>

          <section id="careers" className="scroll-mt-20 py-24 border-y border-[#E2E8F0] dark:border-white/10 bg-white dark:bg-[#0E1322]">
            <div className="max-w-6xl mx-auto px-6 grid lg:grid-cols-2 gap-6 reveal">
              <div className="rounded-2xl bg-[#F8FAFC] dark:bg-[#111827] border border-[#E2E8F0] dark:border-white/10 p-7">
                <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-[#BE123C] dark:text-[#FB7185] mb-2">Careers</div>
                <h2 className="font-display font-extrabold text-2xl mb-3">Help us build the <KW color="rose">teacher's companion</KW>.</h2>
                <p className="text-sm text-[#475569] dark:text-[#94A3B8] mb-5">We are hiring curious, kind people who care about education and craft.</p>
                <a href={{`mailto:${{CO.careers_email}}?subject=Application%20for%20Sifra%20-%20Resume`}} className="inline-flex items-center rounded-full bg-[#F59E0B] hover:bg-[#D97706] text-[#0B0F19] font-bold text-sm px-5 py-2.5 transition-all">
                  Email your resume
                </a>
              </div>
              <div className="rounded-2xl bg-[#F8FAFC] dark:bg-[#111827] border border-[#E2E8F0] dark:border-white/10 p-7">
                <h3 className="font-display font-bold text-lg mb-2">Send us your resume</h3>
                <p className="text-sm text-[#475569] dark:text-[#94A3B8] mb-3">Include a short note about the role and a link to your portfolio or GitHub.</p>
                <a href={{`mailto:${{CO.careers_email}}`}} className="font-semibold text-[#1D4ED8] dark:text-[#60A5FA] hover:underline">{{CO.careers_email}}</a>
              </div>
            </div>
          </section>

          <section id="contact" className="scroll-mt-20 py-24">
            <div className="max-w-6xl mx-auto px-6 reveal">
              <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-[#0369A1] dark:text-[#38BDF8] mb-3">Contact</div>
              <h2 className="font-display font-extrabold text-3xl mb-8">Let's <KW color="sky">talk</KW>.</h2>
              <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4 text-sm">
                <div className="rounded-2xl bg-white dark:bg-[#111827] border border-[#E2E8F0] dark:border-white/10 p-5">
                  <div className="text-[10px] uppercase tracking-wider text-[#64748B] mb-1">Support</div>
                  <a href={{`mailto:${{CO.support_email}}`}} className="font-semibold hover:text-[#1D4ED8] dark:hover:text-[#60A5FA]">{{CO.support_email}}</a>
                </div>
                {{DATA.phones.map((p) => (
                  <div key={{p}} className="rounded-2xl bg-white dark:bg-[#111827] border border-[#E2E8F0] dark:border-white/10 p-5">
                    <div className="text-[10px] uppercase tracking-wider text-[#64748B] mb-1">Phone</div>
                    <a href={{`tel:${{p.replace(/\\s+/g, "")}}`}} className="font-semibold hover:text-[#1D4ED8] dark:hover:text-[#60A5FA]">{{p}}</a>
                  </div>
                ))}}
                <div className="rounded-2xl bg-white dark:bg-[#111827] border border-[#E2E8F0] dark:border-white/10 p-5">
                  <div className="text-[10px] uppercase tracking-wider text-[#64748B] mb-1">Website</div>
                  <a href={{CO.website}} target="_blank" rel="noopener" className="font-semibold hover:text-[#1D4ED8] dark:hover:text-[#60A5FA]">{{CO.website_label}}</a>
                </div>
              </div>
            </div>
          </section>

          <section id="faq" className="scroll-mt-20 py-20 border-t border-[#E2E8F0] dark:border-white/10">
            <div className="max-w-3xl mx-auto px-6 reveal">
              <h2 className="font-display font-extrabold text-3xl mb-6">Questions, answered.</h2>
              <div className="divide-y divide-[#E2E8F0] dark:divide-white/10 border-y border-[#E2E8F0] dark:border-white/10">
                {{FAQS.map(([q, a], idx) => (
                  <div key={{q}} className="py-4">
                    <button onClick={{() => setOpenFaq(openFaq === idx ? -1 : idx)}} className="w-full flex justify-between items-center text-left font-display font-semibold text-base">
                      <span>{{q}}</span>
                      <span className="text-[#F59E0B] text-xl transition-transform duration-200" style={{{{ transform: openFaq === idx ? "rotate(45deg)" : "none" }}}}>+</span>
                    </button>
                    {{openFaq === idx && <p className="mt-2.5 text-sm text-[#475569] dark:text-[#94A3B8] leading-[1.65]">{{a}}</p>}}
                  </div>
                ))}}
              </div>
            </div>
          </section>

          <footer className="bg-[#070A12] text-slate-400 py-10 text-xs">
            <div className="max-w-6xl mx-auto px-6 flex flex-wrap justify-between gap-4">
              <span>© 2027 Sifra · {{CO.name}} · CIN: {{CO.cin}}</span>
              <span>{{DATA.address}}</span>
            </div>
          </footer>
        </div>
      );
    }}

    ReactDOM.createRoot(document.getElementById("root")).render(<App />);
  </script>
</body>
</html>
"""


def render_react_landing(theme: str = "light", logo_uri: str | None = None, height: int = 900) -> None:
    """Embed the React + Tailwind landing page inside Streamlit."""
    components.html(react_landing_html(theme=theme, logo_uri=logo_uri), height=height, scrolling=True)

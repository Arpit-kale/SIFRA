"""Design system and HTML building blocks for the Sifra interface.

Sifra is the AI teaching workspace: navy + gold identity, soft rounded cards,
light/dark themes and a fixed left navigation rail.
"""
from __future__ import annotations

import base64
import html as _html
from functools import lru_cache
from pathlib import Path

import numpy as np
import plotly.graph_objects as go
import streamlit as st

from .config import TAB_META, TABS

WAVEFORM_PLAYED = "#3F5BD9"
WAVEFORM_REMAINING = "#C9D5EE"

LIGHT = {
    "bg": "#F4F7FD", "surface": "#FFFFFF", "surface-2": "#F7F9FF", "surface-3": "#EEF3FF",
    "ink": "#0B1B3A", "muted": "#566785", "soft": "#8492AF",
    "line": "#E2E8F5", "line-strong": "#CBD6EC",
    "primary": "#132E63", "primary-2": "#1E4288", "primary-ink": "#FFFFFF",
    "accent": "#F2A91A", "accent-soft": "#FFF4DC", "accent-ink": "#7A4E00",
    "blue": "#3F5BD9", "blue-soft": "#EDF1FF",
    "ok": "#1B7A5A", "ok-soft": "#E7F6EF", "warn": "#946000", "warn-soft": "#FFF4D9",
    "err": "#B42318", "err-soft": "#FDECEA",
    "shadow": "0 2px 10px rgba(15,35,80,.05)", "shadow-lift": "0 18px 45px rgba(15,35,80,.12)",
    "sidebar": "#FFFFFF", "header-bg": "rgba(244,247,253,.88)", "landing-bg": "#F4F7FD",
    "hero-grad": "radial-gradient(1200px 520px at 12% -10%, #E4ECFF 0%, rgba(244,247,253,0) 60%), radial-gradient(900px 420px at 95% 0%, #FFF0D2 0%, rgba(244,247,253,0) 55%)",
}
DARK = {
    "bg": "#070D1C", "surface": "#0E1730", "surface-2": "#131F3D", "surface-3": "#18264A",
    "ink": "#EAF0FF", "muted": "#9AACCE", "soft": "#7286AD",
    "line": "#1F2C4E", "line-strong": "#2C3D68",
    "primary": "#F2A91A", "primary-2": "#FFC24D", "primary-ink": "#0B1B3A",
    "accent": "#F5B83D", "accent-soft": "#2A2412", "accent-ink": "#FFD980",
    "blue": "#7E96FF", "blue-soft": "#16224A",
    "ok": "#4CC79C", "ok-soft": "#0F2C26", "warn": "#F0B64C", "warn-soft": "#2C2412",
    "err": "#FF7B72", "err-soft": "#33161A",
    "shadow": "0 2px 14px rgba(0,0,0,.35)", "shadow-lift": "0 22px 60px rgba(0,0,0,.5)",
    "sidebar": "#0A1328", "header-bg": "rgba(7,13,28,.9)", "landing-bg": "#070D1C",
    "hero-grad": "radial-gradient(1100px 500px at 10% -10%, #14224A 0%, rgba(7,13,28,0) 62%), radial-gradient(900px 420px at 96% 0%, #2A2110 0%, rgba(7,13,28,0) 55%)",
}
PALETTES = {"light": LIGHT, "dark": DARK}

# Landing page tokens (independent of app chrome)
LANDING_TOKENS = {
    "--ld-bg": "bg", "--ld-surface": "surface", "--ld-surface-2": "surface-2", "--ld-ink": "ink",
    "--ld-muted": "muted", "--ld-line": "line", "--ld-accent": "accent", "--ld-accent-soft": "accent-soft",
    "--ld-accent-ink": "accent-ink", "--ld-primary": "primary", "--ld-primary-ink": "primary-ink",
    "--ld-blue": "blue", "--ld-blue-soft": "blue-soft", "--ld-ok": "ok", "--ld-ok-soft": "ok-soft",
    "--ld-warn": "warn", "--ld-warn-soft": "warn-soft",
}


def h(s: str) -> str:
    """Collapse an HTML snippet to one line (Markdown treats indented lines as code)."""
    return " ".join(line.strip() for line in s.strip().splitlines())


def esc(s: str) -> str:
    return _html.escape(s or "")


# ---------------------------------------------------------------- icons (Lucide)
ICONS = {
    "folder": '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
    "mic": '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><path d="M12 19v3"/>',
    "message": '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
    "sparkles": '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/>',
    "file-text": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    "align-left": '<path d="M21 6H3"/><path d="M15 12H3"/><path d="M17 18H3"/>',
    "layers": '<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m2 12 8.58 3.91a2 2 0 0 0 1.66 0L21 12"/><path d="m2 17 8.58 3.91a2 2 0 0 0 1.66 0L21 17"/>',
    "list-checks": '<path d="m3 17 2 2 4-4"/><path d="m3 7 2 2 4-4"/><path d="M13 6h8"/><path d="M13 12h8"/><path d="M13 18h8"/>',
    "help": '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
    "sliders": '<path d="M4 21v-7"/><path d="M4 10V3"/><path d="M12 21v-9"/><path d="M12 8V3"/><path d="M20 21v-5"/><path d="M20 12V3"/><path d="M2 14h4"/><path d="M10 8h4"/><path d="M18 16h4"/>',
    "upload": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m17 8-5-5-5 5"/><path d="M12 3v15"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "check-circle": '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><path d="m22 4-10 10.01-3-3"/>',
    "clock": '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    "shield": '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1Z"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>',
    "history": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
    "save": '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7"/><path d="M7 3v4a1 1 0 0 0 1 1h7"/>',
    "refresh": '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M3 21v-5h5"/>',
    "trash": '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M10 11v6"/><path d="M14 11v6"/>',
    "plus": '<path d="M5 12h14"/><path d="M12 5v14"/>',
    "search": '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    "alert": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    "info": '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    "book": '<path d="M12 7v14"/><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/>',
    "film": '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M7 3v18"/><path d="M17 3v18"/><path d="M3 7.5h4"/><path d="M3 12h18"/><path d="M3 16.5h4"/><path d="M17 7.5h4"/><path d="M17 16.5h4"/>',
    "headphones": '<path d="M3 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a9 9 0 0 1 18 0v7a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3"/>',
    "notes": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6"/><path d="M8 13h8"/><path d="M8 17h5"/>',
    "arrow-right": '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
    "x": '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    "dashboard": '<rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/>',
    "clipboard": '<rect width="8" height="4" x="8" y="2" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="m9 14 2 2 4-4"/>',
    "library": '<path d="m16 6 4 14"/><path d="M12 6v14"/><path d="M8 8v12"/><path d="M4 4v16"/>',
    "network": '<rect x="16" y="16" width="6" height="6" rx="1"/><rect x="2" y="16" width="6" height="6" rx="1"/><rect x="9" y="2" width="6" height="6" rx="1"/><path d="M5 16v-3a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v3"/><path d="M12 12V8"/>',
    "send": '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
    "moon": '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
    "arrow-up-right": '<path d="M7 7h10v10"/><path d="M7 17 17 7"/>',
    "mail": '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>',
    "phone": '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/>',
    "pin": '<path d="M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0"/><circle cx="12" cy="10" r="3"/>',
    "briefcase": '<path d="M16 20V4a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/><rect width="20" height="14" x="2" y="6" rx="2"/>',
    "volume": '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/>',
    "zap": '<path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"/>',
    "star": '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
    "copy": '<rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
    "globe": '<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>',
    "compass": '<circle cx="12" cy="12" r="10"/><path d="m16.24 7.76-2.12 6.36-6.36 2.12 2.12-6.36 6.36-2.12z"/>',
    "trending": '<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/>',
}


def icon(name: str, size: int = 16, cls: str = "") -> str:
    """Inline Lucide-style icon (uniform 1.75px stroke, currentColor)."""
    body = ICONS.get(name, ICONS["info"])
    return (f'<svg class="ic-svg {cls}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" '
            f'aria-hidden="true" focusable="false">{body}</svg>')


BASE_CSS = r"""
:root{
 --bg:#F4F7FD;--surface:#FFFFFF;--surface-2:#F7F9FF;--surface-3:#EEF3FF;
 --ink:#0B1B3A;--muted:#566785;--soft:#8492AF;--line:#E2E8F5;--line-strong:#CBD6EC;
 --primary:#132E63;--primary-2:#1E4288;--primary-ink:#FFFFFF;
 --accent:#F2A91A;--accent-soft:#FFF4DC;--accent-ink:#7A4E00;
 --blue:#3F5BD9;--blue-soft:#EDF1FF;
 --ok:#1B7A5A;--ok-soft:#E7F6EF;--warn:#946000;--warn-soft:#FFF4D9;--err:#B42318;--err-soft:#FDECEA;
 --shadow:0 2px 10px rgba(15,35,80,.05);--shadow-lift:0 18px 45px rgba(15,35,80,.12);
 --sidebar:#FFFFFF;--header-bg:rgba(244,247,253,.88);--landing-bg:#F4F7FD;
 --hero-grad:radial-gradient(1200px 520px at 12% -10%,#E4ECFF 0%,rgba(244,247,253,0) 60%),radial-gradient(900px 420px at 95% 0%,#FFF0D2 0%,rgba(244,247,253,0) 55%);
 --radius:18px;--radius-sm:12px;
 --font:"Inter","Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;
 --font-display:"Plus Jakarta Sans","Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;
}
html,body,[class*="css"]{font-family:var(--font);}
html{scroll-behavior:smooth;}
.stApp{background:var(--bg)!important;color:var(--ink)!important;}
[data-testid="stHeader"]{display:none!important;}
[data-testid="stToolbar"]{right:.6rem;top:.5rem;}
footer{visibility:hidden;}
.block-container{padding-top:1.1rem!important;padding-bottom:3rem!important;max-width:1500px!important;padding-left:2.1rem!important;padding-right:2.1rem!important;}
h1,h2,h3,h4,h5,h6,.ws-title,.h-card,.empty-title{font-family:var(--font-display);color:var(--ink);letter-spacing:-.02em;}
p,li,label,.stMarkdown{color:var(--ink);}
a{color:var(--blue);text-decoration:none;}
a:hover{text-decoration:underline;}
::selection{background:var(--accent);color:#0B1B3A;}
.stMarkdown a{color:var(--blue);}

/* ---------- fixed left navigation ---------- */
[data-testid="stSidebar"]{background:var(--sidebar)!important;border-right:1px solid var(--line)!important;width:258px!important;}
[data-testid="stSidebar"]>div{background:var(--sidebar)!important;}
[data-testid="stSidebar"] [data-testid="stSidebarContent"]{padding-top:.4rem;}
[data-testid="stSidebar"] [data-testid="stSidebarUserContent"]{padding:1.1rem .95rem 1rem;display:flex;flex-direction:column;min-height:calc(100vh - 1rem);}
[data-testid="stSidebar"] [data-testid="stSidebarCollapseButton"] button,
[data-testid="stSidebarCollapsedControl"] button{color:var(--muted);}
.sf-brand-card{display:flex;align-items:center;gap:.7rem;padding:.35rem .25rem .9rem;border-bottom:1px solid var(--line);margin-bottom:.6rem;}
.sf-brand-logo{width:46px;height:46px;border-radius:14px;object-fit:cover;background:var(--surface-2);box-shadow:var(--shadow);}
.sf-brand-name{font-family:var(--font-display);font-weight:800;font-size:21px;line-height:1.05;color:var(--ink);letter-spacing:-.02em;}
.sf-brand-sub{font-size:11px;color:var(--muted);font-weight:500;margin-top:2px;}
.sf-brand-card .ver{display:none;}
.nav-label{font-size:10px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--soft);margin:.85rem .35rem .35rem;}
[data-testid="stSidebar"] .stButton button{justify-content:flex-start!important;text-align:left!important;border-radius:12px!important;min-height:2.5rem!important;font-size:13px!important;font-weight:600!important;padding:.45rem .75rem!important;}
[data-testid="stSidebar"] .stButton button[kind="tertiary"]{background:transparent!important;color:var(--muted)!important;border:1px solid transparent!important;}
[data-testid="stSidebar"] .stButton button[kind="tertiary"]:hover{background:var(--surface-2)!important;color:var(--ink)!important;border-color:var(--line)!important;}
[data-testid="stSidebar"] .stButton button[kind="primary"]{background:linear-gradient(135deg,var(--primary),var(--primary-2))!important;color:var(--primary-ink)!important;border:none!important;box-shadow:0 6px 18px rgba(19,46,99,.25)!important;}
[data-testid="stSidebar"] [data-testid="stPopoverButton"]{justify-content:flex-start!important;width:100%;font-size:12.5px!important;font-weight:600!important;min-height:2.4rem!important;background:var(--surface-2)!important;border:1px solid var(--line)!important;border-radius:12px!important;color:var(--ink)!important;padding:.4rem .75rem!important;}
.sf-side-foot{border-top:1px solid var(--line);padding:.95rem .3rem 0;margin-top:auto;}
.sf-side-foot .tagline{font-family:var(--font-display);font-weight:700;font-size:12.5px;color:var(--ink);line-height:1.35;}
.sf-side-foot .row{display:flex;align-items:center;justify-content:space-between;font-size:10px;color:var(--soft);margin-top:.35rem;}
.sf-side-foot .u{letter-spacing:.06em;text-transform:uppercase;font-weight:600;}
.sf-side-foot .ver{display:none;}
.stElementContainer:has(.sf-side-foot){margin-top:auto;}
[data-testid="stSidebarUserContent"]>div{display:flex;flex-direction:column;flex:1;}

/* ---------- top bar ---------- */
.st-key-topbar{position:sticky;top:0;z-index:30;background:var(--header-bg);backdrop-filter:blur(14px);border-bottom:1px solid var(--line);margin:-1.1rem -2.1rem 1.25rem;padding:.55rem 2.1rem .5rem;}
.st-key-topbar [data-testid="stHorizontalBlock"]{align-items:center;}
.sf-topbar-title{display:flex;align-items:center;gap:.5rem;font-family:var(--font-display);font-weight:700;font-size:16px;color:var(--ink);padding-top:.25rem;}
.sf-topbar-title .dot{width:8px;height:8px;border-radius:50%;background:var(--accent);display:inline-block;}
.sf-topbar-right{display:flex;align-items:center;justify-content:flex-end;gap:.55rem;}
.sf-avatar{width:34px;height:34px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-family:var(--font-display);font-weight:800;font-size:13px;color:#fff;background:linear-gradient(135deg,#132E63,#3F5BD9);border:2px solid var(--surface);box-shadow:var(--shadow);}
.st-key-theme_toggle button{width:36px!important;min-height:36px!important;height:36px!important;padding:0!important;border-radius:50%!important;background:var(--surface)!important;border:1px solid var(--line)!important;color:var(--ink)!important;justify-content:center!important;box-shadow:var(--shadow);}
.st-key-theme_toggle button:hover{border-color:var(--accent)!important;color:var(--accent-ink)!important;}

/* ---------- greeting + prompt bar ---------- */
.sf-greeting{padding:.4rem .1rem .2rem;}
.sf-greeting .hello{font-size:12px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:var(--accent-ink);margin-bottom:.3rem;}
.sf-greeting h1{font-size:clamp(26px,3vw,38px);line-height:1.12;margin:0;font-weight:800;color:var(--ink);}
.sf-greeting h1 em{font-style:normal;color:var(--blue);}
.st-key-promptbar{background:var(--surface);border:1px solid var(--line);border-radius:22px;box-shadow:var(--shadow);padding:.65rem .75rem .6rem 1rem;margin:.7rem 0 1.15rem;}
.st-key-promptbar [data-testid="stHorizontalBlock"]{align-items:center;gap:.3rem;}
.st-key-promptbar .stTextInput input{border:none!important;background:transparent!important;box-shadow:none!important;font-size:14.5px!important;padding-left:.2rem!important;color:var(--ink)!important;}
.st-key-promptbar .stTextInput>div{border:none!important;background:transparent!important;}
.st-key-promptbar [data-baseweb="input"]{border:none!important;background:transparent!important;}
.st-key-promptbar .stButton button{width:40px!important;min-height:40px!important;height:40px!important;padding:0!important;border-radius:50%!important;justify-content:center!important;background:var(--surface-2)!important;border:1px solid var(--line)!important;color:var(--ink)!important;}
.st-key-promptbar .stButton button[kind="primary"]{background:linear-gradient(135deg,var(--primary),var(--primary-2))!important;color:var(--primary-ink)!important;border:none!important;}
.st-key-promptbar .stButton button:hover{border-color:var(--accent)!important;}

/* ---------- 4-column feature cards ---------- */
.sf-feature-card{background:var(--surface);border:1px solid var(--line);border-radius:18px;padding:1rem 1rem .55rem;min-height:158px;display:flex;flex-direction:column;box-shadow:var(--shadow);transition:transform .16s ease,box-shadow .16s ease,border-color .16s ease;position:relative;}
.sf-feature-card:hover{transform:translateY(-2px);box-shadow:var(--shadow-lift);border-color:var(--accent);}
.sf-feature-card .fc-icon{width:36px;height:36px;border-radius:11px;display:inline-flex;align-items:center;justify-content:center;background:var(--blue-soft);color:var(--blue);margin-bottom:.55rem;}
.sf-feature-card .fc-title{font-family:var(--font-display);font-weight:700;font-size:14.5px;color:var(--ink);margin-bottom:.2rem;}
.sf-feature-card .fc-desc{font-size:12px;color:var(--muted);line-height:1.45;flex:1;}
.sf-feature-card .fc-arrow{position:absolute;right:.85rem;bottom:.55rem;color:var(--muted);}
.sf-feature-card.gold .fc-icon{background:var(--accent-soft);color:var(--accent-ink);}
.sf-feature-card .fc-cta{height:0;overflow:visible;}
[class*="st-key-cardbtn_"] button{width:100%!important;justify-content:space-between!important;background:transparent!important;border:none!important;color:var(--muted)!important;font-size:11.5px!important;min-height:1.2rem!important;padding:0 .2rem!important;margin-top:-1.1rem!important;position:relative;z-index:2;}
[class*="st-key-cardbtn_"] button:hover{color:var(--blue)!important;background:transparent!important;}

/* ---------- panels ---------- */
.st-key-ingest,.st-key-workspace,.st-key-chat_ctx,.st-key-chat_main,.sf-panel{background:var(--surface)!important;border:1px solid var(--line)!important;border-radius:var(--radius)!important;padding:1.1rem 1.15rem!important;box-shadow:var(--shadow);}
.st-key-ingest,.st-key-workspace{min-height:520px;}
.st-key-docview,.st-key-doctoolbar{background:transparent!important;}
.eyebrow{font-size:10px;font-weight:800;letter-spacing:.14em;text-transform:uppercase;color:var(--accent-ink);margin-bottom:.2rem;}
.h-card{font-family:var(--font-display);font-weight:800;font-size:22px;line-height:1.15;color:var(--ink);letter-spacing:-.02em;margin:.1rem 0 .3rem;}
.p-muted{font-size:12.5px;color:var(--muted);line-height:1.55;margin:.15rem 0 .55rem;}
.tiny{font-size:11px!important;color:var(--soft)!important;line-height:1.5;}
.ws-title{font-family:var(--font-display);font-weight:800;font-size:24px;line-height:1.15;color:var(--ink);letter-spacing:-.02em;}
.ws-meta{display:flex;align-items:center;flex-wrap:wrap;gap:.45rem;font-size:11.5px;color:var(--muted);margin-top:.25rem;}
.ws-meta i{width:3px;height:3px;border-radius:50%;background:var(--line-strong);display:inline-block;}
.chip{display:inline-flex;align-items:center;gap:.32rem;font-size:10.5px;font-weight:700;letter-spacing:.02em;padding:.28rem .6rem;border-radius:999px;background:var(--surface-2);color:var(--muted);border:1px solid var(--line);white-space:nowrap;}
.chip.ok{background:var(--ok-soft);color:var(--ok);border-color:transparent;}
.chip.warn{background:var(--warn-soft);color:var(--warn);border-color:transparent;}
.chip.err{background:var(--err-soft);color:var(--err);border-color:transparent;}
.note{display:flex;gap:.55rem;align-items:flex-start;background:var(--surface-2);border:1px solid var(--line);border-radius:14px;padding:.65rem .8rem;font-size:12.5px;line-height:1.5;color:var(--ink);margin:.35rem 0 .55rem;}
.note svg{margin-top:.15rem;flex-shrink:0;color:var(--blue);}
.note.ok{background:var(--ok-soft);border-color:transparent;}
.note.ok svg{color:var(--ok);}
.note.info{background:var(--blue-soft);border-color:transparent;}
.note.info svg{color:var(--blue);}
.note.err{background:var(--err-soft);border-color:transparent;}
.note.err svg{color:var(--err);}
.note b{font-weight:700;}
.note code{background:rgba(127,127,127,.15);padding:1px 5px;border-radius:5px;font-size:11.5px;}
.sf-pill{display:inline-flex;align-items:center;gap:.4rem;border:1px solid var(--line);border-radius:999px;padding:.28rem .65rem;font-size:10.5px;font-weight:700;background:var(--surface);color:var(--muted);}
.sf-pill b{width:6px;height:6px;border-radius:50%;background:var(--soft);display:inline-block;}
.sf-pill.ok{color:var(--ok);background:var(--ok-soft);border-color:transparent;}
.sf-pill.ok b{background:var(--ok);}
.sf-pill.working{color:var(--blue);background:var(--blue-soft);border-color:transparent;}
.sf-pill.working b{background:var(--blue);}
.sf-pill.ready{color:var(--warn);background:var(--warn-soft);border-color:transparent;}
.sf-pill.ready b{background:var(--accent);}

/* ---------- horizontal 4-step tracker ---------- */
.sf-steps{display:grid;grid-template-columns:repeat(4,1fr);gap:.5rem;margin:.75rem 0 1rem;}
.sf-step{display:flex;align-items:center;gap:.55rem;padding:.55rem .7rem;border-radius:14px;border:1px solid var(--line);background:var(--surface-2);min-width:0;}
.sf-step .num{width:24px;height:24px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-size:11px;font-weight:800;background:var(--surface);border:1px solid var(--line-strong);color:var(--muted);flex-shrink:0;}
.sf-step .lbl{font-size:11.5px;font-weight:700;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.sf-step .sb{font-size:9.5px;color:var(--soft);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.sf-step.complete{border-color:transparent;background:var(--ok-soft);}
.sf-step.complete .num{background:var(--ok);border-color:var(--ok);color:#fff;}
.sf-step.complete .lbl{color:var(--ok);}
.sf-step.active{border-color:var(--accent);background:var(--accent-soft);}
.sf-step.active .num{background:var(--accent);border-color:var(--accent);color:#0B1B3A;}
.sf-step.active .lbl{color:var(--accent-ink);}
.sf-step.error{border-color:transparent;background:var(--err-soft);}
.sf-step.error .num{background:var(--err);border-color:var(--err);color:#fff;}

/* ---------- vertical pipeline (legacy) ---------- */
.pl-head{display:flex;justify-content:space-between;align-items:flex-start;gap:.5rem;margin-bottom:.6rem;}
.pl-title{font-family:var(--font-display);font-weight:800;font-size:17px;color:var(--ink);}
.pl-step{display:flex;gap:.65rem;padding:.5rem 0;position:relative;}
.pl-dot{width:24px;height:24px;border-radius:50%;background:var(--surface-2);border:1px solid var(--line-strong);color:var(--muted);display:inline-flex;align-items:center;justify-content:center;font-size:10px;font-weight:800;flex-shrink:0;}
.pl-step.complete .pl-dot{background:var(--ok);border-color:var(--ok);color:#fff;}
.pl-step.active .pl-dot{background:var(--accent);border-color:var(--accent);color:#0B1B3A;}
.pl-step.error .pl-dot{background:var(--err);border-color:var(--err);color:#fff;}
.pl-label{font-size:12.5px;font-weight:700;color:var(--ink);}
.pl-desc{font-size:11px;color:var(--muted);line-height:1.45;}
.tabcap{display:flex;justify-content:space-between;align-items:center;gap:.75rem;margin:.1rem 0 .55rem;font-size:11.5px;color:var(--muted);}
.tabcap .dot{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--blue);margin-right:.4rem;}
.doc-end{text-align:center;font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;color:var(--soft);padding:1rem 0 .35rem;}

/* ---------- empty / processing states ---------- */
.empty{display:flex;justify-content:center;padding:.4rem 0 .2rem;}
.empty-card{width:100%;background:var(--surface-2);border:1px solid var(--line);border-radius:18px;padding:1.05rem 1.1rem;}
.empty-head{display:flex;justify-content:space-between;align-items:center;gap:.6rem;}
.empty-title{font-family:var(--font-display);font-weight:800;font-size:24px;color:var(--ink);margin:.35rem 0 .35rem;letter-spacing:-.02em;}
.empty-lead{font-size:12.5px;color:var(--muted);line-height:1.6;margin:0 0 .7rem;}
.empty-grid{display:grid;grid-template-columns:1fr 1fr;gap:.45rem;}
.empty-item{display:flex;align-items:flex-start;gap:.55rem;background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:.5rem .6rem;}
.empty-item .ic{width:28px;height:28px;border-radius:9px;background:var(--blue-soft);color:var(--blue);display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;}
.empty-item .rt{font-size:12px;font-weight:700;color:var(--ink);}
.empty-item .rd{font-size:10.5px;color:var(--muted);line-height:1.35;}
.empty-item .n{margin-left:auto;font-size:10px;color:var(--soft);font-weight:700;}
.empty-foot{display:flex;align-items:center;gap:.4rem;font-size:10.5px;color:var(--soft);margin-top:.65rem;}
.proc{text-align:center;padding:1.5rem 1rem;background:var(--surface);border:1px solid var(--line);border-radius:18px;}
.proc h2{font-family:var(--font-display);font-weight:800;font-size:24px;margin:.35rem 0;}
.proc .lead{font-size:12.5px;color:var(--muted);max-width:560px;margin:0 auto;}
.proc .spin{width:30px;height:30px;border-radius:50%;border:3px solid var(--line);border-top-color:var(--blue);margin:0 auto;animation:sfspin 1s linear infinite;}
@keyframes sfspin{to{transform:rotate(360deg);}}
.secs{display:flex;flex-wrap:wrap;gap:.35rem;justify-content:center;margin:.6rem 0;}
.skel{max-width:520px;margin:1rem auto 0;background:var(--surface-2);border:1px solid var(--line);border-radius:14px;padding:1rem;text-align:left;}
.skel .sk{height:9px;border-radius:6px;background:linear-gradient(90deg,var(--line) 25%,var(--surface-3) 50%,var(--line) 75%);background-size:200% 100%;animation:skshine 1.4s infinite;}
.skel .sk.t{height:14px;width:42%;margin-bottom:.6rem;}
@keyframes skshine{to{background-position:-200% 0;}}
.timer{font-size:11px;color:var(--soft);margin-top:.8rem;}
.approach{background:var(--surface-2);border:1px solid var(--line);border-radius:14px;padding:.75rem .85rem;margin-top:.6rem;}
.approach .head{display:flex;align-items:center;gap:.4rem;font-size:12px;font-weight:700;color:var(--ink);margin-bottom:.25rem;}
.approach p{font-size:11.5px;color:var(--muted);line-height:1.5;margin:0 0 .45rem;}
.approach .tags{display:flex;flex-wrap:wrap;gap:.3rem;}
.approach .tag{font-size:10px;font-weight:600;padding:.18rem .5rem;border-radius:999px;background:var(--surface);border:1px solid var(--line);color:var(--muted);}
.sf-footer{display:flex;justify-content:space-between;gap:1rem;font-size:11px;color:var(--soft);border-top:1px solid var(--line);margin-top:2rem;padding:.8rem .1rem 0;}
.sf-footer b{color:var(--ink);}

/* ---------- chat ---------- */
.ctx-row{display:flex;justify-content:space-between;align-items:center;gap:.5rem;padding:.42rem .65rem;border-bottom:1px solid var(--line);font-size:12px;}
.ctx-row:last-child{border-bottom:none;}
.ctx-row .nm{display:inline-flex;align-items:center;gap:.4rem;font-weight:600;color:var(--ink);}
.ctx-row .tiny{margin:0;}
[data-testid="stChatMessage"]{background:var(--surface)!important;border:1px solid var(--line)!important;border-radius:16px!important;padding:.85rem 1rem!important;margin-bottom:.6rem!important;}
[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]){background:var(--blue-soft)!important;}
.stChatInputContainer,.stChatInput,[data-testid="stChatInput"]{border-radius:18px!important;}
[data-testid="stChatInput"]{background:var(--surface)!important;border:1px solid var(--line)!important;box-shadow:var(--shadow);}
[data-testid="stChatInput"] textarea{color:var(--ink)!important;}
[data-testid="stBottom"]>div{background:var(--bg)!important;}

/* ---------- flashcards ---------- */
.flash-card{background:linear-gradient(145deg,var(--primary),var(--primary-2));color:#fff;border-radius:22px;padding:1.6rem 1.4rem;min-height:210px;display:flex;flex-direction:column;justify-content:space-between;box-shadow:var(--shadow-lift);}
.flash-label{font-size:10px;letter-spacing:.14em;text-transform:uppercase;font-weight:700;opacity:.75;}
.flash-card .q{font-size:20px;line-height:1.45;font-weight:600;margin:.5rem 0;}
.flash-meter{height:5px;border-radius:99px;background:rgba(255,255,255,.2);overflow:hidden;}
.flash-meter i{display:block;height:100%;background:var(--accent);}
.ftypes{display:flex;gap:.35rem;flex-wrap:wrap;margin-top:.4rem;}
.ftype{font-size:10.5px;padding:.18rem .5rem;border-radius:999px;background:var(--surface-2);border:1px solid var(--line);color:var(--muted);}

/* ---------- quiz preview ---------- */
.quiz-q{background:var(--surface-2);border:1px solid var(--line);border-radius:14px;padding:.8rem .9rem;margin-bottom:.6rem;}
.quiz-num{font-size:10px;font-weight:800;letter-spacing:.1em;text-transform:uppercase;color:var(--blue);}
.quiz-feedback{font-size:12px;border-radius:10px;padding:.45rem .6rem;margin-top:.4rem;}
.quiz-feedback.ok{background:var(--ok-soft);color:var(--ok);}
.quiz-feedback.err{background:var(--err-soft);color:var(--err);}
.quiz-meter{height:6px;border-radius:99px;background:var(--line);overflow:hidden;margin:.4rem 0;}
.quiz-meter i{display:block;height:100%;background:var(--blue);}
.audio-chips{display:flex;gap:.4rem;flex-wrap:wrap;margin:.4rem 0;}

/* ---------- Streamlit widget polish ---------- */
.stButton button,.stDownloadButton button,[data-testid="stPopoverButton"]{border-radius:12px!important;font-weight:600!important;border:1px solid var(--line)!important;background:var(--surface)!important;color:var(--ink)!important;min-height:2.35rem;transition:all .15s ease;box-shadow:none!important;}
.stButton button:hover,.stDownloadButton button:hover{border-color:var(--blue)!important;color:var(--blue)!important;}
.stButton button[kind="primary"],.stDownloadButton button[kind="primary"]{background:linear-gradient(135deg,var(--primary),var(--primary-2))!important;color:var(--primary-ink)!important;border:none!important;box-shadow:0 6px 18px rgba(19,46,99,.2)!important;}
.stButton button[kind="primary"]:hover{filter:brightness(1.08);color:var(--primary-ink)!important;}
.stButton button:disabled,.stDownloadButton button:disabled{opacity:.5!important;cursor:not-allowed!important;}
.stButton button p{font-weight:600!important;}
[data-testid="stTextInput"] input,[data-testid="stTextArea"] textarea,[data-testid="stNumberInput"] input,[data-testid="stSelectbox"] [data-baseweb="select"]>div,[data-testid="stMultiSelect"] [data-baseweb="select"]>div{background:var(--surface)!important;color:var(--ink)!important;border-radius:12px!important;border-color:var(--line)!important;}
[data-testid="stTextInput"] [data-baseweb="input"],[data-testid="stTextArea"] [data-baseweb="textarea"],[data-testid="stNumberInput"] [data-baseweb="input"]{background:var(--surface)!important;border:1px solid var(--line)!important;border-radius:12px!important;color:var(--ink)!important;}
[data-testid="stTextInput"] input::placeholder,[data-testid="stTextArea"] textarea::placeholder{color:var(--soft)!important;}
[data-testid="stTextInput"] [data-baseweb="input"]:focus-within,[data-testid="stTextArea"] [data-baseweb="textarea"]:focus-within{border-color:var(--blue)!important;box-shadow:0 0 0 3px var(--blue-soft)!important;}
[data-testid="stWidgetLabel"] p,label[data-testid="stWidgetLabel"] p{color:var(--muted)!important;font-size:12px!important;font-weight:600!important;}
[data-testid="stFileUploader"] section,[data-testid="stFileUploaderDropzone"]{background:var(--surface-2)!important;border:1.5px dashed var(--line-strong)!important;border-radius:14px!important;color:var(--muted)!important;}
[data-testid="stFileUploaderDropzone"] button{background:var(--surface)!important;color:var(--ink)!important;}
[data-testid="stFileUploaderFile"]{background:var(--surface-2)!important;border-radius:10px!important;color:var(--ink)!important;}
[data-testid="stExpander"]{background:var(--surface-2);border:1px solid var(--line);border-radius:14px!important;overflow:hidden;}
[data-testid="stExpander"] summary{color:var(--ink)!important;font-weight:600;}
[data-testid="stPopoverBody"]{background:var(--surface)!important;border:1px solid var(--line)!important;border-radius:16px!important;color:var(--ink)!important;box-shadow:var(--shadow-lift)!important;}
[data-baseweb="popover"] [role="listbox"],[data-baseweb="menu"]{background:var(--surface)!important;color:var(--ink)!important;}
[data-baseweb="select"]{color:var(--ink)!important;}
[data-baseweb="select"] span,[data-baseweb="select"] div{color:var(--ink)!important;}
[data-baseweb="tag"]{background:var(--blue-soft)!important;color:var(--blue)!important;}
[data-testid="stSegmentedControl"] button{background:transparent!important;color:var(--muted)!important;border:1px solid transparent!important;border-radius:10px!important;font-size:12px!important;font-weight:600!important;}
[data-testid="stSegmentedControl"] button[aria-checked="true"],[data-testid="stSegmentedControl"] button[kind="segmented_controlActive"]{background:var(--surface)!important;color:var(--ink)!important;border-color:var(--line)!important;box-shadow:var(--shadow)!important;}
[data-testid="stSegmentedControl"]>div{background:var(--surface-2)!important;border:1px solid var(--line)!important;border-radius:12px!important;padding:2px!important;}
[data-testid="stToggle"] label span{color:var(--ink)!important;}
[data-testid="stCaptionContainer"],.stCaption,[data-testid="stCaptionContainer"] p{color:var(--muted)!important;font-size:11.5px!important;}
hr,[data-testid="stDivider"]{border-color:var(--line)!important;}
[data-testid="stMetric"]{background:var(--surface-2);border:1px solid var(--line);border-radius:14px;padding:.7rem .85rem;}
[data-testid="stMetricValue"]{font-family:var(--font-display);color:var(--ink);}
[data-testid="stToast"]{background:var(--surface)!important;color:var(--ink)!important;border:1px solid var(--line)!important;border-radius:14px!important;}
.stSpinner p{color:var(--muted)!important;}
[data-testid="stStatusWidget"]{background:var(--surface-2)!important;border:1px solid var(--line)!important;border-radius:14px!important;color:var(--ink)!important;}
[data-testid="stCodeBlock"],code,pre{background:var(--surface-2)!important;color:var(--ink)!important;border-color:var(--line)!important;}
[data-testid="stCheckbox"] label p,[data-testid="stRadio"] label p{color:var(--ink)!important;}
.st-key-chat_ctx .stButton button,.st-key-quiz_left .stButton button{min-height:2.15rem!important;font-size:12px!important;}

/* ---------- landing page ---------- */
.stApp:has(.sf-landing) [data-testid="stSidebar"]{display:none!important;}
.stApp:has(.sf-landing) [data-testid="stSidebarCollapsedControl"]{display:none!important;}
.stApp:has(.sf-landing) .block-container{padding:0!important;max-width:100%!important;}
.stApp:has(.sf-landing) header{display:none!important;}
@keyframes ldNavIn{from{opacity:0;transform:translateY(-14px);}to{opacity:1;transform:translateY(0);}}
@keyframes ldFadeUp{from{opacity:0;transform:translateY(18px);}to{opacity:1;transform:translateY(0);}}
@keyframes ldFloat{0%,100%{transform:translateY(0);}50%{transform:translateY(-6px);}}
@keyframes ldGlowDrift{0%,100%{opacity:.78;transform:scale(1);}50%{opacity:1;transform:scale(1.06);}}
@keyframes ldHorizonShift{0%{background-position:0% 50%;}50%{background-position:100% 50%;}100%{background-position:0% 50%;}}
@keyframes ldWavePulse{0%,100%{transform:scaleY(.62);opacity:.72;}50%{transform:scaleY(1.18);opacity:1;}}

.sf-landing{--ld-navy:#071124;--ld-navy-2:#0F234A;--ld-electric:#254BFF;--ld-electric-soft:rgba(37,75,255,.10);--ld-gold:#E59610;--ld-gold-2:#FFC43D;--ld-gold-soft:rgba(245,166,35,.16);font-family:"Inter",var(--font);color:var(--ink);background:var(--landing-bg);width:100%;overflow:hidden;-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility;}
.sf-landing *{box-sizing:border-box;}
.sf-landing .ld-wrap{max-width:1160px;margin:0 auto;padding:0 32px;}

/* ---------- Interactive Per-Section Keyword Highlight (.kw) ---------- */
.sf-landing{--sec-accent:#1D4ED8;--sec-hl-1:rgba(29,78,216,.15);--sec-hl-2:rgba(29,78,216,.08);--sec-line:rgba(29,78,216,.30);--sec-soft:rgba(29,78,216,.08);}
.sf-landing #home{--sec-accent:#1D4ED8;--sec-hl-1:rgba(29,78,216,.16);--sec-hl-2:rgba(59,130,246,.08);--sec-line:rgba(29,78,216,.32);--sec-soft:rgba(29,78,216,.09);}
.sf-landing #what-is-sifra{--sec-accent:#0F766E;--sec-hl-1:rgba(13,148,136,.16);--sec-hl-2:rgba(20,184,166,.08);--sec-line:rgba(13,148,136,.34);--sec-soft:rgba(13,148,136,.09);}
.sf-landing #features{--sec-accent:#6D28D9;--sec-hl-1:rgba(109,40,217,.14);--sec-hl-2:rgba(139,92,246,.08);--sec-line:rgba(109,40,217,.32);--sec-soft:rgba(109,40,217,.08);}
.sf-landing #how-it-works{--sec-accent:#B45309;--sec-hl-1:rgba(245,158,11,.22);--sec-hl-2:rgba(251,191,36,.11);--sec-line:rgba(217,119,6,.40);--sec-soft:rgba(245,158,11,.10);}
.sf-landing #about{--sec-accent:#047857;--sec-hl-1:rgba(16,185,129,.16);--sec-hl-2:rgba(52,211,153,.08);--sec-line:rgba(5,150,105,.34);--sec-soft:rgba(16,185,129,.09);}
.sf-landing #careers{--sec-accent:#BE123C;--sec-hl-1:rgba(225,29,72,.13);--sec-hl-2:rgba(244,63,94,.07);--sec-line:rgba(225,29,72,.30);--sec-soft:rgba(225,29,72,.08);}
.sf-landing #contact{--sec-accent:#0369A1;--sec-hl-1:rgba(2,132,199,.15);--sec-hl-2:rgba(14,165,233,.08);--sec-line:rgba(2,132,199,.34);--sec-soft:rgba(2,132,199,.09);}
.sf-landing #faq{--sec-accent:#A21CAF;--sec-hl-1:rgba(192,38,211,.14);--sec-hl-2:rgba(217,70,239,.07);--sec-line:rgba(192,38,211,.30);--sec-soft:rgba(192,38,211,.08);}
.sf-landing #start{--sec-accent:#FDE68A;--sec-hl-1:rgba(251,191,36,.28);--sec-hl-2:rgba(253,230,138,.14);--sec-line:rgba(253,230,138,.50);--sec-soft:rgba(251,191,36,.16);}

.sf-landing .kw{position:relative;display:inline;color:inherit;font-weight:500;padding:1px 4px;margin:0 -1px;border-radius:6px;cursor:default;background-image:linear-gradient(120deg,var(--sec-hl-1) 0%,var(--sec-hl-2) 100%);background-repeat:no-repeat;background-position:0 96%;background-size:100% 2px;box-shadow:0 0 0 0 transparent;transition:color .22s cubic-bezier(.22,1,.36,1),background-size .28s cubic-bezier(.22,1,.36,1),background-position .28s cubic-bezier(.22,1,.36,1),box-shadow .28s cubic-bezier(.22,1,.36,1)!important;}
.sf-landing .kw:hover{color:var(--sec-accent);background-position:0 100%;background-size:100% 100%;box-shadow:0 2px 10px -2px var(--sec-hl-1);}
.sf-landing .kw.gold{background-image:linear-gradient(120deg,rgba(245,158,11,.24) 0%,rgba(251,191,36,.12) 100%);}
.sf-landing .kw.gold:hover{color:#B45309;background-position:0 100%;background-size:100% 100%;box-shadow:0 2px 10px -2px rgba(245,158,11,.25);}
.sf-landing h1 .kw{font-weight:800;border-radius:10px;padding:1px 7px;margin:0 -3px;background-size:100% 3px;}
.sf-landing h1 .kw:hover{background-size:100% 100%;}
.sf-landing h2 .kw{font-weight:800;border-radius:8px;padding:1px 5px;margin:0 -2px;background-size:100% 2.5px;}
.sf-landing h2 .kw:hover{background-size:100% 100%;}
.sf-landing .ld-sec-head .kicker{color:var(--sec-accent);}
.sf-landing .ld-sec-head .kicker:before{background:var(--sec-accent);}
.sf-landing section h2 em{color:var(--sec-accent);}
.sf-landing .ld-value:hover,.sf-landing .ld-feature:hover,.sf-landing .ld-step:hover,.sf-landing .ld-career-card:hover,.sf-landing .ld-contact-item:hover,.sf-landing .ld-faq details:hover{border-color:var(--sec-line);}
.sf-landing .ld-faq summary:hover{color:var(--sec-accent);}

/* ---------- Minimal Top Navigation ---------- */
.sf-landing .ld-nav{position:sticky;top:0;z-index:50;background:color-mix(in srgb,var(--landing-bg) 80%,transparent);backdrop-filter:blur(22px) saturate(180%);-webkit-backdrop-filter:blur(22px) saturate(180%);border-bottom:1px solid color-mix(in srgb,var(--line) 65%,transparent);animation:ldNavIn .55s cubic-bezier(.22,1,.36,1) both;}
.sf-landing .ld-nav:after{content:"";position:absolute;left:0;right:0;bottom:-1px;height:1px;background:linear-gradient(90deg,transparent 0%,var(--ld-electric) 32%,var(--ld-gold) 68%,transparent 100%);background-size:200% 100%;opacity:.45;animation:ldHorizonShift 10s ease infinite;}
.sf-landing .ld-nav .inner{display:flex;align-items:center;justify-content:space-between;gap:20px;height:68px;max-width:1160px;margin:0 auto;padding:0 32px;}
.sf-landing .ld-brand{display:flex;align-items:center;gap:10px;text-decoration:none;color:var(--ink);transition:opacity .2s ease;}
.sf-landing .ld-brand:hover{opacity:.88;text-decoration:none;}
.sf-landing .ld-brand img{width:38px;height:38px;border-radius:11px;object-fit:cover;box-shadow:0 3px 12px rgba(7,17,36,.16);transition:transform .28s cubic-bezier(.22,1,.36,1);}
.sf-landing .ld-brand:hover img{transform:scale(1.06) rotate(-3deg);}
.sf-landing .ld-brand-text{display:flex;flex-direction:column;line-height:1.05;}
.sf-landing .ld-brand b{font-family:"Plus Jakarta Sans",var(--font-display);font-size:20px;font-weight:800;letter-spacing:-.035em;}
.sf-landing .ld-brand small{font-size:10px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin-top:2px;}
.sf-landing .ld-links{display:flex;align-items:center;gap:26px;}
.sf-landing .ld-links a{position:relative;font-size:13px;font-weight:500;color:var(--muted);text-decoration:none;padding:6px 0;transition:color .2s ease;}
.sf-landing .ld-links a:after{content:"";position:absolute;left:0;right:0;bottom:0;height:1.5px;border-radius:99px;background:linear-gradient(90deg,var(--ld-electric),var(--ld-gold));transform:scaleX(0);transform-origin:center;transition:transform .24s cubic-bezier(.22,1,.36,1);}
.sf-landing .ld-links a:hover{color:var(--ink);text-decoration:none;}
.sf-landing .ld-links a:hover:after{transform:scaleX(1);}

/* ---------- Refined Buttons ---------- */
.sf-landing .ld-cta{display:inline-flex;align-items:center;gap:8px;background:var(--ld-electric,#1D4ED8);color:#fff;font-family:"Plus Jakarta Sans",var(--font-display);font-weight:600;font-size:13px;letter-spacing:-.01em;border-radius:999px;padding:11px 22px;text-decoration:none;border:1px solid transparent;box-shadow:0 6px 18px rgba(29,78,216,.2);transition:transform .2s cubic-bezier(.22,1,.36,1),box-shadow .2s ease,background-color .2s ease;}
.sf-landing .ld-cta svg{transition:transform .2s cubic-bezier(.22,1,.36,1);}
.sf-landing .ld-cta:hover{background:#1E40AF;transform:translateY(-2px);box-shadow:0 12px 26px rgba(29,78,216,.28);text-decoration:none;}
.sf-landing .ld-cta:hover svg{transform:translateX(4px);}
.sf-landing .ld-cta:active{transform:scale(0.98);}
.sf-landing .ld-cta.gold{background:#F59E0B;color:#0B0F19;font-weight:700;border-color:transparent;box-shadow:0 6px 18px rgba(245,158,11,.24);}
.sf-landing .ld-cta.gold:hover{background:#D97706;color:#0B0F19;box-shadow:0 12px 28px rgba(245,158,11,.34);}
.sf-landing .ld-cta.ghost{background:transparent;color:var(--ink);border:1px solid var(--line-strong,var(--line));box-shadow:none;}
.sf-landing .ld-cta.ghost:hover{background:var(--surface);border-color:var(--ld-electric);color:var(--ld-electric);box-shadow:0 8px 22px rgba(37,75,255,.08);}

/* ---------- Minimalist Hero ---------- */
.sf-landing .ld-hero{position:relative;background:var(--hero-grad);padding:92px 0 64px;overflow:hidden;}
.sf-landing .ld-hero:before{content:"";position:absolute;top:-200px;right:-160px;width:580px;height:580px;border-radius:50%;background:radial-gradient(circle,rgba(37,75,255,.11) 0%,rgba(37,75,255,0) 68%);pointer-events:none;animation:ldGlowDrift 12s ease-in-out infinite;}
.sf-landing .ld-hero:after{content:"";position:absolute;bottom:-220px;left:-160px;width:520px;height:520px;border-radius:50%;background:radial-gradient(circle,rgba(245,166,35,.10) 0%,rgba(245,166,35,0) 68%);pointer-events:none;animation:ldGlowDrift 14s ease-in-out infinite reverse;}
.sf-landing .ld-hero .ld-wrap{position:relative;z-index:1;}
.sf-landing .ld-hero-grid{display:grid;grid-template-columns:1.05fr .95fr;gap:56px;align-items:center;}
.sf-landing .ld-eyebrow{display:inline-flex;align-items:center;gap:8px;font-family:"Plus Jakarta Sans",var(--font-display);font-size:11px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:var(--accent-ink,#7A4E00);background:color-mix(in srgb,var(--accent-soft,#FFF4DC) 75%,transparent);border:1px solid rgba(245,166,35,.26);border-radius:999px;padding:6px 14px;margin-bottom:24px;animation:ldFadeUp .55s cubic-bezier(.22,1,.36,1) .04s both;}
.sf-landing h1{font-family:"Plus Jakarta Sans",var(--font-display);font-size:clamp(42px,5.4vw,68px);line-height:1.03;letter-spacing:-.045em;font-weight:800;color:var(--ink);margin:0 0 22px;animation:ldFadeUp .6s cubic-bezier(.22,1,.36,1) .1s both;}
.sf-landing h1 .grad{background:linear-gradient(105deg,var(--ld-electric) 0%,#17347A 52%,var(--ld-gold) 100%);background-size:180% 100%;-webkit-background-clip:text;background-clip:text;color:transparent;animation:ldHorizonShift 10s ease infinite;}
.sf-landing .ld-lead{font-size:17px;line-height:1.72;color:var(--muted);max-width:520px;margin:0 0 32px;animation:ldFadeUp .6s cubic-bezier(.22,1,.36,1) .18s both;}
.sf-landing .ld-actions{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:28px;animation:ldFadeUp .6s cubic-bezier(.22,1,.36,1) .24s both;}
.sf-landing .ld-formats{display:flex;flex-wrap:wrap;gap:14px;animation:ldFadeUp .6s cubic-bezier(.22,1,.36,1) .3s both;}
.sf-landing .ld-formats span{font-size:11.5px;font-weight:500;color:var(--soft,var(--muted));letter-spacing:.01em;transition:color .2s ease;}
.sf-landing .ld-formats span:hover{color:var(--ld-electric);}

/* ---------- Hero Mock Workspace ---------- */
.sf-landing .ld-mock{position:relative;background:var(--surface,#fff);border:1px solid var(--line,#E2E8F5);border-radius:24px;padding:24px;box-shadow:0 28px 70px rgba(7,17,36,.10),0 2px 6px rgba(7,17,36,.04);animation:ldFadeUp .7s cubic-bezier(.22,1,.36,1) .22s both,ldFloat 8s ease-in-out 1.2s infinite;overflow:hidden;}
.sf-landing .ld-mock:before{content:"";position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(90deg,var(--ld-electric),#7A92FF,var(--ld-gold),var(--ld-electric));background-size:220% 100%;animation:ldHorizonShift 7s linear infinite;}
.sf-landing .ld-mock-top{display:flex;align-items:center;justify-content:space-between;margin-bottom:16px;}
.sf-landing .ld-mock-top b{font-family:"Plus Jakarta Sans",var(--font-display);font-size:13.5px;font-weight:700;color:var(--ink);}
.sf-landing .ld-pill{font-size:10.5px;font-weight:600;color:var(--ok,#1B7A5A);background:var(--ok-soft,#E7F6EF);border-radius:999px;padding:4px 10px;}
.sf-landing .ld-wave{display:flex;align-items:center;gap:12px;background:var(--surface-2,#F7F9FF);border:1px solid var(--line,#E2E8F5);border-radius:14px;padding:11px 14px;margin-bottom:14px;}
.sf-landing .ld-wave .play{width:30px;height:30px;border-radius:50%;background:var(--ld-navy);color:#fff;display:inline-flex;align-items:center;justify-content:center;font-size:10px;flex-shrink:0;}
.sf-landing .ld-wave .bars{display:flex;align-items:center;gap:3px;height:30px;flex:1;}
.sf-landing .ld-wave .bars i{display:block;width:2.5px;border-radius:9px;background:var(--line-strong,#CBD6EC);transform-origin:center;animation:ldWavePulse 2s ease-in-out infinite;}
.sf-landing .ld-wave .bars i:nth-child(2n){animation-delay:.22s;}
.sf-landing .ld-wave .bars i:nth-child(3n){animation-delay:.45s;}
.sf-landing .ld-wave .bars i:nth-child(5n){animation-delay:.7s;}
.sf-landing .ld-wave .bars i.on{background:linear-gradient(180deg,var(--ld-gold-2),var(--ld-gold));}
.sf-landing .ld-wave .t{font-size:11px;font-weight:600;color:var(--muted);}
.sf-landing .ld-tabs{display:flex;gap:6px;margin-bottom:14px;flex-wrap:wrap;}
.sf-landing .ld-tabs span{font-size:11px;font-weight:600;padding:5px 12px;border-radius:999px;color:var(--muted);background:transparent;}
.sf-landing .ld-tabs span.on{background:var(--ld-navy);color:#fff;}
.sf-landing .ld-doc{background:var(--surface-2,#F7F9FF);border:1px solid var(--line,#E2E8F5);border-radius:14px;padding:16px 18px;font-size:12.5px;line-height:1.68;color:var(--ink);}
.sf-landing .ld-doc h4{font-family:"Plus Jakarta Sans",var(--font-display);font-size:14.5px;font-weight:700;margin:0 0 8px;color:var(--ink);}
.sf-landing .ld-doc ul{margin:6px 0 10px;padding-left:18px;}
.sf-landing .ld-doc li{margin-bottom:4px;}
.sf-landing .ld-doc .flag{font-size:11px;color:var(--warn,#946000);background:var(--warn-soft,#FFF4D9);border-radius:8px;padding:5px 10px;display:inline-block;margin-top:4px;}

/* ---------- Minimal Trust Strip ---------- */
.sf-landing .ld-badge-row{display:flex;flex-wrap:wrap;justify-content:space-between;gap:12px 24px;margin-top:52px;padding-top:24px;border-top:1px solid color-mix(in srgb,var(--line) 80%,transparent);animation:ldFadeUp .6s cubic-bezier(.22,1,.36,1) .36s both;}
.sf-landing .ld-badge-row span{font-size:12px;font-weight:500;color:var(--muted);transition:color .2s ease;}
.sf-landing .ld-badge-row span:hover{color:var(--ld-electric);}

/* ---------- Sections ---------- */
.sf-landing section,.sf-landing header{scroll-margin-top:84px;}
.sf-landing section{padding:96px 0;}
.sf-landing section.alt{background:var(--surface,#fff);border-top:1px solid color-mix(in srgb,var(--line) 75%,transparent);border-bottom:1px solid color-mix(in srgb,var(--line) 75%,transparent);}
.sf-landing .ld-sec-head{max-width:680px;margin-bottom:52px;}
.sf-landing .ld-sec-head .kicker{display:inline-flex;align-items:center;gap:9px;font-family:"Plus Jakarta Sans",var(--font-display);font-size:11px;font-weight:700;letter-spacing:.16em;text-transform:uppercase;color:var(--accent-ink,#7A4E00);margin-bottom:14px;}
.sf-landing .ld-sec-head .kicker:before{content:"";width:16px;height:2px;border-radius:99px;background:linear-gradient(90deg,var(--ld-electric),var(--ld-gold));}
.sf-landing h2{font-family:"Plus Jakarta Sans",var(--font-display);font-size:clamp(32px,3.8vw,48px);line-height:1.08;letter-spacing:-.04em;font-weight:800;color:var(--ink);margin:0 0 16px;}
.sf-landing h2 em{font-style:normal;color:var(--ld-electric);}
.sf-landing .ld-sec-head p{font-size:16px;line-height:1.72;color:var(--muted);margin:0;}

/* ---------- About / Values ---------- */
.sf-landing .ld-about-grid{display:grid;grid-template-columns:1fr 1fr;gap:56px;align-items:start;}
.sf-landing .ld-about-copy p{font-size:15px;line-height:1.8;color:var(--muted);margin:0 0 18px;}
.sf-landing .ld-about-copy strong{color:var(--ink);font-weight:700;}
.sf-landing .ld-values{display:grid;grid-template-columns:1fr 1fr;gap:16px;}
.sf-landing .ld-value{position:relative;background:var(--landing-bg);border:1px solid color-mix(in srgb,var(--line) 85%,transparent);border-radius:16px;padding:28px;transition:transform .24s cubic-bezier(.22,1,.36,1),box-shadow .24s ease,border-color .24s ease;}
.sf-landing .ld-value:hover{transform:translateY(-3px);background:var(--surface,#fff);box-shadow:0 16px 36px rgba(7,17,36,.06);border-color:color-mix(in srgb,var(--ld-electric) 32%,var(--line));}
.sf-landing .ld-value .ic{width:34px;height:34px;border-radius:10px;background:var(--blue-soft,#EDF1FF);color:var(--ld-electric);display:inline-flex;align-items:center;justify-content:center;margin-bottom:14px;}
.sf-landing .ld-value b{display:block;font-family:"Plus Jakarta Sans",var(--font-display);font-size:14.5px;font-weight:700;color:var(--ink);margin-bottom:6px;}
.sf-landing .ld-value span{font-size:12.5px;line-height:1.62;color:var(--muted);}

/* ---------- Features Grid ---------- */
.sf-landing .ld-features{display:grid;grid-template-columns:repeat(3,1fr);gap:20px;}
.sf-landing .ld-feature{position:relative;background:var(--surface,#fff);border:1px solid color-mix(in srgb,var(--line) 85%,transparent);border-radius:16px;padding:28px;transition:transform .24s cubic-bezier(.22,1,.36,1),box-shadow .24s ease,border-color .24s ease;}
.sf-landing .ld-feature:hover{transform:translateY(-4px);box-shadow:0 20px 44px rgba(7,17,36,.07);border-color:color-mix(in srgb,var(--ld-electric) 38%,var(--line));}
.sf-landing .ld-feature.gold:hover{border-color:rgba(229,150,16,.48);}
.sf-landing .ld-feature .ic{width:40px;height:40px;border-radius:12px;display:inline-flex;align-items:center;justify-content:center;background:var(--blue-soft,#EDF1FF);color:var(--ld-electric);margin-bottom:18px;transition:background .24s ease,color .24s ease,transform .24s ease;}
.sf-landing .ld-feature:hover .ic{background:var(--ld-electric);color:#fff;transform:scale(1.06);}
.sf-landing .ld-feature.gold .ic{background:var(--accent-soft,#FFF4DC);color:#B06E00;}
.sf-landing .ld-feature.gold:hover .ic{background:linear-gradient(135deg,#FFCA4B,#EE9F16);color:#1A1000;}
.sf-landing .ld-feature h3{font-family:"Plus Jakarta Sans",var(--font-display);font-size:16.5px;font-weight:700;letter-spacing:-.02em;color:var(--ink);margin:0 0 8px;}
.sf-landing .ld-feature p{font-size:13.5px;line-height:1.68;color:var(--muted);margin:0;}
.sf-landing .ld-feature .tagrow{display:flex;flex-wrap:wrap;gap:6px;margin-top:18px;}
.sf-landing .ld-feature .tagrow span{font-size:10.5px;font-weight:500;padding:3px 9px;border-radius:999px;background:var(--surface-2,#F7F9FF);color:var(--muted);}

/* ---------- Minimal Editorial Step Rail ---------- */
.sf-landing .ld-steps{position:relative;display:grid;grid-template-columns:repeat(4,1fr);gap:24px;align-items:stretch;}
.sf-landing .ld-steps:before{content:"";position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(90deg,var(--ld-electric,#1D4ED8),var(--ld-gold,#F59E0B),var(--line,#E2E8F0));opacity:.35;pointer-events:none;}
.sf-landing .ld-step{display:flex;flex-direction:column;padding:28px;border-radius:16px;background:var(--surface,#fff);border:1px solid var(--line,#E2E8F0);transition:border-color .22s ease,transform .22s cubic-bezier(.22,1,.36,1),box-shadow .22s ease;}
.sf-landing .ld-step:hover{border-color:var(--ld-electric,#1D4ED8);transform:translateY(-4px);box-shadow:0 16px 36px rgba(15,23,42,.08);}
.sf-landing .ld-step .n{font-family:"Plus Jakarta Sans",var(--font-display);font-size:26px;font-weight:800;letter-spacing:-.04em;color:var(--line-strong,#CBD5E1);display:block;margin-bottom:14px;transition:color .22s ease;}
.sf-landing .ld-step:hover .n{color:var(--ld-gold,#F59E0B);}
.sf-landing .ld-step h3{font-family:"Plus Jakarta Sans",var(--font-display);font-size:16px;font-weight:700;letter-spacing:-.02em;color:var(--ink);margin:0 0 8px;}
.sf-landing .ld-step p{font-size:13.5px;line-height:1.66;color:var(--muted);margin:0;}

/* ---------- CTA Band ---------- */
.sf-landing .ld-cta-band{background:linear-gradient(125deg,#061024 0%,#0E234A 52%,#193B80 100%);border-radius:26px;padding:56px 58px;display:flex;align-items:center;justify-content:space-between;gap:32px;color:#fff;position:relative;overflow:hidden;box-shadow:0 28px 64px rgba(7,17,36,.22);}
.sf-landing .ld-cta-band:before{content:"";position:absolute;left:-70px;bottom:-90px;width:280px;height:280px;border-radius:50%;background:radial-gradient(circle,rgba(37,75,255,.4),rgba(37,75,255,0) 70%);pointer-events:none;}
.sf-landing .ld-cta-band:after{content:"";position:absolute;right:-60px;top:-90px;width:320px;height:320px;border-radius:50%;background:radial-gradient(circle,rgba(245,166,35,.45),rgba(245,166,35,0) 68%);pointer-events:none;}
.sf-landing .ld-cta-band > *{position:relative;z-index:1;}
.sf-landing .ld-cta-band h2{color:#fff;margin:0 0 8px;font-size:clamp(26px,3.2vw,38px);}
.sf-landing .ld-cta-band p{color:rgba(255,255,255,.76);font-size:15px;line-height:1.68;margin:0;max-width:520px;}

/* ---------- Careers & Contact ---------- */
.sf-landing .ld-careers{display:grid;grid-template-columns:1.1fr .9fr;gap:24px;align-items:stretch;}
.sf-landing .ld-career-card{background:var(--surface,#fff);border:1px solid color-mix(in srgb,var(--line) 85%,transparent);border-radius:22px;padding:32px;transition:transform .22s ease,box-shadow .22s ease,border-color .22s ease;}
.sf-landing .ld-career-card:hover{transform:translateY(-2px);box-shadow:0 16px 38px rgba(7,17,36,.06);border-color:color-mix(in srgb,var(--ld-electric) 25%,var(--line));}
.sf-landing .ld-career-card h3{font-family:"Plus Jakarta Sans",var(--font-display);font-size:20px;font-weight:700;letter-spacing:-.02em;color:var(--ink);margin:0 0 10px;}
.sf-landing .ld-career-card p{font-size:13.5px;line-height:1.75;color:var(--muted);margin:0 0 12px;}
.sf-landing .ld-roles{display:flex;flex-wrap:wrap;gap:8px;margin:18px 0 8px;}
.sf-landing .ld-roles span{font-size:11.5px;font-weight:600;color:var(--ink);background:var(--surface-2,#F7F9FF);border:1px solid var(--line,#E2E8F5);border-radius:999px;padding:6px 13px;transition:border-color .2s ease,color .2s ease;}
.sf-landing .ld-roles span:hover{border-color:var(--ld-electric);color:var(--ld-electric);}
.sf-landing .ld-contact-list{display:grid;gap:14px;margin-top:16px;}
.sf-landing .ld-contact-item{display:flex;align-items:center;gap:14px;background:var(--surface,#fff);border:1px solid color-mix(in srgb,var(--line) 85%,transparent);border-radius:16px;padding:18px 20px;transition:transform .22s ease,box-shadow .22s ease,border-color .22s ease;}
.sf-landing .ld-contact-item:hover{transform:translateY(-2px);box-shadow:0 12px 28px rgba(7,17,36,.06);border-color:var(--ld-electric);}
.sf-landing .ld-contact-item .ic{width:38px;height:38px;border-radius:11px;background:var(--accent-soft,#FFF4DC);color:#B06E00;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;}
.sf-landing .ld-contact-item b{display:block;font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--soft);margin-bottom:3px;}
.sf-landing .ld-contact-item a,.sf-landing .ld-contact-item span{font-size:13.5px;font-weight:600;color:var(--ink);text-decoration:none;line-height:1.48;}
.sf-landing .ld-contact-item a:hover{color:var(--ld-electric);text-decoration:underline;}

/* ---------- Minimal Hairline FAQ ---------- */
.sf-landing .ld-faq{display:grid;gap:0;max-width:820px;border-top:1px solid var(--line,#E2E8F5);}
.sf-landing .ld-faq details{background:transparent;border:none;border-bottom:1px solid var(--line,#E2E8F5);border-radius:0;padding:22px 4px;transition:border-color .2s ease;}
.sf-landing .ld-faq details:hover{border-bottom-color:var(--ld-electric);}
.sf-landing .ld-faq summary{cursor:pointer;font-family:"Plus Jakarta Sans",var(--font-display);font-weight:600;font-size:15.5px;color:var(--ink);list-style:none;display:flex;justify-content:space-between;align-items:center;gap:16px;transition:color .2s ease;}
.sf-landing .ld-faq summary:hover{color:var(--ld-electric);}
.sf-landing .ld-faq summary::-webkit-details-marker{display:none;}
.sf-landing .ld-faq summary:after{content:"+";color:var(--ld-gold);font-weight:500;font-size:22px;line-height:1;transition:transform .24s ease;}
.sf-landing .ld-faq details[open] summary:after{content:"–";transform:rotate(180deg);}
.sf-landing .ld-faq p{font-size:14px;line-height:1.72;color:var(--muted);margin:12px 0 0;max-width:740px;}

/* ---------- Footer ---------- */
.sf-landing .ld-footer{position:relative;background:#071124;color:rgba(255,255,255,.72);padding:60px 0 28px;margin-top:12px;}
.sf-landing .ld-footer:before{content:"";position:absolute;top:0;left:0;right:0;height:1px;background:linear-gradient(90deg,transparent 0%,var(--ld-electric) 32%,var(--ld-gold) 68%,transparent 100%);opacity:.7;}
.sf-landing .ld-footer .inner{max-width:1160px;margin:0 auto;padding:0 32px;display:grid;grid-template-columns:1.3fr .7fr .7fr;gap:40px;}
.sf-landing .ld-footer b.brand{display:flex;align-items:center;gap:10px;color:#fff;font-family:"Plus Jakarta Sans",var(--font-display);font-size:20px;font-weight:800;margin-bottom:12px;}
.sf-landing .ld-footer b.brand img{width:34px;height:34px;border-radius:10px;object-fit:cover;}
.sf-landing .ld-footer p{font-size:12.5px;line-height:1.72;margin:0;max-width:360px;}
.sf-landing .ld-footer h5{color:#fff;font-family:"Plus Jakarta Sans",var(--font-display);font-size:11px;letter-spacing:.14em;text-transform:uppercase;margin:0 0 12px;}
.sf-landing .ld-footer a{display:block;color:rgba(255,255,255,.7);font-size:13px;margin-bottom:8px;text-decoration:none;transition:color .2s ease,transform .2s ease;}
.sf-landing .ld-footer a:hover{color:var(--ld-gold-2);transform:translateX(2px);}
.sf-landing .ld-copy{max-width:1160px;margin:36px auto 0;padding:18px 32px 0;border-top:1px solid rgba(255,255,255,.08);font-size:11.5px;color:rgba(255,255,255,.46);display:flex;justify-content:space-between;gap:14px;flex-wrap:wrap;}
@media(max-width:980px){.sf-landing .ld-hero-grid,.sf-landing .ld-about-grid,.sf-landing .ld-careers{grid-template-columns:1fr;}.sf-landing .ld-features{grid-template-columns:1fr 1fr;}.sf-landing .ld-steps{grid-template-columns:1fr 1fr;}.sf-landing .ld-links{display:none;}.sf-landing .ld-footer .inner{grid-template-columns:1fr 1fr;}}
@media(max-width:620px){.sf-landing .ld-features,.sf-landing .ld-steps,.sf-landing .ld-values,.sf-landing .ld-footer .inner{grid-template-columns:1fr;}.sf-landing .ld-hero{padding:54px 0 42px;}.sf-landing section{padding:64px 0;}.sf-landing .ld-cta-band{flex-direction:column;align-items:flex-start;padding:34px 28px;}}
@media(max-width:1100px){.sf-steps{grid-template-columns:1fr 1fr;}}
@media(max-width:900px){.empty-grid{grid-template-columns:1fr;}}
@media(max-width:768px){.ws-title{font-size:20px;}.empty-title{font-size:21px;}.block-container{padding-left:1.1rem!important;padding-right:1.1rem!important;}.st-key-topbar{margin:-1.1rem -1.1rem 1rem;padding:.5rem 1.1rem;}}
@media(prefers-reduced-motion:reduce){*{animation-duration:.01ms!important;animation-iteration-count:1!important;transition:none!important;}}
"""


def inject_css() -> None:
    """Inject the base design system (light tokens by default)."""
    st.markdown(f"<style>{BASE_CSS}</style>", unsafe_allow_html=True)


def apply_theme(theme: str = "light", landing: bool = False) -> None:
    """Override CSS tokens for the active light/dark theme and landing mode."""
    palette = PALETTES.get(theme if theme in PALETTES else "light", LIGHT)
    light = theme != "dark"
    vars_css = ";".join(f"--{k}:{v}" for k, v in palette.items())
    landing_tokens = ";".join(f"{var}:{palette[key]}" for var, key in LANDING_TOKENS.items())
    extra = f":root,html,body,.stApp{{{vars_css};{landing_tokens};}}"
    extra += f".stApp{{background:{palette['bg']}!important;color:{palette['ink']}!important;}}"
    extra += f"body{{background:{palette['bg']}!important;}}"
    if landing:
        st.markdown(
            '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&display=swap">',
            unsafe_allow_html=True,
        )
        # Smooth scrolling across ALL Streamlit scroll containers + comfortable navbar offset
        extra += (
            "html,body,.stApp,[data-testid='stAppViewContainer'],[data-testid='stMain'],section.main{"
            "scroll-behavior:smooth!important;}"
            ".sf-landing section,.sf-landing header{scroll-margin-top:86px;}"
            ".stApp,body,.sf-landing,.sf-landing section,.sf-landing header,.sf-landing footer,"
            ".sf-landing .ld-nav,.sf-landing p,.sf-landing h1,.sf-landing h2,.sf-landing h3{"
            "transition:background-color .3s cubic-bezier(.22,1,.36,1),border-color .3s cubic-bezier(.22,1,.36,1),color .25s ease;}"
        )
        if light:
            extra += (
                ":root,html,body,.stApp{--bg:#F8FAFC;--landing-bg:#F8FAFC;--surface:#FFFFFF;--surface-2:#F1F5F9;"
                "--ink:#0F172A;--muted:#475569;--soft:#64748B;--line:#E2E8F0;--line-strong:#CBD5E1;"
                "--ld-electric:#1D4ED8;--ld-gold:#F59E0B;--ld-accent:#F59E0B;}"
                ".stApp,body{background:#F8FAFC!important;color:#0F172A!important;}"
                ".sf-landing .ld-nav{background:rgba(248,250,252,.84)!important;border-bottom:1px solid #E2E8F0!important;}"
                ".sf-landing .ld-value,.sf-landing .ld-feature,.sf-landing .ld-step,.sf-landing .ld-career-card,"
                ".sf-landing .ld-contact-item,.sf-landing .ld-mock{background:#FFFFFF;border:1px solid #E2E8F0;}"
                ".st-key-landing_theme button{background:#FFFFFF!important;border:1px solid #CBD5E1!important;color:#0F172A!important;}"
                ".st-key-landing_theme button span,.st-key-landing_theme button svg{color:#0F172A!important;fill:#0F172A!important;}"
                "[data-baseweb='tooltip'],[data-baseweb='tooltip'] div,[role='tooltip'],[data-testid='stTooltipContent'],"
                "[data-testid='stTooltipContent'] p,[data-testid='stTooltipContent'] span{"
                "background:#0F172A!important;color:#F8FAFC!important;border-radius:8px!important;}"
                ".sf-landing p{max-width:65ch;}"
            )
        else:
            extra += (
                ":root,html,body,.stApp{--bg:#0B0F19;--landing-bg:#0B0F19;--surface:#111827;--surface-2:#172033;"
                "--ink:#F8FAFC;--muted:#94A3B8;--soft:#64748B;--line:rgba(255,255,255,0.08);"
                "--line-strong:rgba(255,255,255,0.16);--ld-electric:#3B82F6;--ld-gold:#FBBF24;--ld-accent:#FBBF24;}"
                ".stApp,body{background:#0B0F19!important;color:#F8FAFC!important;}"
                ".sf-landing{--ld-electric:#3B82F6;--ld-gold:#FBBF24;--ld-gold-2:#FDE68A;color:#F8FAFC!important;}"
                ".sf-landing h1,.sf-landing h2,.sf-landing h3,.sf-landing h4,.sf-landing b,.sf-landing strong,"
                ".sf-landing summary,.sf-landing .ld-contact-item a,.sf-landing .ld-contact-item span{"
                "color:#F8FAFC;}"
                ".sf-landing p,.sf-landing .ld-lead,.sf-landing .ld-sec-head p,.sf-landing .ld-value span,"
                ".sf-landing .ld-feature p,.sf-landing .ld-step p,.sf-landing .ld-faq p,"
                ".sf-landing .ld-brand small,.sf-landing .ld-links a,.sf-landing .ld-badge-row span{"
                "color:#94A3B8;}"
                ".sf-landing .ld-nav{background:rgba(11,15,25,.86)!important;"
                "border-bottom:1px solid rgba(255,255,255,.08)!important;}"
                ".sf-landing .ld-value,.sf-landing .ld-feature,.sf-landing .ld-step,.sf-landing .ld-career-card,"
                ".sf-landing .ld-contact-item,.sf-landing .ld-mock{background:#111827;"
                "border:1px solid rgba(255,255,255,.08);}"
                ".sf-landing .ld-doc,.sf-landing .ld-wave{background:#172033;border-color:rgba(255,255,255,.08);color:#F8FAFC;}"
                ".sf-landing .ld-doc li,.sf-landing .ld-doc strong{color:#E2E8F0;}"
                ".sf-landing .ld-feature .tagrow span,.sf-landing .ld-roles span{"
                "background:#172033;border-color:rgba(255,255,255,.1);color:#CBD5E1;}"
                ".sf-landing #home{--sec-accent:#60A5FA;--sec-hl-1:rgba(59,130,246,.30);--sec-hl-2:rgba(96,165,250,.14);--sec-line:rgba(96,165,250,.46);--sec-soft:rgba(59,130,246,.16);}"
                ".sf-landing #what-is-sifra{--sec-accent:#2DD4BF;--sec-hl-1:rgba(45,212,191,.28);--sec-hl-2:rgba(94,234,212,.12);--sec-line:rgba(45,212,191,.46);--sec-soft:rgba(45,212,191,.15);}"
                ".sf-landing #features{--sec-accent:#A78BFA;--sec-hl-1:rgba(167,139,250,.28);--sec-hl-2:rgba(196,181,253,.13);--sec-line:rgba(167,139,250,.46);--sec-soft:rgba(167,139,250,.15);}"
                ".sf-landing #how-it-works{--sec-accent:#FBBF24;--sec-hl-1:rgba(251,191,36,.30);--sec-hl-2:rgba(253,230,138,.13);--sec-line:rgba(251,191,36,.48);--sec-soft:rgba(251,191,36,.15);}"
                ".sf-landing #about{--sec-accent:#34D399;--sec-hl-1:rgba(52,211,153,.28);--sec-hl-2:rgba(110,231,183,.12);--sec-line:rgba(52,211,153,.46);--sec-soft:rgba(52,211,153,.15);}"
                ".sf-landing #careers{--sec-accent:#FB7185;--sec-hl-1:rgba(251,113,133,.28);--sec-hl-2:rgba(253,164,175,.12);--sec-line:rgba(251,113,133,.46);--sec-soft:rgba(251,113,133,.15);}"
                ".sf-landing #contact{--sec-accent:#38BDF8;--sec-hl-1:rgba(56,189,248,.28);--sec-hl-2:rgba(125,211,252,.13);--sec-line:rgba(56,189,248,.46);--sec-soft:rgba(56,189,248,.15);}"
                ".sf-landing #faq{--sec-accent:#E879F9;--sec-hl-1:rgba(232,121,249,.26);--sec-hl-2:rgba(240,171,252,.12);--sec-line:rgba(232,121,249,.45);--sec-soft:rgba(232,121,249,.14);}"
                ".sf-landing #start{--sec-accent:#FDE68A;--sec-hl-1:rgba(251,191,36,.32);--sec-hl-2:rgba(253,230,138,.15);--sec-line:rgba(253,230,138,.52);--sec-soft:rgba(251,191,36,.18);}"
                ".sf-landing h1 .grad{background:linear-gradient(105deg,#60A5FA 0%,#F8FAFC 50%,#FBBF24 100%);"
                "-webkit-background-clip:text;background-clip:text;color:transparent;}"
                ".sf-landing .kw{color:#E2E8F0;}"
                ".sf-landing .kw:hover{color:var(--sec-accent);}"
                ".sf-landing .kw.gold{color:#E2E8F0;background-image:linear-gradient(120deg,rgba(251,191,36,.32) 0%,rgba(251,191,36,.14) 100%);}"
                ".sf-landing .kw.gold:hover{color:#FDE68A;box-shadow:0 2px 12px -2px rgba(251,191,36,.30);}"
                ".sf-landing .ld-cta{background:#3B82F6;color:#fff;box-shadow:0 6px 20px rgba(59,130,246,.32);}"
                ".sf-landing .ld-cta:hover{background:#2563EB;box-shadow:0 10px 28px rgba(59,130,246,.45);}"
                ".sf-landing .ld-cta.ghost{background:rgba(255,255,255,.04);color:#F8FAFC;"
                "border-color:rgba(255,255,255,.18);}"
                ".sf-landing .ld-cta.ghost:hover{background:rgba(59,130,246,.16);border-color:#3B82F6;color:#fff;}"
                ".sf-landing .ld-cta.gold{background:#FBBF24;color:#0B0F19;font-weight:700;"
                "box-shadow:0 6px 20px rgba(251,191,36,.28);}"
                ".sf-landing .ld-cta.gold:hover{background:#F59E0B;color:#0B0F19;}"
                ".sf-landing .ld-wave .play,.sf-landing .ld-tabs span.on{background:#3B82F6;color:#fff;}"
                ".sf-landing .ld-feature .ic,.sf-landing .ld-value .ic{color:#60A5FA;background:rgba(59,130,246,.14);}"
                ".sf-landing .ld-feature.gold .ic,.sf-landing .ld-contact-item .ic{color:#FBBF24;background:rgba(251,191,36,.14);}"
                ".sf-landing .ld-feature:hover .ic{background:#3B82F6;color:#fff;}"
                ".sf-landing .ld-mock{box-shadow:0 32px 80px rgba(0,0,0,.55),0 0 0 1px rgba(255,255,255,.06) inset;}"
                ".sf-landing .ld-step .n{color:#334155;}"
                ".sf-landing .ld-step:hover .n{color:#FBBF24;}"
                ".sf-landing .ld-eyebrow{color:#FBBF24;background:rgba(251,191,36,.12);border-color:rgba(251,191,36,.28);}"
                ".sf-landing .ld-footer{background:#070A12;}"
                ".st-key-landing_theme button{background:#111827!important;border:1px solid rgba(255,255,255,.18)!important;color:#FBBF24!important;}"
                ".st-key-landing_theme button span,.st-key-landing_theme button svg{color:#FBBF24!important;fill:#FBBF24!important;}"
                "[data-baseweb='tooltip'],[data-baseweb='tooltip'] div,[role='tooltip'],[data-testid='stTooltipContent'],"
                "[data-testid='stTooltipContent'] p,[data-testid='stTooltipContent'] span{"
                "background:#F8FAFC!important;color:#0B0F19!important;border-radius:8px!important;}"
                ".sf-landing p{max-width:65ch;}"
            )
        extra += (
            ".sf-landing .ld-value,.sf-landing .ld-feature,.sf-landing .ld-step,"
            ".sf-landing .ld-career-card,.sf-landing .ld-contact-item{"
            "transition:background-color .3s ease,border-color .3s ease,transform .28s cubic-bezier(.22,1,.36,1),box-shadow .28s ease;}"
            ".sf-landing .ld-cta,.sf-landing .ld-links a{"
            "transition:background-color .25s ease,color .25s ease,transform .24s cubic-bezier(.22,1,.36,1),box-shadow .24s ease;}"
            ".st-key-landing_theme button{transition:transform .28s cubic-bezier(.22,1,.36,1),background-color .28s ease,border-color .28s ease!important;}"
            ".st-key-landing_theme button:hover{transform:rotate(18deg) scale(1.08)!important;border-color:var(--ld-electric)!important;}"
            ".st-key-landing_theme button:active{transform:scale(0.94)!important;}"
        )
    # Landing theme toggle position (top-right inside navbar — keep theme colors set above)
    if landing:
        extra += ".st-key-landing_theme{position:fixed;top:15px;right:20px;z-index:80;width:auto!important;}"
        extra += ".st-key-landing_theme button{width:38px!important;height:38px!important;min-height:38px!important;padding:0!important;border-radius:50%!important;justify-content:center!important;box-shadow:var(--shadow);}"
        extra += ".sf-landing .ld-nav .inner{padding-right:70px;}"
    st.markdown(f"<style>{extra}</style>", unsafe_allow_html=True)


@lru_cache(maxsize=1)
def _logo_data_uri() -> str:
    base = Path(__file__).resolve().parent.parent
    for candidate in (base / "Logo.jpg", base / "assets" / "logo.png"):
        if candidate.exists():
            mime = "image/png" if candidate.suffix.lower() == ".png" else "image/jpeg"
            encoded = base64.b64encode(candidate.read_bytes()).decode("ascii")
            return f"data:{mime};base64,{encoded}"
    return ""


# ---------------------------------------------------------------- components
def header(status_label: str, tone: str = "idle", date_label: str = "",
           section_label: str = "Learning workspace") -> str:
    """Simple page title (kept for backwards compatibility)."""
    return h(f"""<div class="sf-header"><div class="crumbs"><span class="root">Sifra</span>
      <span class="sep">/</span><b>{esc(section_label)}</b></div>
      <div class="hdr-right"><span class="hdr-date">{esc(date_label)}</span>
      <div class="sf-pill {esc(tone)}" role="status"><b></b>{esc(status_label)}</div></div></div>""")


def sidebar_brand(version: str = "") -> str:
    """Sidebar brand block. The version argument is ignored: Sifra shows no version markers."""
    return h(f"""<div class="sf-brand-card"><img class="sf-brand-logo" src="{_logo_data_uri()}" alt="Sifra">
      <div style="min-width:0;flex:1"><div class="sf-brand-name">Sifra</div>
      <div class="sf-brand-sub">AI Teaching Workspace</div></div></div>""")


def sidebar_footer(version: str = "") -> str:
    """Pinned sidebar tagline. No version/build markers are shown anywhere."""
    return h(f"""<div class="sf-side-foot">
      <div class="tagline">Prepared with care.<br>Decided by you.</div>
      <div class="row"><span>Teacher-led AI workspace</span><span class="u">Sifra</span></div></div>""")


PHASES = [
    ("source", "Source & extraction", "Add text, a link, a PDF, or a voice recording.",
     "Extracting and cleaning the source text.", "Source text is ready."),
    ("edit", "Teacher edit & approval", "Review or edit the source text.",
     "Review or edit the extracted text, then save and approve it.",
     "Source approved by the teacher."),
    ("generate", "On-demand generation", "Choose only the learning material you need.",
     "Choose and generate only the material you need.",
     "Selected learning material is ready."),
    ("review", "Review & export", "Approve the material before exporting.",
     "Review the material, then approve it for export.", "Reviewed and approved by the teacher."),
]

STEP_SHORT = [
    ("source", "Source", "Add or upload"),
    ("edit", "Review", "Approve source"),
    ("generate", "Generate", "Pick outputs"),
    ("review", "Export", "Approve & share"),
]


def phase_state(key: str, stage: str, approved: bool, failed: str | None) -> str:
    if stage in ("empty", ""):
        return "pending"
    if stage == "error" and failed:
        order = {"source": 0, "extract": 0, "verify": 0, "transcribe": 0,
                 "edit": 1, "generate": 2, "compose": 2, "review": 3}
        fi = order.get(failed, 0)
        ki = {"source": 0, "edit": 1, "generate": 2, "review": 3}[key]
        return "error" if ki == fi else ("complete" if ki < fi else "pending")
    if key == "source":
        return "complete" if stage in ("review_source", "source_ready", "generating", "ready") else "pending"
    if key == "edit":
        if stage == "review_source":
            return "active"
        if stage in ("source_ready", "generating", "ready"):
            return "complete"
        return "pending"
    if key == "generate":
        if stage in ("source_ready", "generating"):
            return "active"
        if stage == "ready":
            return "complete"
        return "pending"
    if key == "review":
        if stage == "ready":
            return "complete" if approved else "active"
        return "pending"
    return "pending"


def pipeline(stage: str, approved: bool, failed: str | None) -> str:
    working = stage in ("generating", "verifying", "transcribing", "composing")
    if stage == "ready" and approved:
        pill, cls = "Review complete", "ok"
    elif stage == "ready":
        pill, cls = "Awaiting review", "warn"
    elif stage == "error":
        pill, cls = "Paused", "err"
    elif working:
        pill, cls = "In progress", "warn"
    elif stage == "review_source":
        pill, cls = "Source ready for edit", "warn"
    elif stage == "source_ready":
        pill, cls = "Source approved", ""
    else:
        pill, cls = "Not started", ""
    steps = []
    for i, (key, label, waiting, working_t, done) in enumerate(PHASES, 1):
        s = phase_state(key, stage, approved, failed)
        desc = {"complete": done, "active": working_t, "error": "This phase needs another attempt."}.get(s, waiting)
        mark = icon("check", 10) if s == "complete" else (icon("alert", 10) if s == "error" else str(i))
        steps.append(f'<div class="pl-step {s}"><div class="pl-dot"><span>{mark}</span></div>'
                     f'<div><div class="pl-label">{label}</div><div class="pl-desc">{desc}</div></div></div>')
    return h(f"""<div class="pl-head"><div><div class="eyebrow">Preparation journey</div>
      <div class="pl-title">From source to learning</div></div><span class="chip {cls}">{pill}</span></div>
      {''.join(steps)}""")


def pipeline_horizontal(stage: str, approved: bool, failed: str | None) -> str:
    """Horizontal 4-step progress tracker: Source -> Review -> Generate -> Export."""
    out = []
    for i, (key, label, hint) in enumerate(STEP_SHORT, 1):
        state = phase_state(key, stage, approved, failed)
        if state == "complete":
            num = icon("check", 12)
        elif state == "error":
            num = "!"
        else:
            num = str(i)
        out.append(
            f'<div class="sf-step {state}"><span class="num">{num}</span>'
            f'<span style="min-width:0"><span class="lbl">{label}</span><br>'
            f'<span class="sb">{hint}</span></span></div>'
        )
    return f'<div class="sf-steps" role="list" aria-label="Source workspace progress">{"".join(out)}</div>'


def approach() -> str:
    tags = "".join(f'<span class="tag">{t}</span>' for t in ("Source-faithful", "Teacher-led", "Clarity first"))
    return h(f"""<div class="approach"><div class="head">{icon("sparkles", 13)} Sifra's approach</div>
      <p>Sifra stays close to the source, flags uncertainty, and leaves every editorial choice in the
      teacher's hands. Nothing is exported until it carries your approval.</p>
      <div class="tags">{tags}</div></div>""")


def persona() -> str:
    """Backward-compatible alias for the compact approach note."""
    return approach()


def empty_state(has_file: bool, error: str | None) -> str:
    if error:
        return h(f"""<div class="empty err"><div class="empty-card">
          <div class="empty-head"><span class="eyebrow">Preparation paused</span>
          <span class="chip err">{icon("alert", 11)} Needs attention</span></div>
          <div class="empty-title">That source needs another look.</div>
          <p class="empty-lead">{esc(error)}</p>
          <div class="empty-foot">{icon("arrow-right", 12)}
          {'Check the message in the source panel and try again.' if has_file else 'Add a source in the left panel to begin again.'}</div>
          </div></div>""")
    rows = "".join(
        f'<div class="empty-item"><div class="ic">{icon(m.icon, 14)}</div>'
        f'<div><div class="rt">{m.label}</div><div class="rd">{m.description}</div></div>'
        f'<span class="n">0{i}</span></div>'
        for i, m in enumerate(TAB_META.values(), 1))
    return h(f"""<div class="empty"><div class="empty-card">
      <div class="empty-head"><span class="eyebrow">Your document workspace</span>
      <span class="chip">{len(TABS)} outputs</span></div>
      <div class="empty-title">Four views, one source.</div>
      <p class="empty-lead">Add text, a web link, a PDF, or a voice transcript. Review the source, then generate only the material you need - one output per button, with nothing exported until you approve it.</p>
      <div class="empty-grid">{rows}</div>
      <div class="empty-foot">{icon("upload", 12)}
      {'Source ready - choose a generate button in the source panel' if has_file else 'Waiting for a source in the left panel'}</div>
      </div></div>""")


def processing_state(stage: str, elapsed: float, done: set[str], from_cache: bool = False, detail: str = "") -> str:
    titles = {
        "verifying": ("Phase 01 - Verification", "Reading your <em>source in.</em>",
                      "Sifra is checking the source before anything begins."),
        "transcribing": ("Phase 02 - Transcription", "Listening for <em>every idea.</em>",
                         "Sifra is moving through the recording carefully, preserving the lecture's natural language and flagging anything uncertain."),
        "composing": ("Phase 03 - Composition", "Shaping your <em>learning material.</em>",
                      "The transcript is ready. Notes, summary, flashcards, and quizzes are being prepared in parallel."),
        "generating": ("Phase 03 - Generation", "Shaping your <em>selected material.</em>",
                       "Sifra is generating only the view you requested from your approved source text."),
    }
    eb, title, lead = titles.get(stage, titles["transcribing"])
    chips = ""
    if stage == "composing":
        chips = '<div class="secs">' + "".join(
            f'<span class="chip {"ok" if s in done else "warn"}">'
            f'{icon("check", 11) if s in done else icon("clock", 11)} {TAB_META[s].short}</span>'
            for s in TABS) + "</div>"
    m, s = divmod(int(elapsed), 60)
    return h(f"""<div class="proc"><div class="spin"></div><div class="eyebrow" style="margin-top:.9rem">{eb}</div>
      <h2>{title}</h2><p class="lead">{lead}</p>{chips}
      <div class="skel"><div class="sk t"></div><div class="sk" style="width:100%"></div><div class="sk" style="width:93%"></div>
      <div class="sk" style="width:97%"></div><div class="sk" style="width:65%"></div>
      <div style="border-top:1px solid var(--line);margin-top:.8rem;padding-top:.4rem">
      <div class="sk" style="width:88%"></div><div class="sk" style="width:76%"></div><div class="sk" style="width:62%"></div></div></div>
      <div class="timer">Elapsed {m}:{s:02d} - {esc(detail) if detail else "longer recordings take a little more time"}</div></div>""")


def footer(version: str = "") -> str:
    """Footer without version markers."""
    return h(f"""<div class="sf-footer"><div><b>Sifra</b> - AI Teaching Workspace</div>
      <div>A considered workspace for the classroom.</div></div>""")


def waveform_figure(peaks: np.ndarray, progress: float) -> go.Figure:
    n = len(peaks)
    played = int(round(progress * n))
    colours = [WAVEFORM_PLAYED if i < played else WAVEFORM_REMAINING for i in range(n)]
    fig = go.Figure()
    for sign in (1, -1):
        fig.add_bar(x=np.arange(n), y=sign * peaks, marker_color=colours, hoverinfo="skip", marker_line_width=0)
    fig.update_layout(
        height=68, margin=dict(l=0, r=0, t=0, b=0), showlegend=False, bargap=0.28, barmode="overlay",
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", dragmode=False,
        xaxis=dict(visible=False, fixedrange=True), yaxis=dict(visible=False, fixedrange=True, range=[-1.05, 1.05]),
    )
    return fig

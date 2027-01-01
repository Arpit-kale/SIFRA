"""Browser voice helpers and the live slash-command menu for the Sifra chat input.

- Voice input: a tiny custom Streamlit component using the browser Web Speech API.
- Text-to-speech: a lightweight "Read aloud" button using window.speechSynthesis.
- Slash menu: a zero-height script that turns a single ``/`` in the chat box into a
  clickable/keyboard command palette listing everything the assistant can do.
All helpers degrade gracefully when browser speech APIs are unavailable.
"""
from __future__ import annotations

import html as _html
import json
import os
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

_COMPONENT_DIR = Path(__file__).resolve().parent / "components" / "voice_input"


def _voice_component():
    try:
        return components.declare_component("sifra_voice_input", path=str(_COMPONENT_DIR))
    except Exception:
        return None


def voice_input(theme: str = "light", key: str = "sifra_voice_input") -> str:
    """Render the mic button; returns the recognized sentence (or empty/None)."""
    comp = _voice_component()
    if comp is None:
        return ""
    return comp(key=key, theme=theme, default="") or ""


def speak_button(text: str, height: int = 34, label: str = "Read aloud") -> None:
    """Render a button that reads the message aloud with the browser's speech synthesis."""
    payload = _html.escape(str(text or "")[:6000])
    if not payload.strip():
        return
    safe_label = _html.escape(label)
    html = f"""
    <div style="font-family:'Segoe UI',system-ui,sans-serif">
      <button id="spk" type="button" style="display:inline-flex;align-items:center;gap:6px;height:30px;
        padding:0 11px;border-radius:999px;border:1px solid rgba(140,150,175,.35);background:transparent;
        color:inherit;font-size:11px;font-weight:600;cursor:pointer">🔊 {safe_label}</button>
      <script>
        (function() {{
          const btn = document.getElementById("spk");
          const text = {json.dumps(str(text or "")[:6000])};
          let speaking = false;
          if (!("speechSynthesis" in window)) {{ btn.style.display = "none"; return; }}
          btn.addEventListener("click", function() {{
            if (speaking) {{ window.speechSynthesis.cancel(); speaking = false; btn.textContent = "🔊 {safe_label}"; return; }}
            const u = new SpeechSynthesisUtterance(text);
            u.lang = "en-IN"; u.rate = 1.0; u.pitch = 1.0;
            u.onend = function() {{ speaking = false; btn.textContent = "🔊 {safe_label}"; }};
            u.onerror = function() {{ speaking = false; btn.textContent = "🔊 {safe_label}"; }};
            speaking = true; btn.textContent = "⏹ Stop";
            window.speechSynthesis.cancel(); window.speechSynthesis.speak(u);
          }});
        }})();
      </script>
    </div>"""
    components.html(html, height=height)


SLASH_MENU_JS = r"""
<script>
(function () {
  try {
    var doc = window.parent.document;
    var win = window.parent;
    var COMMANDS = __COMMANDS__;
    win.__sifraSlashCommands = COMMANDS;
    win.__sifraSlashRefresh = function () { update(); };
    if (win.__sifraSlashInit) { return; }
    win.__sifraSlashInit = true;

    var menu = null;
    var activeIndex = 0;
    var currentItems = [];

    function getInput() {
      return doc.querySelector('[data-testid="stChatInput"] textarea')
          || doc.querySelector('textarea[data-testid="stChatInputTextArea"]')
          || doc.querySelector('textarea[aria-label*="Ask anything"]');
    }
    function ensureMenu() {
      if (menu && doc.body.contains(menu)) return menu;
      menu = doc.createElement('div');
      menu.id = 'sifra-slash-menu';
      menu.setAttribute('role', 'listbox');
      menu.style.cssText = [
        'position:fixed', 'z-index:999999', 'display:none', 'max-height:340px', 'overflow-y:auto',
        'background:var(--surface,#ffffff)', 'color:var(--ink,#0B1B3A)',
        'border:1px solid var(--line,#E2E8F5)', 'border-radius:16px',
        'box-shadow:0 18px 45px rgba(15,35,80,.22)', 'padding:8px', 'min-width:300px',
        'font-family:Inter,Segoe UI,system-ui,sans-serif'
      ].join(';');
      doc.body.appendChild(menu);
      return menu;
    }
    function hide() {
      if (menu) menu.style.display = 'none';
      activeIndex = 0;
      currentItems = [];
    }
    function setNativeValue(el, value) {
      var desc = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');
      if (desc && desc.set) desc.set.call(el, value); else el.value = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
    }
    function pick(el, item) {
      setNativeValue(el, item.cmd + ' ');
      hide();
      el.focus();
      try { el.setSelectionRange(el.value.length, el.value.length); } catch (e) {}
    }
    function render(el, items, query) {
      var m = ensureMenu();
      currentItems = items;
      activeIndex = 0;
      var rect = el.getBoundingClientRect();
      var width = Math.max(300, Math.min(520, Math.max(rect.width, 340)));
      m.style.width = width + 'px';
      m.style.left = Math.max(12, Math.min(rect.left, win.innerWidth - width - 12)) + 'px';
      m.style.display = 'block';
      var estimated = Math.min(340, 52 + items.length * 48 + 30);
      var top = Math.max(12, rect.top - estimated - 10);
      m.style.top = top + 'px';
      m.innerHTML = '';
      var head = doc.createElement('div');
      head.style.cssText = 'font-size:10px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--soft,#8492AF);padding:6px 10px 6px';
      head.textContent = 'Sifra assistant commands' + (query ? ' - "' + query + '"' : '');
      m.appendChild(head);
      items.forEach(function (item, idx) {
        var row = doc.createElement('div');
        row.setAttribute('role', 'option');
        row.style.cssText = 'display:flex;gap:10px;align-items:flex-start;padding:8px 10px;border-radius:11px;cursor:pointer;line-height:1.3;' +
          (idx === activeIndex ? 'background:var(--blue-soft,#EDF1FF);' : '');
        row.onmouseenter = function () { setActive(idx); };
        row.onmousedown = function (ev) { ev.preventDefault(); pick(el, item); };
        var left = doc.createElement('div');
        left.style.cssText = 'font-weight:700;font-size:12.5px;color:var(--blue,#3F5BD9);min-width:92px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace';
        left.textContent = item.cmd;
        var right = doc.createElement('div');
        right.style.cssText = 'min-width:0;flex:1';
        var title = doc.createElement('div');
        title.style.cssText = 'font-weight:700;font-size:12.5px;color:var(--ink,#0B1B3A)';
        title.textContent = item.label;
        var desc = doc.createElement('div');
        desc.style.cssText = 'font-size:11px;color:var(--muted,#566785);margin-top:1px';
        desc.textContent = item.description || '';
        right.appendChild(title); right.appendChild(desc);
        row.appendChild(left); row.appendChild(right);
        row.dataset.idx = idx;
        m.appendChild(row);
      });
      var foot = doc.createElement('div');
      foot.style.cssText = 'font-size:10px;color:var(--soft,#8492AF);padding:6px 10px 3px;border-top:1px solid var(--line,#E2E8F5);margin-top:4px';
      foot.textContent = '↑ ↓ to move  ·  Enter to choose  ·  Esc to close';
      m.appendChild(foot);
    }
    function setActive(idx) {
      activeIndex = idx;
      if (!menu) return;
      Array.prototype.forEach.call(menu.children, function (child) {
        if (!child.dataset || child.dataset.idx === undefined) return;
        var on = Number(child.dataset.idx) === idx;
        child.style.background = on ? 'var(--blue-soft,#EDF1FF)' : '';
        if (on && child.scrollIntoView) child.scrollIntoView({ block: 'nearest' });
      });
    }
    function update() {
      var el = getInput();
      if (!el) { hide(); return; }
      var value = el.value || '';
      if (!value || value.charAt(0) !== '/') { hide(); return; }
      if (value.indexOf(' ') >= 0 || value.indexOf('\n') >= 0) { hide(); return; }
      var q = value.slice(1).toLowerCase();
      var commands = win.__sifraSlashCommands || COMMANDS;
      var items = commands.filter(function (c) {
        return (c.cmd + ' ' + c.label + ' ' + (c.description || '')).toLowerCase().indexOf(q) >= 0;
      });
      if (!items.length) { hide(); return; }
      var wasOpen = menu && menu.style.display === 'block';
      var prevActive = activeIndex;
      render(el, items, q);
      if (wasOpen) setActive(Math.min(prevActive, items.length - 1));
    }
    function onInput(ev) {
      var el = getInput();
      if (el && ev.target === el) update();
    }
    function onKey(ev) {
      var el = getInput();
      if (!el || ev.target !== el) return;
      if (!menu || menu.style.display !== 'block' || !currentItems.length) return;
      if (ev.key === 'ArrowDown') { ev.preventDefault(); ev.stopPropagation(); setActive((activeIndex + 1) % currentItems.length); }
      else if (ev.key === 'ArrowUp') { ev.preventDefault(); ev.stopPropagation(); setActive((activeIndex - 1 + currentItems.length) % currentItems.length); }
      else if (ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); pick(el, currentItems[activeIndex]); }
      else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); hide(); }
    }
    doc.addEventListener('input', onInput, true);
    doc.addEventListener('keydown', onKey, true);
    win.addEventListener('resize', function () { if (menu && menu.style.display === 'block') update(); });
    doc.addEventListener('mousedown', function (ev) { if (menu && !menu.contains(ev.target) && ev.target !== getInput()) hide(); }, true);
    win.__sifraSlashRefresh = update;
    setTimeout(update, 300);
    setTimeout(update, 1200);
  } catch (err) { /* graceful no-op outside a same-origin parent */ }
})();
</script>
"""


def filter_commands(commands: list[dict], query: str = "") -> list[dict]:
    """Pure-Python equivalent of the live slash-menu filter.

    A bare ``/`` (or an empty query) returns every command so the palette shows
    everything the assistant can do; further typing narrows by command, label
    and description.
    """
    q = str(query or "").strip().lstrip("/").lower()
    items = [c for c in (commands or []) if c.get("cmd")]
    if not q:
        return items
    out = []
    for c in items:
        haystack = " ".join([
            str(c.get("cmd", "")), str(c.get("label", "")), str(c.get("description", "")),
        ]).lower()
        if q in haystack:
            out.append(c)
    return out


def slash_command_payload(commands: list[dict]) -> list[dict]:
    return [
        {"cmd": c.get("cmd", ""), "label": c.get("label", ""),
         "description": c.get("description", "") or c.get("prompt", "")[:120]}
        for c in commands if c.get("cmd")
    ]


def slash_command_menu(commands: list[dict]) -> None:
    """Inject the live slash menu script for the chat input (commands come from CHAT_COMMANDS)."""
    payload = slash_command_payload(commands)
    script = SLASH_MENU_JS.replace("__COMMANDS__", json.dumps(payload, ensure_ascii=False))
    components.html(script, height=0)

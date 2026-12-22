"""The page of `deptbot review`: one local HTML file, no server, no network.

It shows the saved conversations, filters the ones with a problem and lets the
reader mark wrong replies; the marks become a text to hand to whoever fixes
the bot. Marks live in the open page only.
"""

from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path

from .config import TenantConfig
from .review import PAGE, load, tenant_folder, write_private

PROBLEMS = {
    "not_understood": "Non ha capito",
    "out_of_scope": "Fuori tema",
    "error": "Problema tecnico",
    "limit": "Limite raggiunto",
}
CHANNELS = {"web": "Sito", "telegram": "Telegram"}

STYLE = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1d2430;--soft:#5b6575;--line:#dde1e8;--user:#e3ecfb;
--bad:#a3261b;--badbg:#fdecea;--accent:#1f5fbf}
@media(prefers-color-scheme:dark){:root{--bg:#14171c;--card:#1d2128;--ink:#e8ebf0;--soft:#a3adbb;
--line:#343b46;--user:#24354f;--bad:#ff9d92;--badbg:#43211e;--accent:#8ab6ff}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:820px;margin:0 auto;padding:32px 16px 120px}
h1{font-size:1.5rem;margin:0 0 4px}
p{margin:0 0 12px}.soft{color:var(--soft);font-size:.9rem}
button{font:inherit;font-size:.9rem;padding:6px 12px;border:1px solid var(--line);border-radius:8px;
background:var(--card);color:var(--ink);cursor:pointer}
button:focus-visible,summary:focus-visible,input:focus-visible,textarea:focus-visible{
outline:2px solid var(--accent);outline-offset:2px}
button[aria-pressed=true]{border-color:var(--accent);color:var(--accent);font-weight:600}
.filters{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0}
details{background:var(--card);border:1px solid var(--line);border-radius:10px;margin:0 0 10px}
summary{padding:12px 16px;cursor:pointer}
summary b{font-weight:600}
.first{display:block;color:var(--soft);overflow-wrap:anywhere}
.tag{display:inline-block;font-size:.8rem;padding:1px 8px;border-radius:6px;margin-left:6px;
background:var(--badbg);color:var(--bad)}
.talk{padding:4px 16px 16px}
.msg{max-width:85%;width:fit-content;padding:8px 12px;border-radius:10px;margin:10px 0 2px;white-space:pre-wrap;
overflow-wrap:anywhere;border:1px solid var(--line)}
.user{margin-left:auto;background:var(--user);border-color:transparent}
.wrong .bot{border-color:var(--bad)}
.under{display:flex;flex-wrap:wrap;gap:8px;align-items:center;font-size:.85rem;color:var(--soft)}
.under button{padding:2px 10px;font-size:.85rem}
.wrong .mark{color:var(--bad);border-color:var(--bad)}
.note{display:none;flex:1 1 240px;font:inherit;padding:4px 8px;border:1px solid var(--line);
border-radius:6px;background:var(--bg);color:var(--ink)}
.wrong .note{display:block}
#bar{position:fixed;inset:auto 0 0 0;background:var(--card);border-top:1px solid var(--line);padding:12px 16px}
#bar>div{max-width:788px;margin:0 auto}
#bar textarea{width:100%;height:180px;font:13px/1.4 ui-monospace,monospace;margin:10px 0 0;
background:var(--bg);color:var(--ink);border:1px solid var(--line);border-radius:6px;padding:8px}
[hidden]{display:none!important}
"""

SCRIPT = """
const $=(s,r=document)=>[...r.querySelectorAll(s)];
const bar=document.getElementById('bar'),out=document.getElementById('out'),
      copy=document.getElementById('copy');
$('.filters button').forEach(b=>b.addEventListener('click',()=>{
  $('.filters button').forEach(o=>o.setAttribute('aria-pressed',o===b));
  $('details').forEach(d=>{d.hidden=b.dataset.only==='problems'&&!d.dataset.problem});
}));
function report(){
  const wrong=$('.turn.wrong');
  bar.hidden=!wrong.length;
  copy.textContent='Copia le segnalazioni ('+wrong.length+')';
  out.value='Risposte sbagliate del chatbot "'+document.body.dataset.tenant+'":\\n\\n'+wrong.map((t,i)=>{
    const user=t.querySelector('.user'),note=t.querySelector('.note').value.trim();
    return (i+1)+'. Visitatore: '+(user?user.textContent:'(pulsante Menu)')+
      '\\n   Bot: '+t.querySelector('.bot').textContent+
      '\\n   Reparto: '+t.dataset.department+
      '\\n   Conversazione: '+t.closest('details').dataset.id+
      (note?'\\n   Nota: '+note:'');
  }).join('\\n\\n');
}
$('.mark').forEach(b=>b.addEventListener('click',()=>{
  const turn=b.closest('.turn'),on=turn.classList.toggle('wrong');
  b.setAttribute('aria-pressed',on);
  b.textContent=on?'Segnata come sbagliata':'Segna come sbagliata';
  report();
  if(on)turn.querySelector('.note').focus();
}));
$('.note').forEach(n=>n.addEventListener('input',report));
copy.addEventListener('click',async()=>{
  out.hidden=false;out.select();
  let ok=false;
  try{await navigator.clipboard.writeText(out.value);ok=true}catch(e){ok=document.execCommand('copy')}
  copy.textContent=ok?'Copiate':'Copia il testo qui sotto';
});
"""


def write_page(config: TenantConfig) -> tuple[Path, int]:
    conversations = load(config.tenant)
    path = tenant_folder(config.tenant) / PAGE
    write_private(path, render_page(config, conversations))
    return path, len(conversations)


def render_page(config: TenantConfig, conversations: list[dict]) -> str:
    tenant = escape(config.tenant, quote=True)
    problems = sum(any(t["outcome"] in PROBLEMS for t in c["turns"]) for c in conversations)
    days = config.review.retention_days
    if conversations:
        body = (f'<div class="filters"><button aria-pressed="true" data-only="all">Tutte '
                f'({len(conversations)})</button><button aria-pressed="false" '
                f'data-only="problems">Con un problema ({problems})</button></div>'
                + "".join(_conversation(c) for c in conversations))
    else:
        body = ("<p>Nessuna conversazione salvata. Avvia il bot con "
                "<code>deptbot serve ... --review</code>, scrivigli qualcosa e "
                "ripeti questo comando.</p>")
    return f"""<!DOCTYPE html>
<html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Revisione di {tenant}</title><style>{STYLE}</style></head>
<body data-tenant="{tenant}"><main>
<h1>Conversazioni di {tenant}</h1>
<p class="soft">Email, numeri e dati raccolti sono oscurati. Ogni conversazione si cancella
dopo {days} giorni. Questa pagina è una copia locale: non inviarla ad altri.</p>
{body}
</main>
<div id="bar" hidden><div><button id="copy"></button>
<span class="soft">Incollale nella chat con chi corregge il bot.</span>
<textarea id="out" readonly hidden aria-label="Segnalazioni"></textarea></div></div>
<script>{SCRIPT}</script></body></html>
"""


def _conversation(c: dict) -> str:
    turns = c["turns"]
    found = dict.fromkeys(t["outcome"] for t in turns if t["outcome"] in PROBLEMS)
    tags = "".join(f'<span class="tag">{PROBLEMS[o]}</span>' for o in found)
    first = next((t["user"] for t in turns if t["user"]), "")
    first = first if len(first) <= 120 else first[:120] + "…"
    started = datetime.fromisoformat(c["started"])
    count = "1 messaggio" if len(turns) == 1 else f"{len(turns)} messaggi"
    return (f'<details data-id="{escape(c["id"], quote=True)}"{" data-problem=1" if found else ""}>'
            f'<summary><b>{started:%d/%m/%Y %H:%M}</b> · '
            f'{escape(CHANNELS.get(c["channel"], c["channel"]))} · {count}{tags}'
            f'<span class="first">{escape(first)}</span></summary><div class="talk">'
            f'<p class="soft">Codice: {escape(c["id"])}</p>'
            + "".join(_turn(t) for t in turns) + "</div></details>")


def _turn(t: dict) -> str:
    department = escape(t["department"] or "nessuno", quote=True)
    user = (f'<div class="msg user">{escape(t["user"])}</div>' if t["user"] is not None
            else '<p class="soft">Il visitatore ha premuto Menu</p>')
    tag = (f'<span class="tag">{PROBLEMS[t["outcome"]]}</span>'
           if t["outcome"] in PROBLEMS else "")
    return (f'<div class="turn" data-department="{department}">{user}'
            f'<div class="msg bot">{escape(t["reply"])}</div>'
            f'<div class="under"><span>Reparto: {department} · {t["ms"] / 1000:.1f} s</span>'
            f'{tag}<button class="mark" aria-pressed="false">Segna come sbagliata</button>'
            f'<input class="note" placeholder="Cosa avrebbe dovuto dire?" '
            f'aria-label="Cosa avrebbe dovuto dire?"></div></div>')

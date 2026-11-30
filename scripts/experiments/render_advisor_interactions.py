"""Render the adviser audit as a standalone, searchable HTML document. No network access."""

# Embedded CSS, JavaScript and HTML retain their original line structure.
# ruff: noqa: E501

import html
import json
import re
import unicodedata
from pathlib import Path

ROOT = Path("documentazione/rapporti/interazioni-agenti-2026-11-08")


def slug(value):
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def inline(value):
    protected = []

    def protect(match):
        protected.append("<code>" + html.escape(match[1]) + "</code>")
        return f"\x00{len(protected) - 1}\x00"

    value = re.sub(r"`([^`]+)`", protect, value)
    value = html.escape(value)
    value = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', value)
    value = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", value)
    return re.sub(r"\x00(\d+)\x00", lambda m: protected[int(m[1])], value)


def render(markdown):
    lines = markdown.splitlines()
    output, headings, role_links = [], [], []
    position = 0
    section = False
    while position < len(lines):
        line = lines[position]
        if not line.strip():
            position += 1
            continue
        if line.startswith("```"):
            position += 1
            code = []
            while position < len(lines) and not lines[position].startswith("```"):
                code.append(lines[position])
                position += 1
            output.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
            position += 1
            continue
        heading = re.match(r"^(#{1,4}) (.+)$", line)
        if heading:
            level, title = len(heading[1]), heading[2]
            identifier = slug(title.replace("`", ""))
            if level == 2:
                if section:
                    output.append("</section>")
                output.append(f'<section aria-labelledby="{identifier}">')
                section = True
                headings.append((identifier, title))
            if level == 3 and title.startswith("5."):
                role_links.append((identifier, title))
            output.append(f'<h{level} id="{identifier}">{inline(title)}</h{level}>')
            position += 1
            continue
        if line.startswith("|"):
            rows = []
            while position < len(lines) and lines[position].startswith("|"):
                row = [cell.strip() for cell in lines[position].strip().strip("|").split("|")]
                if not all(re.fullmatch(r"[\s:\-]+", cell) for cell in row):
                    rows.append(row)
                position += 1

            def cells(row, tag):
                return "<tr>" + "".join(f"<{tag}>{inline(c)}</{tag}>" for c in row) + "</tr>"

            output.append(
                '<div class="table-wrap"><table><thead>'
                + cells(rows[0], "th")
                + "</thead><tbody>"
                + "".join(cells(row, "td") for row in rows[1:])
                + "</tbody></table></div>"
            )
            continue
        listing = re.match(r"^(- |\d+\. )(.+)$", line)
        if listing:
            tag = "ul" if line.startswith("- ") else "ol"
            output.append(f"<{tag}>")
            while position < len(lines):
                match = re.match(r"^(- |\d+\. )(.+)$", lines[position])
                if not match or (lines[position].startswith("- ") != (tag == "ul")):
                    break
                output.append("<li>" + inline(match[2]) + "</li>")
                position += 1
            output.append(f"</{tag}>")
            continue
        paragraph = [line]
        position += 1
        while position < len(lines) and lines[position].strip():
            if re.match(r"^(#{1,4} |```|\||- |\d+\. )", lines[position]):
                break
            paragraph.append(lines[position])
            position += 1
        output.append("<p>" + inline(" ".join(paragraph)) + "</p>")
    if section:
        output.append("</section>")
    return "\n".join(output), headings, role_links


STYLE = """
:root{color-scheme:light;--ink:#192a3a;--muted:#526578;--line:#dbe3ea;--accent:#126151;--paper:#fff;--bg:#f2f5f7}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:80px}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
a{color:#086b60;text-underline-offset:3px}a:hover{color:#00493f}button,input,select{font:inherit}button{cursor:pointer}button,.pill{border:1px solid var(--line);background:white;border-radius:7px;padding:7px 12px;color:var(--ink)}button:hover{background:#eaf4f0}
nav{position:fixed;inset:0 auto 0 0;width:270px;padding:27px 20px;overflow-y:auto;background:#142e34;color:#e7f1ef}nav .brand{font-weight:750;font-size:22px;letter-spacing:-.5px}nav .meta{font-size:12px;color:#a7c7c4;margin:5px 0 25px}nav a{display:block;color:#d4e3e4;text-decoration:none;font-size:13px;line-height:1.4;margin:0 0 3px;padding:8px 10px;border-radius:6px}nav a:hover,nav a.active{background:#2b4c50;color:white}nav .nav-label{text-transform:uppercase;letter-spacing:1px;font-size:11px;color:#a7c7c4;margin:20px 10px 8px}
.workspace{margin-left:270px}.toolbar{position:sticky;top:0;z-index:5;background:#f2f5f7f5;border-bottom:1px solid var(--line);padding:12px 30px;display:flex;gap:8px;align-items:center;backdrop-filter:blur(10px)}.toolbar input{width:230px;padding:8px 10px;border:1px solid var(--line);border-radius:7px}.toolbar output{font-size:12px;color:var(--muted);min-width:58px}.toolbar select{margin-left:auto;max-width:235px;padding:8px;border:1px solid var(--line);border-radius:7px;background:white}
main{max-width:1080px;margin:28px auto 80px;padding:0 35px}.masthead{display:flex;gap:10px;flex-wrap:wrap;margin:20px 0}.stat{flex:1;min-width:120px;background:#e5eeeb;border:1px solid #cbdcd6;padding:12px 16px;border-radius:8px;font-size:12px;color:#35564d}.stat strong{font-size:25px;display:block;line-height:1.25;color:#126151}
h1{font-size:37px;line-height:1.16;letter-spacing:-1.2px;margin:27px 0 14px;max-width:820px}h2{font-size:26px;line-height:1.35;letter-spacing:-.5px;margin:0 0 22px}h3{font-size:20px;line-height:1.4;border-top:1px solid var(--line);padding-top:26px;margin-top:34px;scroll-margin-top:85px}section{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:30px 34px;margin:22px 0}p{margin:0 0 17px}strong{font-weight:680}li{margin:7px 0}ul,ol{padding-left:24px;margin:14px 0 23px}code{font:13px/1.6 ui-monospace,SFMono-Regular,Menlo,monospace;background:#edf2f4;padding:2px 4px;border-radius:4px;overflow-wrap:anywhere}pre{overflow-x:auto;background:#142e34;color:#e2f1eb;border-radius:8px;padding:20px;font-size:13px;line-height:1.65}pre code{background:transparent;color:inherit;padding:0;overflow-wrap:normal;white-space:pre}table{border-collapse:collapse;width:100%;font-size:13px;line-height:1.55}th{text-align:left;background:#edf3f1;color:#285248;font-weight:650}th,td{padding:12px 14px;vertical-align:top;border:1px solid var(--line)}tr:nth-child(even) td{background:#f8fafb}.table-wrap{overflow-x:auto;margin:20px 0 24px}mark{background:#fff1a6}mark.current{background:#ffcf5a;outline:2px solid #b47705;border-radius:2px}dialog{border:1px solid var(--line);border-radius:12px;padding:28px;max-width:900px;width:92vw;max-height:86vh;color:var(--ink)}dialog::backdrop{background:#112c36aa}dialog header{display:flex;align-items:center;justify-content:space-between;gap:20px}dialog h2{font-size:21px;margin:0}dialog pre{white-space:pre-wrap;line-height:1.8}dialog .subtitle{font-size:12px;color:var(--muted);margin-top:10px}.footer{font-size:13px;color:var(--muted);padding:10px 0 30px}
@media(max-width:1100px){nav{width:230px}.workspace{margin-left:230px}.toolbar{padding:10px 16px}.toolbar select{max-width:170px}.toolbar input{width:170px}main{padding:0 18px}section{padding:25px}}
@media(max-width:760px){nav{position:static;width:auto;padding:18px 20px}nav .links,nav .nav-label{display:none}nav .meta{margin:0}.workspace{margin-left:0}.toolbar{flex-wrap:wrap}.toolbar input{flex:1;min-width:130px}.toolbar select{max-width:100%;width:100%;margin:0}.toolbar .print{display:none}main{padding:0 12px;margin-top:20px}h1{font-size:29px}h2{font-size:23px}section{padding:22px 18px}.stat{min-width:100px}dialog{padding:18px}}
@media print{nav,.toolbar,.masthead,dialog{display:none}.workspace{margin:0}main{margin:0;padding:0;max-width:none}body{background:white;font-size:11px;line-height:1.55}section{border:0;border-radius:0;padding:0;margin:25px 0}h1{font-size:27px}h2{font-size:20px}h3{font-size:15px;break-after:avoid}table,pre{font-size:10px}a{color:inherit}pre{white-space:pre-wrap;background:#eee;color:black;break-inside:avoid}p,li{orphans:3;widows:3}}
"""
JS = r"""
const promptData=JSON.parse(document.getElementById('prompt-data').textContent);
const dialog=document.querySelector('dialog');
document.addEventListener('click',e=>{const link=e.target.closest('a');if(!link)return;const match=link.getAttribute('href').match(/^appendici\/(.+)\.txt$/);if(!match||!promptData[match[1]])return;e.preventDefault();const prompt=promptData[match[1]];dialog.querySelector('h2').textContent=prompt.id;dialog.querySelector('code').textContent=prompt.system;dialog.querySelector('.subtitle').textContent='Prompt completo estratto dal codice · SHA-256 '+prompt.sha256;dialog.showModal();});
document.getElementById('close-dialog').onclick=()=>dialog.close();
dialog.addEventListener('click',e=>{if(e.target===dialog)dialog.close()});
document.getElementById('role-select').onchange=e=>{if(e.target.value)location.hash=e.target.value};
document.querySelector('.print').onclick=()=>window.print();
const main=document.querySelector('main');let marks=[],current=-1;
const search=document.getElementById('search');const count=document.getElementById('count');
function selectMatch(direction=1){if(!marks.length)return;if(current>=0)marks[current].classList.remove('current');current=(current+direction+marks.length)%marks.length;marks[current].classList.add('current');marks[current].scrollIntoView({block:'center'});count.textContent=(current+1)+' / '+marks.length;}
function runSearch(){main.querySelectorAll('mark').forEach(m=>m.replaceWith(document.createTextNode(m.textContent)));main.normalize();marks=[];current=-1;const value=search.value.trim().toLocaleLowerCase('it');if(value.length<2){count.textContent='';return;}const walker=document.createTreeWalker(main,NodeFilter.SHOW_TEXT);let nodes=[],node;while(node=walker.nextNode())nodes.push(node);for(const node of nodes){const valueLower=node.data.toLocaleLowerCase('it');let index=0,next;const fragment=document.createDocumentFragment();let matched=false;while((next=valueLower.indexOf(value,index))!==-1){matched=true;fragment.append(document.createTextNode(node.data.slice(index,next)));const mark=document.createElement('mark');mark.textContent=node.data.slice(next,next+value.length);fragment.append(mark);marks.push(mark);index=next+value.length;}if(matched){fragment.append(document.createTextNode(node.data.slice(index)));node.replaceWith(fragment);}}count.textContent=marks.length?'0 / '+marks.length:'0 risultati';if(marks.length)selectMatch();}
let timer;search.oninput=()=>{clearTimeout(timer);timer=setTimeout(runSearch,250)};search.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();selectMatch(e.shiftKey?-1:1)}if(e.key==='Escape'){search.value='';runSearch()}};document.getElementById('previous').onclick=()=>selectMatch(-1);document.getElementById('next').onclick=()=>selectMatch();
const observer=new IntersectionObserver(entries=>{for(const entry of entries){if(!entry.isIntersecting)continue;document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('active',a.hash==='#'+entry.target.id));}},{rootMargin:'-15% 0px -70% 0px'});document.querySelectorAll('main h2').forEach(h=>observer.observe(h));
"""


def main():
    markdown = (ROOT / "report.md").read_text()
    content, headings, roles = render(markdown)
    navigation = "".join(f'<a href="#{key}">{html.escape(title)}</a>' for key, title in headings)
    options = "".join(f'<option value="{key}">{html.escape(title)}</option>' for key, title in roles)
    prompts = json.loads((ROOT / "appendici/prompt-correnti.json").read_text())
    prompt_data = json.dumps({p["id"]: p for p in prompts}, ensure_ascii=False).replace("<", "\\u003c")
    metadata_path = ROOT / "report-metadata.json"
    metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
    calls = int(metadata.get("new_model_calls", 0))
    report_date = html.escape(metadata.get("updated", "2026-11-08"))
    call_label = "chiamate nella rivalutazione" if calls else "nuove chiamate LLM"
    page = f"""<!doctype html>
<html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AI Studio — Interazioni degli agenti</title><style>{STYLE}</style></head>
<body><nav aria-label="Indice del report"><div class="brand">AI Studio</div><p class="meta">AUDIT DEGLI AGENTI · {report_date}</p><div class="nav-label">Contenuti</div><div class="links">{navigation}</div><div class="nav-label">Formati</div><a href="report.md">Documento Markdown</a><a href="fonti-e-versioni.json">Fonti e versioni</a></nav>
<div class="workspace"><div class="toolbar"><input id="search" type="search" placeholder="Cerca nel report…" aria-label="Cerca nel report"><button id="previous" aria-label="Risultato precedente">‹</button><button id="next" aria-label="Risultato successivo">›</button><output id="count" aria-live="polite"></output><select id="role-select" aria-label="Vai alla scheda di un agente"><option value="">Vai a un agente…</option>{options}</select><button class="print">Stampa / PDF</button></div>
<main><div class="masthead"><div class="stat"><strong>16</strong>ruoli documentati</div><div class="stat"><strong>19</strong>prompt integrali</div><div class="stat"><strong>16</strong>tool con permessi</div><div class="stat"><strong>{calls}</strong>{call_label}</div></div>{content}<p class="footer">Documento locale. Ricerca, indice e visualizzatore dei prompt funzionano senza rete. I riferimenti alle fonti e agli allegati richiedono la cartella originale.</p></main></div>
<dialog aria-label="Prompt completo"><header><h2>Prompt</h2><button id="close-dialog">Chiudi</button></header><p class="subtitle"></p><pre><code></code></pre></dialog>
<script id="prompt-data" type="application/json">{prompt_data}</script><script>{JS}</script></body></html>"""
    (ROOT / "report.html").write_text(page)
    print(
        json.dumps(
            {
                "html_bytes": len(page.encode()),
                "sections": len(headings),
                "role_shortcuts": len(roles),
                "embedded_prompts": len(prompts),
            }
        )
    )


if __name__ == "__main__":
    main()

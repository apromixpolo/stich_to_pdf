"""Consolidación del documento HTML maestro, soporte de Markdown y empotrado Base64."""

from __future__ import annotations

import base64
import html
import mimetypes
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import markdown as md_lib
from bs4 import BeautifulSoup

from core.file_manager import MarkdownItem, ViewItem

CSS_URL_PATTERN = re.compile(
    r"""url\(\s*(['"]?)(?!data:|https?:|//|#)([^'")]+)\1\s*\)""",
    re.IGNORECASE,
)

EXTERNAL_PREFIXES = ("http://", "https://", "data:", "//", "#", "mailto:", "tel:")


@dataclass
class DocumentConfig:
    title: str = "Documentación de vistas Stitch"
    subtitle: str = ""
    mode: str = "mobile"  # "mobile" | "web"
    include_cover: bool = True
    include_toc: bool = True
    include_md: bool = True
    include_view_headers: bool = True
    single_page_per_view: bool = True


def render_markdown_to_html(md_text: str) -> str:
    """Convierte contenido Markdown a HTML con soporte para tablas y bloques de código."""
    return md_lib.markdown(
        md_text,
        extensions=["tables", "fenced_code", "nl2br", "sane_lists"],
        output_format="html",
    )


def _is_external_or_special(url: str) -> bool:
    stripped = url.strip().lower()
    return not stripped or stripped.startswith(EXTERNAL_PREFIXES)


def _resolve_local_file(ref: str, base_dir: Path, project_root: Path) -> Path | None:
    clean_ref = ref.strip().split("?", 1)[0].split("#", 1)[0]
    if not clean_ref:
        return None
    candidate = (base_dir / clean_ref).resolve()
    try:
        if not candidate.is_relative_to(project_root.resolve()):
            return None
    except ValueError:
        return None
    if candidate.is_file():
        return candidate
    return None


def _file_to_data_uri(file_path: Path) -> str | None:
    mime, _ = mimetypes.guess_type(file_path.name)
    if not mime:
        fallback_map = {
            ".svg": "image/svg+xml",
            ".webp": "image/webp",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".woff2": "font/woff2",
            ".woff": "font/woff",
        }
        mime = fallback_map.get(file_path.suffix.lower(), "application/octet-stream")
    try:
        encoded = base64.b64encode(file_path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{encoded}"
    except OSError:
        return None


def _inline_css_urls(css_text: str, base_dir: Path, project_root: Path) -> str:
    def _replace(match: re.Match[str]) -> str:
        ref = match.group(2)
        target = _resolve_local_file(ref, base_dir, project_root)
        if not target:
            return match.group(0)
        data_uri = _file_to_data_uri(target)
        if not data_uri:
            return match.group(0)
        return f"url('{data_uri}')"

    return CSS_URL_PATTERN.sub(_replace, css_text)


def ensure_full_html_document(raw_html: str, title: str) -> str:
    """Garantiza que un fragmento HTML tenga estructura completa en modo estándar."""
    lowered = raw_html.lower()
    if "<html" in lowered and "<body" in lowered:
        if "<!doctype" not in lowered:
            return f"<!DOCTYPE html>\n{raw_html}"
        return raw_html
    safe_title = html.escape(title)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="es">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n'
        f"  <title>{safe_title}</title>\n"
        "</head>\n"
        f"<body>\n{raw_html}\n</body>\n"
        "</html>"
    )


def embed_local_assets(raw_html: str, base_dir: Path, project_root: Path) -> str:
    """Empotra imágenes y hojas de estilo locales en Base64/inline para evitar recursos rotos."""
    soup = BeautifulSoup(raw_html, "html.parser")

    for tag in soup.find_all(["img", "source"]):
        src = tag.get("src")
        if src and not _is_external_or_special(str(src)):
            target = _resolve_local_file(str(src), base_dir, project_root)
            if target:
                data_uri = _file_to_data_uri(target)
                if data_uri:
                    tag["src"] = data_uri

    for link in soup.find_all("link"):
        rels = [r.lower() for r in (link.get("rel") or [])]
        href = link.get("href")
        if "stylesheet" in rels and href and not _is_external_or_special(str(href)):
            target = _resolve_local_file(str(href), base_dir, project_root)
            if target:
                try:
                    css_text = target.read_text(encoding="utf-8", errors="replace")
                    css_text = _inline_css_urls(css_text, target.parent, project_root)
                    style_tag = soup.new_tag("style")
                    style_tag.string = f"/* {target.name} */\n{css_text}"
                    link.replace_with(style_tag)
                except OSError:
                    continue

    for style_tag in soup.find_all("style"):
        if style_tag.string:
            style_tag.string = _inline_css_urls(style_tag.string, base_dir, project_root)

    for tag in soup.find_all(style=True):
        inline_style = str(tag["style"])
        if "url(" in inline_style.lower():
            tag["style"] = _inline_css_urls(inline_style, base_dir, project_root)

    return str(soup)


def prepare_view_html(view: ViewItem, project_root: Path) -> str:
    """Lee el HTML de una vista, empotra sus recursos locales y asegura estructura válida."""
    raw = view.original_path.read_text(encoding="utf-8", errors="replace")
    full = ensure_full_html_document(raw, view.display_name)
    return embed_local_assets(full, view.original_dir, project_root)


def _base_document_css(mode: str) -> str:
    page_orientation = "portrait" if mode == "mobile" else "landscape"
    frame_max_width = "430px" if mode == "mobile" else "100%"
    return f"""
    @page {{
      size: A4 {page_orientation};
      margin: 14mm;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      color: #0f172a;
      background: #f1f5f9;
      line-height: 1.55;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }}
    .doc-shell {{
      max-width: 1120px;
      margin: 0 auto;
      padding: 24px 20px 60px;
    }}
    .cover {{
      background: linear-gradient(135deg, #0f172a 0%, #1e293b 65%, #334155 100%);
      color: #f8fafc;
      padding: 64px 48px;
      border-radius: 16px;
      margin-bottom: 28px;
      page-break-after: always;
      break-after: page;
    }}
    .cover-badge {{
      display: inline-block;
      background: rgba(56, 189, 248, 0.18);
      color: #7dd3fc;
      border: 1px solid rgba(125, 211, 252, 0.35);
      padding: 6px 14px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      margin-bottom: 22px;
    }}
    .cover h1 {{
      margin: 0 0 12px;
      font-size: 40px;
      line-height: 1.15;
      letter-spacing: -0.02em;
    }}
    .cover .subtitle {{
      margin: 0 0 36px;
      font-size: 18px;
      color: #cbd5e1;
      max-width: 720px;
    }}
    .cover-meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 24px;
      border-top: 1px solid rgba(148, 163, 184, 0.28);
      padding-top: 22px;
      font-size: 14px;
      color: #e2e8f0;
    }}
    .cover-meta span strong {{
      display: block;
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: #94a3b8;
      margin-bottom: 2px;
    }}
    .card {{
      background: #ffffff;
      border: 1px solid #e2e8f0;
      border-radius: 14px;
      padding: 32px 36px;
      margin-bottom: 24px;
    }}
    .section-break {{
      page-break-before: always;
      break-before: page;
    }}
    .section-kicker {{
      font-size: 12px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: #0284c7;
      margin: 0 0 6px;
    }}
    .section-title {{
      margin: 0 0 18px;
      font-size: 26px;
      color: #0f172a;
      border-bottom: 2px solid #e2e8f0;
      padding-bottom: 10px;
    }}
    .toc-list {{
      list-style: none;
      margin: 0;
      padding: 0;
    }}
    .toc-item {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 10px 12px;
      border-bottom: 1px dashed #e2e8f0;
      text-decoration: none;
      color: #1e293b;
      gap: 12px;
    }}
    .toc-item:last-child {{ border-bottom: none; }}
    .toc-left {{
      display: flex;
      align-items: center;
      gap: 12px;
      font-weight: 500;
    }}
    .toc-num {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 28px;
      height: 24px;
      padding: 0 6px;
      border-radius: 6px;
      background: #e0f2fe;
      color: #0369a1;
      font-size: 12px;
      font-weight: 700;
    }}
    .toc-num.md {{
      background: #ede9fe;
      color: #6d28d9;
    }}
    .toc-meta {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12px;
      color: #64748b;
    }}
    .md-block {{
      margin-bottom: 28px;
      padding-bottom: 24px;
      border-bottom: 1px solid #e2e8f0;
    }}
    .md-block:last-child {{
      margin-bottom: 0;
      padding-bottom: 0;
      border-bottom: none;
    }}
    .md-file-chip {{
      display: inline-block;
      background: #f1f5f9;
      border: 1px solid #cbd5e1;
      color: #334155;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 11px;
      padding: 3px 9px;
      border-radius: 6px;
      margin-bottom: 10px;
    }}
    .md-body h1 {{ font-size: 22px; margin: 12px 0 8px; color: #0f172a; }}
    .md-body h2 {{ font-size: 18px; margin: 18px 0 8px; color: #1e293b; border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; }}
    .md-body h3 {{ font-size: 15px; margin: 14px 0 6px; color: #334155; }}
    .md-body p {{ margin: 8px 0; font-size: 14px; color: #334155; }}
    .md-body ul, .md-body ol {{ margin: 8px 0 10px 22px; font-size: 14px; color: #334155; }}
    .md-body li {{ margin-bottom: 4px; }}
    .md-body blockquote {{
      margin: 12px 0;
      padding: 10px 14px;
      border-left: 4px solid #0284c7;
      background: #f0f9ff;
      color: #0c4a6e;
      border-radius: 0 8px 8px 0;
    }}
    .md-body code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12.5px;
      background: #f1f5f9;
      padding: 2px 5px;
      border-radius: 4px;
      color: #0f172a;
    }}
    .md-body pre {{
      background: #0f172a;
      color: #f8fafc;
      padding: 14px 16px;
      border-radius: 10px;
      overflow-x: auto;
      font-size: 12.5px;
      line-height: 1.5;
    }}
    .md-body pre code {{
      background: transparent;
      color: inherit;
      padding: 0;
    }}
    .md-body table {{
      width: 100%;
      border-collapse: collapse;
      margin: 12px 0;
      font-size: 13px;
    }}
    .md-body th, .md-body td {{
      border: 1px solid #cbd5e1;
      padding: 8px 10px;
      text-align: left;
    }}
    .md-body th {{
      background: #f8fafc;
      font-weight: 600;
    }}
    .view-section {{
      background: #ffffff;
      border: 1px solid #e2e8f0;
      border-radius: 14px;
      overflow: hidden;
      margin-bottom: 28px;
      page-break-before: always;
      break-before: page;
    }}
    .view-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 14px 20px;
      background: #0f172a;
      color: #f8fafc;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .view-header-title {{
      font-size: 16px;
      font-weight: 600;
      display: flex;
      align-items: center;
      gap: 10px;
    }}
    .view-header-num {{
      background: #0284c7;
      color: #ffffff;
      font-size: 12px;
      font-weight: 700;
      padding: 3px 8px;
      border-radius: 6px;
    }}
    .view-header-path {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12px;
      color: #94a3b8;
    }}
    .view-note {{
      padding: 16px 24px;
      background: #f8fafc;
      border-bottom: 1px solid #e2e8f0;
    }}
    .view-stage {{
      padding: 20px;
      background: #e2e8f0;
      display: flex;
      justify-content: center;
    }}
    .view-frame {{
      width: 100%;
      max-width: {frame_max_width};
      min-height: 760px;
      border: 1px solid #cbd5e1;
      border-radius: 10px;
      background: #ffffff;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.08);
    }}
    @media print {{
      html, body {{ background: #ffffff; }}
      .doc-shell {{ max-width: none; padding: 0; }}
      .cover, .card, .view-section {{ border-radius: 0; border: none; box-shadow: none; }}
      .view-stage {{ padding: 0; background: #ffffff; }}
      .view-frame {{ border: none; box-shadow: none; border-radius: 0; }}
    }}
    """


def _render_cover_and_toc_inner(
    config: DocumentConfig,
    global_mds: list[MarkdownItem],
    selected_views: list[ViewItem],
    attached_md_count: int,
) -> str:
    parts: list[str] = []
    mode_label = "App Móvil (Vertical)" if config.mode == "mobile" else "Aplicación Web (Horizontal)"
    today_label = datetime.now().strftime("%d/%m/%Y")
    total_mds = len(global_mds) + attached_md_count

    if config.include_cover:
        subtitle_html = (
            f'<p class="subtitle">{html.escape(config.subtitle)}</p>'
            if config.subtitle.strip()
            else '<p class="subtitle">Consolidación de diseños HTML exportados de Stitch y documentación Markdown de contexto.</p>'
        )
        parts.append(
            f"""
            <section class="cover">
              <div class="cover-badge">{html.escape(mode_label)}</div>
              <h1>{html.escape(config.title)}</h1>
              {subtitle_html}
              <div class="cover-meta">
                <span><strong>Fecha</strong>{today_label}</span>
                <span><strong>Vistas incluidas</strong>{len(selected_views)}</span>
                <span><strong>Archivos .md</strong>{total_mds if config.include_md else 0}</span>
              </div>
            </section>
            """
        )

    if config.include_toc:
        toc_rows: list[str] = []
        if config.include_md and global_mds:
            for idx, md_item in enumerate(global_mds, start=1):
                toc_rows.append(
                    f"""
                    <li>
                      <a class="toc-item" href="#{html.escape(md_item.id)}">
                        <span class="toc-left">
                          <span class="toc-num md">MD {idx}</span>
                          <span>{html.escape(md_item.title)}</span>
                        </span>
                        <span class="toc-meta">{html.escape(md_item.rel_path)}</span>
                      </a>
                    </li>
                    """
                )
        for idx, view in enumerate(selected_views, start=1):
            toc_rows.append(
                f"""
                <li>
                  <a class="toc-item" href="#{html.escape(view.id)}">
                    <span class="toc-left">
                      <span class="toc-num">{idx:02d}</span>
                      <span>{html.escape(view.display_name)}</span>
                    </span>
                    <span class="toc-meta">{html.escape(view.renamed_filename)}</span>
                  </a>
                </li>
                """
            )
        if toc_rows:
            parts.append(
                f"""
                <section class="card">
                  <p class="section-kicker">Navegación</p>
                  <h2 class="section-title">Índice de contenido</h2>
                  <ul class="toc-list">
                    {''.join(toc_rows)}
                  </ul>
                </section>
                """
            )

    if config.include_md and global_mds:
        break_cls = " section-break" if parts else ""
        md_blocks: list[str] = []
        for md_item in global_mds:
            rendered_body = render_markdown_to_html(md_item.content)
            md_blocks.append(
                f"""
                <article class="md-block" id="{html.escape(md_item.id)}">
                  <span class="md-file-chip">📄 {html.escape(md_item.rel_path)}</span>
                  <div class="md-body">{rendered_body}</div>
                </article>
                """
            )
        parts.append(
            f"""
            <section class="card{break_cls}">
              <p class="section-kicker">Contexto del proyecto</p>
              <h2 class="section-title">Documentación Markdown (.md)</h2>
              {''.join(md_blocks)}
            </section>
            """
        )

    return "\n".join(parts)


def build_frontmatter_html(
    config: DocumentConfig,
    global_mds: list[MarkdownItem],
    selected_views: list[ViewItem],
    attached_md_count: int = 0,
) -> str:
    """Genera un HTML independiente con Portada + Índice + archivos `.md` globales."""
    inner = _render_cover_and_toc_inner(config, global_mds, selected_views, attached_md_count)
    if not inner.strip():
        return ""
    return (
        "<!DOCTYPE html>\n"
        '<html lang="es">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        f"  <title>{html.escape(config.title)} — Contexto</title>\n"
        f"  <style>{_base_document_css(config.mode)}</style>\n"
        "</head>\n"
        '<body><main class="doc-shell">'
        f"{inner}"
        "</main></body></html>"
    )


def build_view_note_html(view: ViewItem, notes: list[MarkdownItem], mode: str) -> str:
    """Genera un HTML independiente para las notas `.md` asociadas a una vista concreta."""
    blocks = [
        f"""
        <article class="md-block">
          <span class="md-file-chip">📄 {html.escape(note.rel_path)}</span>
          <div class="md-body">{render_markdown_to_html(note.content)}</div>
        </article>
        """
        for note in notes
    ]
    return (
        "<!DOCTYPE html>\n"
        '<html lang="es">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        f"  <title>Notas — {html.escape(view.display_name)}</title>\n"
        f"  <style>{_base_document_css(mode)}</style>\n"
        "</head>\n"
        '<body><main class="doc-shell">'
        '<section class="card">'
        '<p class="section-kicker">Contexto de la vista</p>'
        f'<h2 class="section-title">{html.escape(view.display_name)}</h2>'
        f"{''.join(blocks)}"
        "</section>"
        "</main></body></html>"
    )


def build_consolidated_html(
    config: DocumentConfig,
    project_root: Path,
    views: list[ViewItem],
    markdown_files: list[MarkdownItem],
) -> str:
    """Arma el único archivo HTML maestro con estilos aislados mediante iframes srcdoc."""
    selected_views = [v for v in views if v.included]
    selected_mds = [m for m in markdown_files if m.included]

    global_mds = [m for m in selected_mds if m.scope == "global"]
    attached_by_view: dict[str, list[MarkdownItem]] = {}
    attached_count = 0
    for md_item in selected_mds:
        if md_item.scope == "vista" and md_item.view_id:
            attached_by_view.setdefault(md_item.view_id, []).append(md_item)
            attached_count += 1

    frontmatter = _render_cover_and_toc_inner(config, global_mds, selected_views, attached_count)

    view_sections: list[str] = []
    for idx, view in enumerate(selected_views, start=1):
        view_html = prepare_view_html(view, project_root)
        escaped_srcdoc = html.escape(view_html, quote=True)

        header_html = ""
        if config.include_view_headers:
            header_html = (
                f"""
                <header class="view-header">
                  <div class="view-header-title">
                    <span class="view-header-num">{idx:02d}</span>
                    <span>{html.escape(view.display_name)}</span>
                  </div>
                  <div class="view-header-path">
                    {html.escape(view.rel_folder)}/{html.escape(view.original_filename)} → {html.escape(view.renamed_filename)}
                  </div>
                </header>
                """
            )

        note_html = ""
        if config.include_md and view.id in attached_by_view:
            note_blocks = [
                f"""
                <div class="md-block">
                  <span class="md-file-chip">📄 {html.escape(note.rel_path)}</span>
                  <div class="md-body">{render_markdown_to_html(note.content)}</div>
                </div>
                """
                for note in attached_by_view[view.id]
            ]
            note_html = f'<div class="view-note">{"".join(note_blocks)}</div>'

        view_sections.append(
            f"""
            <section class="view-section" id="{html.escape(view.id)}">
              {header_html}
              {note_html}
              <div class="view-stage">
                <iframe
                  class="view-frame"
                  title="{html.escape(view.display_name)}"
                  sandbox="allow-scripts allow-same-origin"
                  loading="eager"
                  srcdoc="{escaped_srcdoc}"
                ></iframe>
              </div>
            </section>
            """
        )

    auto_resize_js = """
    <script>
      function resizeFrame(frame) {
        try {
          const doc = frame.contentDocument || frame.contentWindow.document;
          if (!doc || !doc.body) return;
          const height = Math.max(
            doc.documentElement ? doc.documentElement.scrollHeight : 0,
            doc.body.scrollHeight || 0,
            760
          );
          frame.style.height = (height + 24) + "px";
        } catch (err) {
          // Si un script externo bloquea la lectura, mantiene la altura mínima
        }
      }
      document.querySelectorAll(".view-frame").forEach((frame) => {
        frame.addEventListener("load", () => {
          resizeFrame(frame);
          setTimeout(() => resizeFrame(frame), 500);
          setTimeout(() => resizeFrame(frame), 1500);
        });
      });
    </script>
    """

    return (
        "<!DOCTYPE html>\n"
        '<html lang="es">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n'
        f"  <title>{html.escape(config.title)}</title>\n"
        f"  <style>{_base_document_css(config.mode)}</style>\n"
        "</head>\n"
        "<body>\n"
        '  <main class="doc-shell">\n'
        f"    {frontmatter}\n"
        f"    {''.join(view_sections)}\n"
        "  </main>\n"
        f"  {auto_resize_js}\n"
        "</body>\n"
        "</html>"
    )
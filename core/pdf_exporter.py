"""Exportación a PDF usando Playwright (Chromium headless) y pypdf."""

from __future__ import annotations

import asyncio
import html
import io
import queue
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from core.file_manager import MarkdownItem, ViewItem
from core.html_builder import (
    DocumentConfig,
    build_frontmatter_html,
    build_view_note_html,
    prepare_view_html,
)

MAX_PDF_HEIGHT_PX = 14000  # Límite seguro bajo el máximo físico de Chromium (200 in)


def _run_in_dedicated_thread(
    fn: Callable[[], object],
    progress_callback: Callable[[int, int, str], None] | None = None,
    progress_events: queue.Queue[tuple[int, int, str]] | None = None,
) -> object:
    """Ejecuta Playwright en un hilo dedicado para evitar conflictos con el loop de Streamlit."""

    def _wrapper() -> object:
        if sys.platform == "win32" and sys.version_info < (3, 14):
            policy_cls = getattr(asyncio, "WindowsProactorEventLoopPolicy", None)
            if policy_cls is not None:
                asyncio.set_event_loop_policy(policy_cls())
        return fn()

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(_wrapper)
        if progress_callback is None or progress_events is None:
            return future.result()

        while not future.done():
            try:
                progress_callback(*progress_events.get(timeout=0.1))
            except queue.Empty:
                continue

        while True:
            try:
                progress_callback(*progress_events.get_nowait())
            except queue.Empty:
                break

        return future.result()


def check_playwright_ready() -> tuple[bool, str]:
    """Comprueba si Playwright y su binario de Chromium están listos para usar."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return (
            False,
            "Falta instalar la librería playwright. Ejecuta: pip install -r requirements.txt",
        )

    def _probe() -> tuple[bool, str]:
        try:
            with sync_playwright() as p:
                executable = Path(p.chromium.executable_path)
                if not executable.exists():
                    return (
                        False,
                        "Falta descargar Chromium. Ejecuta: playwright install chromium",
                    )
                return True, "Chromium listo para exportar PDF."
        except Exception as exc:
            return (
                False,
                f"No se pudo verificar Chromium ({exc}). Ejecuta: playwright install chromium",
            )

    return _run_in_dedicated_thread(_probe)  # type: ignore[return-value]


def _build_header_template(index: int, total: int, view: ViewItem) -> str:
    safe_name = html.escape(view.display_name)
    safe_file = html.escape(view.renamed_filename)
    return (
        '<div style="width:100%;font-family:-apple-system,Segoe UI,Arial,sans-serif;'
        'font-size:9px;color:#475569;padding:0 14px;display:flex;'
        'justify-content:space-between;align-items:center;'
        'border-bottom:1px solid #e2e8f0;padding-bottom:4px;">'
        f'<span><strong style="color:#0f172a;">{index:02d}/{total:02d} · {safe_name}</strong></span>'
        f'<span style="font-family:monospace;color:#64748b;">{safe_file}</span>'
        "</div>"
    )


def _build_footer_template() -> str:
    return (
        '<div style="width:100%;font-family:-apple-system,Segoe UI,Arial,sans-serif;'
        'font-size:8px;color:#94a3b8;text-align:right;padding:0 14px;">'
        'Página <span class="pageNumber"></span> de <span class="totalPages"></span>'
        "</div>"
    )


def _wait_for_render(page: object) -> None:
    """Espera a que fuentes, imágenes y Tailwind CDN terminen de aplicarse."""
    try:
        page.evaluate(  # type: ignore[attr-defined]
            """
            async () => {
              if (document.fonts && document.fonts.ready) {
                await document.fonts.ready;
              }
              const imgs = Array.from(document.images || []);
              await Promise.all(
                imgs.map((img) => {
                  if (img.complete) return Promise.resolve();
                  return new Promise((resolve) => {
                    img.addEventListener("load", resolve, { once: true });
                    img.addEventListener("error", resolve, { once: true });
                  });
                })
              );
            }
            """
        )
    except Exception:
        pass
    page.wait_for_timeout(450)  # type: ignore[attr-defined]


def _render_html_file_pdf(
    page: object,
    html_text: str,
    tmp_dir: Path,
    filename: str,
    pdf_kwargs: dict,
) -> bytes:
    temp_html = tmp_dir / filename
    temp_html.write_text(html_text, encoding="utf-8")
    try:
        page.goto(temp_html.as_uri(), wait_until="networkidle", timeout=30000)  # type: ignore[attr-defined]
    except Exception:
        page.goto(temp_html.as_uri(), wait_until="load", timeout=30000)  # type: ignore[attr-defined]
    _wait_for_render(page)
    return _validate_pdf_chunk(
        page.pdf(**pdf_kwargs),  # type: ignore[attr-defined]
        filename,
    )


def _validate_pdf_chunk(pdf_bytes: bytes, source_name: str) -> bytes:
    """Rechaza respuestas vacías o inválidas antes de intentar combinar PDFs."""
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF"):
        raise RuntimeError(f"Chromium no devolvió un PDF válido para «{source_name}».")
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes), strict=False)
        if len(reader.pages) == 0:
            raise RuntimeError("El PDF generado no contiene páginas.")
    except Exception as exc:
        if isinstance(exc, RuntimeError):
            raise
        raise RuntimeError(f"No se pudo validar el PDF generado para «{source_name}»: {exc}") from exc
    return pdf_bytes


def _render_view_pdf(
    page: object,
    view: ViewItem,
    view_html: str,
    index: int,
    total: int,
    config: DocumentConfig,
    tmp_dir: Path,
) -> bytes:
    is_mobile = config.mode == "mobile"
    viewport = {"width": 412, "height": 915} if is_mobile else {"width": 1440, "height": 900}
    page.set_viewport_size(viewport)  # type: ignore[attr-defined]

    temp_html = tmp_dir / f"view_{index:03d}.html"
    temp_html.write_text(view_html, encoding="utf-8")
    try:
        page.goto(temp_html.as_uri(), wait_until="networkidle", timeout=30000)  # type: ignore[attr-defined]
    except Exception:
        page.goto(temp_html.as_uri(), wait_until="load", timeout=30000)  # type: ignore[attr-defined]
    _wait_for_render(page)

    scroll_height = int(
        page.evaluate(  # type: ignore[attr-defined]
            """() => Math.max(
              document.documentElement ? document.documentElement.scrollHeight : 0,
              document.body ? document.body.scrollHeight : 0,
              1
            )"""
        )
    )

    show_headers = config.include_view_headers
    margin = {
        "top": "40px" if show_headers else "12px",
        "bottom": "26px" if show_headers else "12px",
        "left": "12px",
        "right": "12px",
    }

    pdf_kwargs: dict = {
        "print_background": True,
        "margin": margin,
        "display_header_footer": show_headers,
    }
    if show_headers:
        pdf_kwargs["header_template"] = _build_header_template(index, total, view)
        pdf_kwargs["footer_template"] = _build_footer_template()

    if is_mobile:
        page_width_px = 440
        if config.single_page_per_view:
            desired_height = max(915, scroll_height + (76 if show_headers else 30))
            pdf_kwargs["width"] = f"{page_width_px}px"
            pdf_kwargs["height"] = f"{min(desired_height, MAX_PDF_HEIGHT_PX)}px"
        else:
            pdf_kwargs["width"] = f"{page_width_px}px"
            pdf_kwargs["height"] = "915px"
    else:
        scale = 0.76  # 1122px (A4 horizontal) / 0.76 ≈ 1476px ancho de layout desktop
        pdf_kwargs["scale"] = scale
        if config.single_page_per_view:
            desired_height = max(794, int(scroll_height * scale) + (76 if show_headers else 30))
            if desired_height <= MAX_PDF_HEIGHT_PX:
                pdf_kwargs["width"] = "1122px"
                pdf_kwargs["height"] = f"{desired_height}px"
            else:
                pdf_kwargs["format"] = "A4"
                pdf_kwargs["landscape"] = True
        else:
            pdf_kwargs["format"] = "A4"
            pdf_kwargs["landscape"] = True

    return _validate_pdf_chunk(
        page.pdf(**pdf_kwargs),  # type: ignore[attr-defined]
        view.renamed_filename,
    )


def generate_pdf_bytes(
    config: DocumentConfig,
    project_root: Path,
    views: list[ViewItem],
    markdown_files: list[MarkdownItem],
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> bytes:
    """Genera el PDF final uniendo portada/índice/MD y cada vista HTML renderizada por separado."""
    selected_views = [v for v in views if v.included]
    if not selected_views:
        raise RuntimeError("No hay vistas seleccionadas para generar el PDF.")

    selected_mds = [m for m in markdown_files if m.included]
    global_mds = [m for m in selected_mds if m.scope == "global"]

    attached_by_view: dict[str, list[MarkdownItem]] = {}
    attached_count = 0
    for md_item in selected_mds:
        if md_item.scope == "vista" and md_item.view_id:
            attached_by_view.setdefault(md_item.view_id, []).append(md_item)
            attached_count += 1

    def _run_export() -> bytes:
        from playwright.sync_api import sync_playwright

        def _notify_progress(step: int, total: int, message: str) -> None:
            if progress_callback:
                progress_events.put((step, total, message))

        pdf_chunks: list[bytes] = []
        frontmatter_html = build_frontmatter_html(
            config, global_mds, selected_views, attached_md_count=attached_count
        )
        total_steps = (1 if frontmatter_html else 0) + len(selected_views)
        current_step = 0

        with tempfile.TemporaryDirectory(prefix="stitch_pdf_") as tmp_str:
            tmp_dir = Path(tmp_str)
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-dev-shm-usage"],
                )
                context = browser.new_context(device_scale_factor=2)
                page = context.new_page()

                try:
                    if frontmatter_html:
                        current_step += 1
                        if progress_callback:
                            _notify_progress(
                                current_step,
                                total_steps,
                                "Renderizando portada, índice y contexto .md...",
                            )
                        page.set_viewport_size({"width": 1200, "height": 900})
                        doc_pdf = _render_html_file_pdf(
                            page,
                            frontmatter_html,
                            tmp_dir,
                            "frontmatter.html",
                            {
                                "format": "A4",
                                "landscape": config.mode == "web",
                                "print_background": True,
                                "margin": {
                                    "top": "12mm",
                                    "bottom": "12mm",
                                    "left": "12mm",
                                    "right": "12mm",
                                },
                            },
                        )
                        pdf_chunks.append(doc_pdf)

                    total_views = len(selected_views)
                    for idx, view in enumerate(selected_views, start=1):
                        current_step += 1
                        if progress_callback:
                            _notify_progress(
                                current_step,
                                total_steps,
                                f"Renderizando vista {idx}/{total_views}: {view.display_name}...",
                            )

                        if config.include_md and view.id in attached_by_view:
                            note_html = build_view_note_html(
                                view, attached_by_view[view.id], config.mode
                            )
                            page.set_viewport_size({"width": 1200, "height": 900})
                            note_pdf = _render_html_file_pdf(
                                page,
                                note_html,
                                tmp_dir,
                                f"note_{idx:03d}.html",
                                {
                                    "format": "A4",
                                    "landscape": config.mode == "web",
                                    "print_background": True,
                                    "margin": {
                                        "top": "12mm",
                                        "bottom": "12mm",
                                        "left": "12mm",
                                        "right": "12mm",
                                    },
                                },
                            )
                            pdf_chunks.append(note_pdf)

                        view_html = prepare_view_html(view, project_root)
                        view_pdf = _render_view_pdf(
                            page, view, view_html, idx, total_views, config, tmp_dir
                        )
                        pdf_chunks.append(view_pdf)
                finally:
                    context.close()
                    browser.close()

        if not pdf_chunks:
            raise RuntimeError("No se generó ninguna página PDF.")

        writer = PdfWriter()
        for chunk in pdf_chunks:
            writer.append(io.BytesIO(chunk))

        output = io.BytesIO()
        writer.write(output)
        writer.close()
        return output.getvalue()

    progress_events: queue.Queue[tuple[int, int, str]] = queue.Queue()
    return _run_in_dedicated_thread(
        _run_export,
        progress_callback=progress_callback,
        progress_events=progress_events if progress_callback else None,
    )  # type: ignore[return-value]
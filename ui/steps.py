"""Pantallas del flujo guiado paso a paso en Streamlit."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import streamlit as st

from ui.components import format_file_size, render_html_preview

logger = logging.getLogger(__name__)


def render_step_1_load(
    scan_result: Any | None,
    on_scan_zip: Callable[[bytes, str], None],
    on_scan_folder: Callable[[str], None],
    on_next: Callable[[], None],
) -> None:
    st.subheader("Paso 1 · Cargar proyecto, escanear vistas y copiar HTMLs")
    st.write(
        "Sube el archivo `.zip` exportado de Stitch o pega la ruta de la carpeta ya descomprimida. "
        "Cada archivo HTML se copiará a la carpeta `html_reunidos/` renombrado según su carpeta contenedora."
    )

    source_mode = st.radio(
        "¿Cómo quieres cargar el proyecto?",
        options=["Subir archivo .zip", "Usar ruta de carpeta local"],
        horizontal=True,
        key="input_source_mode",
    )

    if source_mode == "Subir archivo .zip":
        uploaded = st.file_uploader(
            "Arrastra o selecciona el .zip de Stitch",
            type=["zip"],
            key="stitch_zip_uploader",
        )
        if st.button("Escanear y copiar HTMLs", type="primary", disabled=uploaded is None):
            assert uploaded is not None
            with st.spinner("Descomprimiendo ZIP, leyendo archivos .md y renombrando HTMLs..."):
                on_scan_zip(uploaded.getvalue(), uploaded.name)
            st.rerun()
    else:
        folder_path = st.text_input(
            "Ruta completa de la carpeta descomprimida",
            placeholder=r"Ejemplo: C:\Users\tu_usuario\Downloads\mi_app_stitch",
            key="stitch_folder_path",
        )
        if st.button("Escanear y copiar HTMLs", type="primary", disabled=not folder_path.strip()):
            with st.spinner("Escaneando subcarpetas, leyendo .md y copiando HTMLs..."):
                on_scan_folder(folder_path.strip())
            st.rerun()

    if scan_result is None:
        return

    st.divider()
    st.success(
        f"Carpeta **`html_reunidos/`** creada correctamente en: `{scan_result.output_dir}`"
    )

    c1, c2, c3 = st.columns(3)
    c1.metric("Vistas HTML copiadas", len(scan_result.views))
    c2.metric("Archivos .md de contexto", len(scan_result.markdown_files))
    c3.metric("Avisos", len(scan_result.warnings))

    if scan_result.warnings:
        with st.expander(f"Ver avisos ({len(scan_result.warnings)})", expanded=True):
            for warn in scan_result.warnings:
                st.warning(warn)

    if scan_result.views:
        st.markdown("#### HTMLs reunidos y renombrados")
        md_lookup = {m.id: m.filename for m in scan_result.markdown_files}
        table_rows = []
        for idx, view in enumerate(scan_result.views, start=1):
            attached = ", ".join(md_lookup.get(mid, mid) for mid in view.attached_md_ids) or "—"
            table_rows.append(
                {
                    "#": idx,
                    "Carpeta original": view.rel_folder,
                    "Archivo original": view.original_filename,
                    "Nuevo nombre en html_reunidos/": view.renamed_filename,
                    ".md asociado": attached,
                    "Estado": "✅ Copiado",
                }
            )
        st.dataframe(table_rows, hide_index=True, use_container_width=True)

    if scan_result.markdown_files:
        with st.expander(
            f"Ver archivos .md de contexto detectados ({len(scan_result.markdown_files)})",
            expanded=False,
        ):
            view_lookup = {v.id: v.display_name for v in scan_result.views}
            md_rows = [
                {
                    "Archivo": md.rel_path,
                    "Título detectado": md.title,
                    "Ubicación en PDF": (
                        "Contexto global"
                        if md.scope == "global"
                        else f"Junto a: {view_lookup.get(md.view_id or '', 'Vista')}"
                    ),
                    "Tamaño": format_file_size(md.size_bytes),
                }
                for md in scan_result.markdown_files
            ]
            st.dataframe(md_rows, hide_index=True, use_container_width=True)

    st.write("")
    if st.button(
        "Continuar al Paso 2 →",
        type="primary",
        disabled=len(scan_result.views) == 0,
    ):
        on_next()
        st.rerun()


def render_step_2_organize(
    scan_result: Any,
    doc_config: dict[str, Any],
    on_move_view: Callable[[int, int], None],
    on_toggle_all_views: Callable[[bool], None],
    on_sort_views_alpha: Callable[[], None],
    on_move_md: Callable[[int, int], None],
    on_build_and_next: Callable[[], None],
    on_back: Callable[[], None],
) -> None:
    st.subheader("Paso 2 · Ordenar vistas, configurar contexto .md y formato")

    with st.container(border=True):
        st.markdown("#### Configuración general del documento")
        col_a, col_b = st.columns([1.4, 1])
        with col_a:
            doc_config["title"] = st.text_input(
                "Título del documento",
                value=doc_config["title"],
                key="cfg_title",
            )
            doc_config["subtitle"] = st.text_input(
                "Subtítulo o descripción (opcional)",
                value=doc_config["subtitle"],
                placeholder="Ejemplo: Flujo v1.0 · Exportado desde Stitch",
                key="cfg_subtitle",
            )
        with col_b:
            mode_label = st.radio(
                "Formato de las vistas",
                options=["Móvil (Vertical)", "Web (Horizontal)"],
                index=0 if doc_config["mode"] == "mobile" else 1,
                key="cfg_mode_radio",
            )
            doc_config["mode"] = "mobile" if mode_label.startswith("Móvil") else "web"

        t1, t2, t3, t4, t5 = st.columns(5)
        doc_config["include_cover"] = t1.checkbox(
            "Portada", value=doc_config["include_cover"], key="cfg_cover"
        )
        doc_config["include_toc"] = t2.checkbox(
            "Índice", value=doc_config["include_toc"], key="cfg_toc"
        )
        doc_config["include_md"] = t3.checkbox(
            "Incluir .md", value=doc_config["include_md"], key="cfg_md"
        )
        doc_config["include_view_headers"] = t4.checkbox(
            "Encabezado por vista",
            value=doc_config["include_view_headers"],
            key="cfg_headers",
        )
        doc_config["single_page_per_view"] = t5.checkbox(
            "1 página larga/vista",
            value=doc_config["single_page_per_view"],
            help="Ajusta el alto de página al contenido de cada pantalla para evitar que se corte a la mitad.",
            key="cfg_single_page",
        )

    if scan_result.markdown_files:
        st.markdown("#### Archivos Markdown (.md) de contexto")
        if not doc_config["include_md"]:
            st.info("Activando «Incluir .md» arriba podrás elegir y ordenar qué archivos se agregan al PDF.")
        else:
            st.caption(
                "Los `.md` globales van en la sección de Contexto del Proyecto; "
                "los que están dentro de una carpeta de vista se colocan junto a su pantalla."
            )
            view_lookup = {v.id: v.display_name for v in scan_result.views}
            total_md = len(scan_result.markdown_files)
            for idx, md in enumerate(scan_result.markdown_files):
                cols = st.columns([0.5, 3.2, 2.2, 0.5, 0.5])
                md.included = cols[0].checkbox(
                    "Incluir",
                    value=md.included,
                    key=f"md_inc_{md.id}",
                    label_visibility="collapsed",
                )
                badge = (
                    "Global"
                    if md.scope == "global"
                    else f"Vista: {view_lookup.get(md.view_id or '', '')}"
                )
                cols[1].markdown(f"**{md.title}**  \n`{md.rel_path}`")
                cols[2].caption(f"📄 {badge} · {format_file_size(md.size_bytes)}")
                if cols[3].button("↑", key=f"md_up_{md.id}", disabled=idx == 0, help="Subir"):
                    on_move_md(idx, idx - 1)
                    st.rerun()
                if cols[4].button("↓", key=f"md_dn_{md.id}", disabled=idx == total_md - 1, help="Bajar"):
                    on_move_md(idx, idx + 1)
                    st.rerun()

    st.markdown("#### Vistas HTML a incluir y orden del flujo")
    bar1, bar2, bar3, _ = st.columns([1.1, 1.2, 1.2, 2.5])
    if bar1.button("Marcar todas"):
        on_toggle_all_views(True)
        st.rerun()
    if bar2.button("Desmarcar todas"):
        on_toggle_all_views(False)
        st.rerun()
    if bar3.button("Orden alfabético"):
        on_sort_views_alpha()
        st.rerun()

    total_views = len(scan_result.views)
    for idx, view in enumerate(scan_result.views):
        cols = st.columns([0.45, 0.45, 2.6, 2.0, 0.45, 0.45])
        view.included = cols[0].checkbox(
            "Incluir",
            value=view.included,
            key=f"view_inc_{view.id}",
            label_visibility="collapsed",
        )
        cols[1].markdown(f"**{idx + 1:02d}**")
        view.display_name = cols[2].text_input(
            "Título visible",
            value=view.display_name,
            key=f"view_title_{view.id}",
            label_visibility="collapsed",
        )
        cols[3].caption(f"`{view.renamed_filename}`  \n{view.rel_folder}/{view.original_filename}")
        if cols[4].button("↑", key=f"view_up_{view.id}", disabled=idx == 0, help="Mover arriba"):
            on_move_view(idx, idx - 1)
            st.rerun()
        if cols[5].button("↓", key=f"view_dn_{view.id}", disabled=idx == total_views - 1, help="Mover abajo"):
            on_move_view(idx, idx + 1)
            st.rerun()

    selected_count = sum(1 for v in scan_result.views if v.included)
    st.divider()
    left, right = st.columns([1, 2])
    with left:
        if st.button("← Volver al Paso 1"):
            on_back()
            st.rerun()
    with right:
        if st.button(
            f"Generar HTML único y ver vista previa ({selected_count} vistas) →",
            type="primary",
            disabled=selected_count == 0,
        ):
            with st.spinner("Consolidando HTML maestro y empotrando recursos locales..."):
                on_build_and_next()
            st.rerun()


def render_step_3_preview_export(
    scan_result: Any,
    doc_config: dict[str, Any],
    consolidated_html: str,
    pdf_bytes: bytes | None,
    pdf_signature: str | None,
    current_signature: str,
    playwright_status: tuple[bool, str],
    on_recheck_playwright: Callable[[], None],
    on_generate_pdf: Callable[[Callable[[int, int, str], None]], None],
    on_prepare_view_preview: Callable[[Any], str],
    on_build_zip_htmls: Callable[[], bytes],
    on_back: Callable[[], None],
    on_restart: Callable[[], None],
) -> None:
    st.subheader("Paso 3 · Vista previa y descarga (HTML y PDF)")

    selected_views = [v for v in scan_result.views if v.included]
    selected_mds = (
        [m for m in scan_result.markdown_files if m.included] if doc_config["include_md"] else []
    )
    mode_label = "Móvil (Vertical)" if doc_config["mode"] == "mobile" else "Web (Horizontal)"
    pw_ready, pw_msg = playwright_status

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Vistas incluidas", len(selected_views))
    m2.metric(".md de contexto", len(selected_mds))
    m3.metric("Formato", mode_label)
    m4.metric("Motor PDF", "Listo" if pw_ready else "Pendiente")

    if not pw_ready:
        warn_col, btn_col = st.columns([4, 1])
        warn_col.warning(f"⚠️ {pw_msg}")
        if btn_col.button("Volver a verificar", use_container_width=True):
            on_recheck_playwright()
            st.rerun()

    with st.container(border=True):
        st.markdown("#### Exportación")
        safe_slug = (
            "".join(
                ch if ch.isalnum() or ch in "-_" else "_"
                for ch in doc_config["title"].strip().lower()
            ).strip("_")
            or "stitch_documento"
        )
        if not selected_views:
            st.warning("Selecciona al menos una vista antes de generar el PDF.")

        dl1, dl2, dl3 = st.columns([1.2, 1.1, 1.2])
        with dl1:
            if st.button(
                "📄 Generar PDF",
                type="primary",
                disabled=not pw_ready or not selected_views,
                use_container_width=True,
            ):
                progress_bar = st.progress(0, text="Iniciando navegador Chromium...")

                def _update_progress(step: int, total: int, message: str) -> None:
                    ratio = min(max(step / max(total, 1), 0.0), 1.0)
                    progress_bar.progress(ratio, text=message)

                try:
                    on_generate_pdf(_update_progress)
                    progress_bar.progress(1.0, text="¡PDF generado con éxito!")
                    st.rerun()
                except Exception as exc:
                    progress_bar.empty()
                    logger.exception("Falló la generación del PDF")
                    st.error(
                        f"Error al generar el PDF ({type(exc).__name__}): {exc}. "
                        "Revisa la terminal para ver el detalle técnico."
                    )

            pdf_is_fresh = pdf_bytes is not None and pdf_signature == current_signature
            if pdf_is_fresh and pdf_bytes is not None:
                st.download_button(
                    f"⬇️ Descargar PDF ({format_file_size(len(pdf_bytes))})",
                    data=pdf_bytes,
                    file_name=f"{safe_slug}.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )
            elif pdf_bytes is not None and not pdf_is_fresh:
                st.caption("La configuración cambió. Vuelve a pulsar **Generar PDF** para actualizar el archivo.")

        with dl2:
            html_bytes = consolidated_html.encode("utf-8")
            st.download_button(
                f"🌐 Descargar HTML único ({format_file_size(len(html_bytes))})",
                data=html_bytes,
                file_name=f"{safe_slug}.html",
                mime="text/html",
                use_container_width=True,
            )

        with dl3:
            if st.button("Preparar .zip de html_reunidos/", use_container_width=True):
                st.session_state["reunidos_zip_cache"] = on_build_zip_htmls()
            zip_cache = st.session_state.get("reunidos_zip_cache")
            if zip_cache:
                st.download_button(
                    f"📦 Descargar html_reunidos.zip ({format_file_size(len(zip_cache))})",
                    data=zip_cache,
                    file_name="html_reunidos.zip",
                    mime="application/zip",
                    use_container_width=True,
                )

    st.markdown("#### Vista previa")
    tab_individual, tab_consolidated = st.tabs(
        ["Vista individual por pantalla", "Documento consolidado completo"]
    )

    with tab_individual:
        if selected_views:
            labels = [
                f"{idx:02d}. {v.display_name} ({v.renamed_filename})"
                for idx, v in enumerate(selected_views, start=1)
            ]
            chosen_label = st.selectbox(
                "Selecciona una vista para inspeccionar:",
                labels,
                key="preview_select",
            )
            chosen_view = selected_views[labels.index(chosen_label)]

            attached_notes = [
                m for m in selected_mds if m.scope == "vista" and m.view_id == chosen_view.id
            ]
            if attached_notes:
                with st.expander(
                    f"Notas .md asociadas a esta vista ({len(attached_notes)})",
                    expanded=True,
                ):
                    for note in attached_notes:
                        st.markdown(f"**`{note.rel_path}`**")
                        st.markdown(note.content)

            preview_html = on_prepare_view_preview(chosen_view)
            render_html_preview(preview_html, mode=doc_config["mode"], height=740, scrollable=True)

    with tab_consolidated:
        st.caption(
            "Previsualización del archivo HTML maestro (portada, índice, contexto .md y cada vista aislada)."
        )
        render_html_preview(consolidated_html, mode="web", height=820, scrollable=True)

    st.divider()
    nav_l, nav_r = st.columns([1, 1])
    with nav_l:
        if st.button("← Volver al Paso 2"):
            on_back()
            st.rerun()
    with nav_r:
        if st.button("🔄 Iniciar nuevo proyecto"):
            on_restart()
            st.rerun()
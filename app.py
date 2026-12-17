"""Punto de entrada Streamlit: conecta la capa de interfaz (ui/) con la lógica pura (core/)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import streamlit as st

from core.file_manager import (
    ScanResult,
    ViewItem,
    build_folder_zip_bytes,
    cleanup_workspace,
    extract_zip_to_workspace,
    scan_and_collect,
)
from core.html_builder import (
    DocumentConfig,
    build_consolidated_html,
    prepare_view_html,
)
from core.pdf_exporter import check_playwright_ready, generate_pdf_bytes
from ui.components import render_app_header, render_stepper
from ui.steps import (
    render_step_1_load,
    render_step_2_organize,
    render_step_3_preview_export,
)

st.set_page_config(
    page_title="Stitch a PDF",
    page_icon="📄",
    layout="wide",
)


def _init_state() -> None:
    defaults: dict[str, Any] = {
        "current_step": 1,
        "max_unlocked_step": 1,
        "temp_workspace_dir": None,
        "scan_result": None,
        "doc_config": {
            "title": "Documentación de vistas Stitch",
            "subtitle": "",
            "mode": "mobile",
            "include_cover": True,
            "include_toc": True,
            "include_md": True,
            "include_view_headers": True,
            "single_page_per_view": True,
        },
        "consolidated_html": "",
        "pdf_bytes": None,
        "pdf_signature": None,
        "reunidos_zip_cache": None,
        "playwright_status": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _cleanup_previous_temp() -> None:
    prev_scan: ScanResult | None = st.session_state.get("scan_result")
    prev_ws = st.session_state.get("temp_workspace_dir")
    if prev_scan and prev_scan.is_temp_workspace and prev_ws:
        cleanup_workspace(prev_ws, is_temp=True)
    st.session_state["temp_workspace_dir"] = None


def _invalidate_generated_outputs() -> None:
    st.session_state["pdf_bytes"] = None
    st.session_state["pdf_signature"] = None


def _reset_widget_keys(prefix: str) -> None:
    for key in list(st.session_state.keys()):
        if key.startswith(prefix):
            del st.session_state[key]


def _apply_new_scan(scan_result: ScanResult, temp_workspace: str | None) -> None:
    st.session_state["temp_workspace_dir"] = temp_workspace
    st.session_state["scan_result"] = scan_result
    st.session_state["doc_config"]["title"] = scan_result.project_name
    st.session_state["consolidated_html"] = ""
    st.session_state["reunidos_zip_cache"] = None
    _invalidate_generated_outputs()
    _reset_widget_keys("view_")
    _reset_widget_keys("md_")
    if "cfg_title" in st.session_state:
        st.session_state["cfg_title"] = scan_result.project_name
    st.session_state["max_unlocked_step"] = 2 if scan_result.views else 1


def _handle_scan_zip(zip_bytes: bytes, zip_name: str) -> None:
    _cleanup_previous_temp()
    try:
        ws_dir, effective_root, project_name = extract_zip_to_workspace(zip_bytes, zip_name)
        result = scan_and_collect(
            effective_root,
            output_folder_name="html_reunidos",
            is_temp_workspace=True,
            project_name=project_name,
        )
        _apply_new_scan(result, str(ws_dir))
    except Exception as exc:
        st.error(f"No se pudo procesar el archivo ZIP: {exc}")


def _handle_scan_folder(folder_path: str) -> None:
    _cleanup_previous_temp()
    try:
        result = scan_and_collect(
            folder_path,
            output_folder_name="html_reunidos",
            is_temp_workspace=False,
        )
        _apply_new_scan(result, None)
    except Exception as exc:
        st.error(f"No se pudo escanear la carpeta: {exc}")


def _build_document_config(raw: dict[str, Any]) -> DocumentConfig:
    return DocumentConfig(
        title=raw["title"].strip() or "Documentación de vistas Stitch",
        subtitle=raw["subtitle"].strip(),
        mode=raw["mode"],
        include_cover=raw["include_cover"],
        include_toc=raw["include_toc"],
        include_md=raw["include_md"],
        include_view_headers=raw["include_view_headers"],
        single_page_per_view=raw["single_page_per_view"],
    )


def _compute_signature(scan_result: ScanResult, raw_config: dict[str, Any]) -> str:
    payload = {
        "config": raw_config,
        "views": [(v.id, v.display_name, v.included) for v in scan_result.views],
        "mds": [(m.id, m.included) for m in scan_result.markdown_files],
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _move_item(items: list[Any], old_idx: int, new_idx: int) -> None:
    if 0 <= old_idx < len(items) and 0 <= new_idx < len(items):
        items[old_idx], items[new_idx] = items[new_idx], items[old_idx]


def _handle_move_view(old_idx: int, new_idx: int) -> None:
    scan_result: ScanResult = st.session_state["scan_result"]
    _move_item(scan_result.views, old_idx, new_idx)
    _invalidate_generated_outputs()


def _handle_toggle_all_views(state: bool) -> None:
    scan_result: ScanResult = st.session_state["scan_result"]
    for view in scan_result.views:
        view.included = state
        st.session_state[f"view_inc_{view.id}"] = state
    _invalidate_generated_outputs()


def _handle_sort_views_alpha() -> None:
    scan_result: ScanResult = st.session_state["scan_result"]
    scan_result.views.sort(key=lambda v: v.display_name.lower())
    _invalidate_generated_outputs()


def _handle_move_md(old_idx: int, new_idx: int) -> None:
    scan_result: ScanResult = st.session_state["scan_result"]
    _move_item(scan_result.markdown_files, old_idx, new_idx)
    _invalidate_generated_outputs()


def _handle_build_and_go_step_3() -> None:
    scan_result: ScanResult = st.session_state["scan_result"]
    config = _build_document_config(st.session_state["doc_config"])
    st.session_state["consolidated_html"] = build_consolidated_html(
        config=config,
        project_root=scan_result.root_dir,
        views=scan_result.views,
        markdown_files=scan_result.markdown_files,
    )
    if st.session_state["playwright_status"] is None:
        st.session_state["playwright_status"] = check_playwright_ready()
    st.session_state["max_unlocked_step"] = 3
    st.session_state["current_step"] = 3


def _handle_recheck_playwright() -> None:
    st.session_state["playwright_status"] = check_playwright_ready()


def _handle_generate_pdf(progress_cb: Any) -> None:
    scan_result: ScanResult = st.session_state["scan_result"]
    raw_config = st.session_state["doc_config"]
    config = _build_document_config(raw_config)
    pdf_data = generate_pdf_bytes(
        config=config,
        project_root=scan_result.root_dir,
        views=scan_result.views,
        markdown_files=scan_result.markdown_files,
        progress_callback=progress_cb,
    )
    st.session_state["pdf_bytes"] = pdf_data
    st.session_state["pdf_signature"] = _compute_signature(scan_result, raw_config)


def _handle_prepare_view_preview(view: ViewItem) -> str:
    scan_result: ScanResult = st.session_state["scan_result"]
    return prepare_view_html(view, scan_result.root_dir)


def _handle_build_zip_htmls() -> bytes:
    scan_result: ScanResult = st.session_state["scan_result"]
    return build_folder_zip_bytes(scan_result.output_dir)


def _handle_restart() -> None:
    _cleanup_previous_temp()
    _reset_widget_keys("view_")
    _reset_widget_keys("md_")
    _reset_widget_keys("cfg_")
    st.session_state["scan_result"] = None
    st.session_state["consolidated_html"] = ""
    st.session_state["reunidos_zip_cache"] = None
    _invalidate_generated_outputs()
    st.session_state["current_step"] = 1
    st.session_state["max_unlocked_step"] = 1


def main() -> None:
    _init_state()
    render_app_header()

    clicked_step = render_stepper(
        current_step=st.session_state["current_step"],
        max_unlocked_step=st.session_state["max_unlocked_step"],
    )
    if clicked_step is not None:
        if clicked_step == 3 and st.session_state["scan_result"] is not None:
            _handle_build_and_go_step_3()
        else:
            st.session_state["current_step"] = clicked_step
        st.rerun()

    step = st.session_state["current_step"]
    scan_result: ScanResult | None = st.session_state["scan_result"]

    if step == 1:
        render_step_1_load(
            scan_result=scan_result,
            on_scan_zip=_handle_scan_zip,
            on_scan_folder=_handle_scan_folder,
            on_next=lambda: st.session_state.update(
                {
                    "current_step": 2,
                    "max_unlocked_step": max(2, st.session_state["max_unlocked_step"]),
                }
            ),
        )
    elif step == 2 and scan_result is not None:
        render_step_2_organize(
            scan_result=scan_result,
            doc_config=st.session_state["doc_config"],
            on_move_view=_handle_move_view,
            on_toggle_all_views=_handle_toggle_all_views,
            on_sort_views_alpha=_handle_sort_views_alpha,
            on_move_md=_handle_move_md,
            on_build_and_next=_handle_build_and_go_step_3,
            on_back=lambda: st.session_state.update({"current_step": 1}),
        )
    elif step == 3 and scan_result is not None:
        raw_cfg = st.session_state["doc_config"]
        current_sig = _compute_signature(scan_result, raw_cfg)
        if st.session_state["playwright_status"] is None:
            st.session_state["playwright_status"] = check_playwright_ready()

        render_step_3_preview_export(
            scan_result=scan_result,
            doc_config=raw_cfg,
            consolidated_html=st.session_state["consolidated_html"],
            pdf_bytes=st.session_state["pdf_bytes"],
            pdf_signature=st.session_state["pdf_signature"],
            current_signature=current_sig,
            playwright_status=st.session_state["playwright_status"],
            on_recheck_playwright=_handle_recheck_playwright,
            on_generate_pdf=_handle_generate_pdf,
            on_prepare_view_preview=_handle_prepare_view_preview,
            on_build_zip_htmls=_handle_build_zip_htmls,
            on_back=lambda: st.session_state.update({"current_step": 2}),
            on_restart=_handle_restart,
        )


if __name__ == "__main__":
    main()
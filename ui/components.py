"""Componentes reutilizables de la interfaz Streamlit."""

from __future__ import annotations

import streamlit as st
import streamlit.components.v1 as components


def render_app_header() -> None:
    st.markdown(
        """
        <div style="
            background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
            color: #f8fafc;
            padding: 1.4rem 1.8rem;
            border-radius: 14px;
            margin-bottom: 1.1rem;
        ">
          <div style="font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.08em; color: #7dd3fc; font-weight: 700;">
            Stitch · HTML Consolidator · PDF
          </div>
          <h1 style="margin: 0.25rem 0 0.3rem; font-size: 1.85rem; color: #ffffff;">
            Empaquetador de Vistas Stitch a PDF
          </h1>
          <p style="margin: 0; color: #cbd5e1; font-size: 0.96rem;">
            Reúne tus pantallas HTML sin colisiones de nombres, incluye tus archivos .md como contexto, previsualiza el resultado y exporta el PDF.
          </p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_stepper(current_step: int, max_unlocked_step: int) -> int | None:
    """Muestra el progreso en 3 pasos y devuelve el paso elegido si el usuario hace clic."""
    steps = [
        (1, "Carga y escaneo"),
        (2, "Orden, .md y formato"),
        (3, "Vista previa y PDF"),
    ]
    cols = st.columns(3)
    target: int | None = None

    for col, (step_num, label) in zip(cols, steps):
        with col:
            if step_num < current_step:
                btn_label = f"✅ {step_num}. {label}"
                btn_type = "secondary"
            elif step_num == current_step:
                btn_label = f"🔵 {step_num}. {label}"
                btn_type = "primary"
            else:
                btn_label = f"⚪ {step_num}. {label}"
                btn_type = "secondary"

            disabled = step_num > max_unlocked_step
            if st.button(
                btn_label,
                key=f"stepper_btn_{step_num}",
                disabled=disabled,
                type=btn_type,
                use_container_width=True,
            ):
                if step_num != current_step:
                    target = step_num

    st.divider()
    return target


def render_html_preview(
    html_content: str,
    mode: str,
    height: int = 740,
    scrollable: bool = True,
) -> None:
    """Muestra una vista previa aislada respetando proporción Móvil o Web."""
    if mode == "mobile":
        _, center, _ = st.columns([1, 1.35, 1])
        with center:
            st.caption("Marco de referencia móvil (~412 px)")
            components.html(html_content, height=height, scrolling=scrollable)
    else:
        st.caption("Vista de ancho completo (Web / Horizontal)")
        components.html(html_content, height=height, scrolling=scrollable)


def format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"
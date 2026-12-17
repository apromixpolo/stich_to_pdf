# stich_to_pdf
Aplicación sencilla que permitirá exportar pdf desde un zip que genera el mismo stich.

# Stitch a PDF

Herramienta en **Python + Streamlit** para reunir las vistas HTML exportadas desde Stitch sin colisiones de nombres, incluir los archivos `.md` como documentación de contexto, previsualizar el resultado y exportarlo como **HTML único** o **PDF** (vía Playwright + Chromium).

## Estructura del proyecto

```text
stitch_to_pdf/
├── app.py                  # Conecta ui/ con core/ y gestiona el estado
├── core/                   # Lógica pura (sin Streamlit)
│   ├── __init__.py
│   ├── file_manager.py     # Descompresión ZIP, lectura de .md, copia/renombrado
│   ├── html_builder.py     # Consolidación HTML maestro, Base64 e integración .md
│   └── pdf_exporter.py     # Renderizado con Playwright/Chromium y unión con pypdf
├── ui/                     # Interfaz visual (solo Streamlit)
│   ├── __init__.py
│   ├── components.py       # Encabezado, stepper y contenedor de vista previa
│   └── steps.py            # Las 3 pantallas del flujo guiado
├── requirements.txt
└── .gitignore

Creado por apromixpolo
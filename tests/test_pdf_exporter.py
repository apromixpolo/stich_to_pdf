import io
import tempfile
import threading
import unittest
from pathlib import Path

from pypdf import PdfReader

from core.file_manager import ViewItem
from core.html_builder import DocumentConfig
from core.pdf_exporter import generate_pdf_bytes


class PdfExporterTests(unittest.TestCase):
    def test_generates_valid_pdf_for_mobile_view(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            html_path = root / "view.html"
            html_path.write_text(
                "<html><body><h1>Prueba PDF</h1><p>Contenido válido.</p></body></html>",
                encoding="utf-8",
            )
            view = ViewItem(
                id="view_1",
                display_name="Prueba",
                folder_name="raiz",
                rel_folder="raiz",
                original_filename="view.html",
                original_path=html_path,
                original_dir=root,
                renamed_filename="view.html",
                copied_path=html_path,
            )

            caller_thread_id = threading.get_ident()
            callback_thread_ids: list[int] = []
            pdf_bytes = generate_pdf_bytes(
                DocumentConfig(title="Prueba", mode="mobile"),
                root,
                [view],
                [],
                progress_callback=lambda *_: callback_thread_ids.append(threading.get_ident()),
            )

        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        self.assertGreater(len(PdfReader(io.BytesIO(pdf_bytes), strict=False).pages), 0)
        self.assertTrue(callback_thread_ids)
        self.assertEqual(callback_thread_ids, [caller_thread_id] * len(callback_thread_ids))

    def test_rejects_export_with_no_selected_views(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            html_path = root / "view.html"
            html_path.write_text("<html><body>Oculta</body></html>", encoding="utf-8")
            view = ViewItem(
                id="view_1",
                display_name="Oculta",
                folder_name="raiz",
                rel_folder="raiz",
                original_filename="view.html",
                original_path=html_path,
                original_dir=root,
                renamed_filename="view.html",
                copied_path=html_path,
                included=False,
            )

            with self.assertRaisesRegex(RuntimeError, "No hay vistas"):
                generate_pdf_bytes(
                    DocumentConfig(title="Prueba"),
                    root,
                    [view],
                    [],
                )


if __name__ == "__main__":
    unittest.main()

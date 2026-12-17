"""Gestión de archivos: descompresión de ZIP, escaneo de HTML/MD y renombrado seguro."""

from __future__ import annotations

import io
import re
import shutil
import tempfile
import unicodedata
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

IGNORED_DIRS = {
    "__macosx",
    ".git",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "node_modules",
    ".idea",
    ".vscode",
    "html_reunidos",
}

IGNORED_FILES = {".ds_store", "thumbs.db"}
HTML_EXTENSIONS = {".html", ".htm"}
MD_EXTENSIONS = {".md", ".markdown"}


@dataclass
class MarkdownItem:
    id: str
    filename: str
    rel_path: str
    abs_path: Path
    title: str
    content: str
    scope: str  # "global" | "vista"
    view_id: str | None = None
    size_bytes: int = 0
    included: bool = True


@dataclass
class ViewItem:
    id: str
    display_name: str
    folder_name: str
    rel_folder: str
    original_filename: str
    original_path: Path
    original_dir: Path
    renamed_filename: str
    copied_path: Path
    included: bool = True
    attached_md_ids: list[str] = field(default_factory=list)


@dataclass
class ScanResult:
    project_name: str
    root_dir: Path
    output_dir: Path
    is_temp_workspace: bool
    views: list[ViewItem] = field(default_factory=list)
    markdown_files: list[MarkdownItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def sanitize_name(value: str) -> str:
    """Convierte un nombre de carpeta o archivo en un slug seguro para rutas."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", ascii_text).strip("_-").lower()
    return cleaned or "vista"


def humanize_name(value: str) -> str:
    """Genera un título legible a partir del nombre de una carpeta o archivo."""
    stem = Path(value).stem if "." in value else value
    spaced = re.sub(r"[_\-]+", " ", stem).strip()
    if not spaced:
        return "Sin título"
    return spaced[0].upper() + spaced[1:]


def _extract_md_title(content: str, fallback_filename: str) -> str:
    """Usa el primer encabezado H1 del Markdown como título, o el nombre de archivo."""
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            heading = stripped[2:].strip()
            if heading:
                return heading
    return humanize_name(fallback_filename)


def _should_ignore_path(rel_path: Path, output_folder_name: str) -> bool:
    ignored_dirs = IGNORED_DIRS | {output_folder_name.lower()}
    for part in rel_path.parts[:-1]:
        lower_part = part.lower()
        if lower_part in ignored_dirs or (lower_part.startswith(".") and lower_part != "."):
            return True
    if rel_path.name.lower() in IGNORED_FILES:
        return True
    if rel_path.name.startswith("._"):
        return True
    return False


def _detect_effective_root(extracted_dir: Path) -> Path:
    """Si el ZIP contiene una única carpeta raíz, entra automáticamente en ella."""
    visible_entries = [
        entry
        for entry in extracted_dir.iterdir()
        if entry.name.lower() not in IGNORED_FILES
        and entry.name.lower() not in IGNORED_DIRS
        and not entry.name.startswith("._")
    ]
    if len(visible_entries) == 1 and visible_entries[0].is_dir():
        return visible_entries[0]
    return extracted_dir


def cleanup_workspace(path: Path | str | None, is_temp: bool) -> None:
    """Elimina un workspace temporal creado por la app sin tocar carpetas locales del usuario."""
    if not is_temp or not path:
        return
    target = Path(path).resolve()
    if target.exists() and target.is_dir():
        shutil.rmtree(target, ignore_errors=True)


def extract_zip_to_workspace(
    zip_bytes: bytes,
    zip_name: str,
    base_temp_dir: Path | None = None,
) -> tuple[Path, Path, str]:
    """Descomprime un ZIP en un directorio temporal seguro.

    Retorna: (workspace_dir, effective_root_dir, project_name)
    """
    parent_dir = base_temp_dir or Path(tempfile.gettempdir()) / "stitch_to_pdf_workspaces"
    parent_dir.mkdir(parents=True, exist_ok=True)

    workspace_dir = parent_dir / uuid.uuid4().hex[:10]
    extract_dir = workspace_dir / "extracted"
    extract_dir.mkdir(parents=True, exist_ok=True)

    extract_resolved = extract_dir.resolve()
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        for member in zf.infolist():
            member_path = Path(member.filename)
            if any(part.lower() == "__macosx" for part in member_path.parts):
                continue
            if member_path.name.lower() in IGNORED_FILES or member_path.name.startswith("._"):
                continue

            destination = (extract_dir / member_path).resolve()
            if not destination.is_relative_to(extract_resolved):
                raise ValueError(f"Ruta insegura detectada dentro del ZIP: {member.filename}")

            if member.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src, open(destination, "wb") as dst:
                    shutil.copyfileobj(src, dst)

    effective_root = _detect_effective_root(extract_dir)
    clean_project = humanize_name(Path(zip_name).stem)
    if effective_root != extract_dir:
        clean_project = humanize_name(effective_root.name)
    return workspace_dir, effective_root, clean_project


def _resolve_unique_filenames(html_entries: list[dict]) -> list[str]:
    """Calcula nombres únicos a partir de la carpeta contenedora evitando colisiones."""
    count_per_dir: dict[Path, int] = {}
    for entry in html_entries:
        count_per_dir[entry["dir"]] = count_per_dir.get(entry["dir"], 0) + 1

    parts_list: list[list[str]] = []
    for entry in html_entries:
        rel_dir: Path = entry["rel_dir"]
        folder_parts = list(rel_dir.parts)
        multiple_in_dir = count_per_dir[entry["dir"]] > 1

        if not folder_parts:
            parts = [entry["path"].stem]
        elif multiple_in_dir:
            parts = folder_parts + [entry["path"].stem]
        else:
            parts = folder_parts
        parts_list.append(parts)

    depths = [
        2 if (count_per_dir[e["dir"]] > 1 and e["rel_dir"].parts) else 1
        for e in html_entries
    ]

    while True:
        groups: dict[str, list[int]] = {}
        for idx, parts in enumerate(parts_list):
            d = min(depths[idx], len(parts))
            candidate = "_".join(sanitize_name(p) for p in parts[-d:])
            groups.setdefault(candidate, []).append(idx)

        escalated = False
        for indices in groups.values():
            if len(indices) > 1:
                for idx in indices:
                    if depths[idx] < len(parts_list[idx]):
                        depths[idx] += 1
                        escalated = True
        if not escalated:
            break

    used: dict[str, int] = {}
    final_names: list[str] = []
    for idx, parts in enumerate(parts_list):
        d = min(depths[idx], len(parts))
        base = "_".join(sanitize_name(p) for p in parts[-d:])
        count = used.get(base, 0)
        if count == 0:
            used[base] = 1
            final_names.append(f"{base}.html")
        else:
            suffix = count + 1
            while f"{base}_{suffix}" in used:
                suffix += 1
            used[base] = suffix
            used[f"{base}_{suffix}"] = 1
            final_names.append(f"{base}_{suffix}.html")

    return final_names


def scan_and_collect(
    root_dir: Path | str,
    output_folder_name: str = "html_reunidos",
    is_temp_workspace: bool = False,
    project_name: str | None = None,
) -> ScanResult:
    """Escanea el proyecto, copia/renombra cada HTML en `html_reunidos/` y lee los `.md`."""
    cleaned_root = str(root_dir).strip().strip('"').strip("'")
    root = Path(cleaned_root).resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"La carpeta no existe o no es un directorio válido: {root}")

    output_dir = root / output_folder_name
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    html_entries: list[dict] = []
    md_paths: list[Path] = []
    dirs_with_files: set[Path] = set()
    dirs_with_html: set[Path] = set()

    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if _should_ignore_path(rel, output_folder_name):
            continue
        if path.is_dir():
            continue

        suffix = path.suffix.lower()
        dirs_with_files.add(path.parent)
        if suffix in HTML_EXTENSIONS:
            rel_dir = rel.parent if str(rel.parent) != "." else Path()
            html_entries.append({"path": path, "dir": path.parent, "rel_dir": rel_dir, "rel": rel})
            dirs_with_html.add(path.parent)
        elif suffix in MD_EXTENSIONS:
            md_paths.append(path)

    warnings: list[str] = []
    resolved_names = _resolve_unique_filenames(html_entries)

    views: list[ViewItem] = []
    views_by_dir: dict[Path, list[ViewItem]] = {}

    for idx, (entry, new_name) in enumerate(zip(html_entries, resolved_names)):
        src_path: Path = entry["path"]
        dst_path = output_dir / new_name
        shutil.copy2(src_path, dst_path)

        rel_dir: Path = entry["rel_dir"]
        folder_name = rel_dir.name if rel_dir.parts else "(raíz)"
        rel_folder = rel_dir.as_posix() if rel_dir.parts else "(raíz)"

        same_folder_count = sum(1 for e in html_entries if e["dir"] == entry["dir"])
        if rel_dir.parts:
            display = " / ".join(humanize_name(p) for p in rel_dir.parts)
            if same_folder_count > 1:
                display = f"{display} — {humanize_name(src_path.stem)}"
        else:
            display = humanize_name(src_path.stem)

        view_id = f"view_{idx}_{sanitize_name(Path(new_name).stem)}"
        view = ViewItem(
            id=view_id,
            display_name=display,
            folder_name=folder_name,
            rel_folder=rel_folder,
            original_filename=src_path.name,
            original_path=src_path,
            original_dir=src_path.parent,
            renamed_filename=new_name,
            copied_path=dst_path,
            included=True,
        )
        views.append(view)
        views_by_dir.setdefault(src_path.parent, []).append(view)

    base_folder_counts: dict[str, int] = {}
    for entry in html_entries:
        key = (
            sanitize_name(entry["rel_dir"].name)
            if entry["rel_dir"].parts
            else sanitize_name(entry["path"].stem)
        )
        base_folder_counts[key] = base_folder_counts.get(key, 0) + 1
    for folder_key, count in base_folder_counts.items():
        if count > 1:
            warnings.append(
                f"Se detectaron {count} vistas con el nombre base '{folder_key}'. "
                "Se usó la ruta padre o un sufijo numérico para evitar sobrescrituras."
            )

    for folder in sorted(dirs_with_files):
        if folder == root or folder in dirs_with_html:
            continue
        non_md_files = [
            f
            for f in folder.iterdir()
            if f.is_file()
            and f.suffix.lower() not in MD_EXTENSIONS
            and f.name.lower() not in IGNORED_FILES
        ]
        if non_md_files:
            rel_f = folder.relative_to(root).as_posix()
            warnings.append(f"La carpeta '{rel_f}' contiene archivos pero no tiene ningún .html.")

    markdown_files: list[MarkdownItem] = []
    for idx, md_path in enumerate(md_paths):
        rel = md_path.relative_to(root)
        content = md_path.read_text(encoding="utf-8", errors="replace")
        title = _extract_md_title(content, md_path.name)
        size_bytes = md_path.stat().st_size
        md_id = f"md_{idx}_{sanitize_name(md_path.stem)}"

        sibling_views = views_by_dir.get(md_path.parent, [])
        if sibling_views:
            target_view = sibling_views[0]
            scope = "vista"
            view_id: str | None = target_view.id
            target_view.attached_md_ids.append(md_id)
        else:
            scope = "global"
            view_id = None

        markdown_files.append(
            MarkdownItem(
                id=md_id,
                filename=md_path.name,
                rel_path=rel.as_posix(),
                abs_path=md_path,
                title=title,
                content=content,
                scope=scope,
                view_id=view_id,
                size_bytes=size_bytes,
                included=True,
            )
        )

    if not views:
        warnings.append("No se encontró ningún archivo .html dentro de la carpeta seleccionada.")

    return ScanResult(
        project_name=project_name or humanize_name(root.name),
        root_dir=root,
        output_dir=output_dir,
        is_temp_workspace=is_temp_workspace,
        views=views,
        markdown_files=markdown_files,
        warnings=warnings,
    )


def build_folder_zip_bytes(folder_path: Path | str) -> bytes:
    """Empaqueta la carpeta `html_reunidos/` en un ZIP en memoria para descarga."""
    folder = Path(folder_path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(folder.rglob("*")):
            if file_path.is_file():
                zf.write(file_path, arcname=file_path.relative_to(folder).as_posix())
    return buffer.getvalue()
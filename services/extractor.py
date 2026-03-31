"""
Extração de conteúdo de arquivos para envio à IA.
Suporta: PDF, DOCX, XLSX, PPTX, TXT, CSV.
"""
import base64
import logging
from pathlib import Path

from config import MAX_TEXT_CHARS, TEXT_EXTENSIONS, IMAGE_EXTENSIONS

logger = logging.getLogger(__name__)


def extract_text(file_path: str) -> str:
    """Extrai texto de um arquivo. Retorna string truncada."""
    path = Path(file_path)
    ext  = path.suffix.lower()
    text = ""

    try:
        if ext == ".pdf":
            text = _extract_pdf(path)
        elif ext in (".docx", ".doc"):
            text = _extract_docx(path)
        elif ext in (".xlsx", ".xls"):
            text = _extract_xlsx(path)
        elif ext in (".pptx", ".ppt"):
            text = _extract_pptx(path)
        elif ext in (".txt", ".md"):
            text = path.read_text(errors="ignore")
        elif ext == ".csv":
            text = path.read_text(errors="ignore")[:MAX_TEXT_CHARS]
        else:
            text = f"[Arquivo sem suporte de extração: {path.name}]"
    except Exception as e:
        logger.warning("Erro ao extrair texto de %s: %s", file_path, e)
        text = f"[Erro de extração: {e}]"

    return text[:MAX_TEXT_CHARS].strip()


def extract_image_base64(file_path: str) -> str:
    """Retorna imagem como base64 para envio ao modelo de visão."""
    with open(file_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def get_file_type(file_path: str) -> str:
    """Retorna 'text', 'image' ou 'unknown'."""
    ext = Path(file_path).suffix.lower()
    if ext in TEXT_EXTENSIONS:
        return "text"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    return "unknown"


# ── helpers privados ──────────────────────────────────────────────────────────

def _extract_pdf(path: Path) -> str:
    import pdfplumber
    pages_text = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            t = page.extract_text()
            if t:
                pages_text.append(t)
            if sum(len(s) for s in pages_text) >= MAX_TEXT_CHARS:
                break
    return "\n".join(pages_text)


def _extract_docx(path: Path) -> str:
    from docx import Document
    doc   = Document(str(path))
    paras = [p.text for p in doc.paragraphs if p.text.strip()]
    return "\n".join(paras)


def _extract_xlsx(path: Path) -> str:
    import openpyxl
    wb    = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    rows  = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            line = " | ".join(str(c) for c in row if c is not None)
            if line.strip():
                rows.append(line)
            if sum(len(r) for r in rows) >= MAX_TEXT_CHARS:
                break
        if sum(len(r) for r in rows) >= MAX_TEXT_CHARS:
            break
    return "\n".join(rows)


def _extract_pptx(path: Path) -> str:
    from pptx import Presentation
    prs   = Presentation(str(path))
    texts = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text.strip():
                texts.append(shape.text)
        if sum(len(t) for t in texts) >= MAX_TEXT_CHARS:
            break
    return "\n".join(texts)

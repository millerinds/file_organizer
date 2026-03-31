from pathlib import Path

BASE_DIR = Path(__file__).parent

# --- Diretórios padrão (sobrescrito pela UI) ---
DEFAULT_SOURCE_DIR = str(Path.home() / "drive_download")
DEFAULT_DEST_DIR   = str(Path.home() / "drive_organized")
INDEFINIDOS_FOLDER = "indefinidos"

# --- Ollama ---
OLLAMA_BASE_URL  = "http://localhost:11434"
TEXT_MODEL       = "deepseek-r1:8b"
VISION_MODEL     = "llama3.2-vision:11b"

# --- Processamento ---
BATCH_SIZE       = 2      # arquivos por lote
MAX_TEXT_CHARS   = 4000   # limite de caracteres enviados à IA
OLLAMA_TIMEOUT   = 120    # segundos por requisição

# --- Extensões ---
TEXT_EXTENSIONS  = {".pdf", ".docx", ".doc", ".xlsx", ".xls",
                    ".txt", ".csv", ".pptx", ".ppt", ".md"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif",
                    ".bmp", ".webp", ".tiff", ".tif"}

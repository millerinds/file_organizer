"""
Orquestrador principal do pipeline de organização.

Pipeline:
  Fase 1  →  rule-based (de-para por nome de pasta normalizado)
  Fase 2  →  IA em lotes (texto→DeepSeek R1, imagens→Llama Vision)
  Fase 3  →  Fallback /indefinidos

Gestão de memória:
  Texto:   todos os arquivos de texto em lotes → unload TEXT_MODEL
  Imagens: todos os arquivos de imagem em lotes → unload VISION_MODEL
  Sequencial para não explodir os 24 GB.
"""
import logging
import shutil
import time
from itertools import islice
from pathlib import Path
from typing import Callable

from config import (BATCH_SIZE, INDEFINIDOS_FOLDER,
                    TEXT_EXTENSIONS, IMAGE_EXTENSIONS)
from services.extractor  import extract_text, extract_image_base64, get_file_type
from services.mapper     import (build_dest_map, rule_based_route,
                                  scan_source, parse_folder_structure)
from services import ollama_client

logger = logging.getLogger(__name__)


def _batched(iterable, n):
    it = iter(iterable)
    while batch := list(islice(it, n)):
        yield batch


class Processor:
    """
    Instanciado por job. Usa broadcast_event para enviar SSE ao frontend.
    """

    def __init__(
        self,
        source_dir:    str,
        dest_dir:      str,
        folder_struct: str,          # texto bruto da UI
        broadcast:     Callable,     # função broadcast_event do app.py
    ):
        self.source_dir    = source_dir
        self.dest_dir      = Path(dest_dir)
        self.folder_list   = parse_folder_structure(folder_struct)
        self.dest_map      = build_dest_map(self.folder_list)
        self.broadcast     = broadcast
        self.stats         = {"rule": 0, "ai_text": 0, "ai_image": 0,
                               "indefinidos": 0, "errors": 0}

    # ── ponto de entrada ──────────────────────────────────────────────────────

    def run(self):
        self._emit("start", message="Iniciando pipeline…")

        all_files = scan_source(self.source_dir)
        if not all_files:
            self._emit("warning", message="Nenhum arquivo encontrado no diretório de origem.")
            self._emit("done", stats=self.stats)
            return

        self._emit("info", message=f"{len(all_files)} arquivo(s) encontrado(s).")

        # ── Fase 1: rule-based ────────────────────────────────────────────────
        unmapped_text   = []
        unmapped_images = []

        for f in all_files:
            dest_folder = rule_based_route(f, self.source_dir, self.dest_map)
            if dest_folder:
                self._move(f, dest_folder, method="rule-based")
                self.stats["rule"] += 1
            else:
                ftype = get_file_type(f)
                if ftype == "text":
                    unmapped_text.append(f)
                elif ftype == "image":
                    unmapped_images.append(f)
                else:
                    # tipo desconhecido → indefinidos
                    self._move(f, INDEFINIDOS_FOLDER, method="unknown-type")
                    self.stats["indefinidos"] += 1

        self._emit("phase", phase=2,
                   message=f"Fase 2 – {len(unmapped_text)} texto(s), "
                           f"{len(unmapped_images)} imagem(ns) para análise IA.")

        # ── Fase 2a: textos com DeepSeek R1 ──────────────────────────────────
        if unmapped_text:
            self._emit("model_load", model="deepseek-r1:8b")
            for batch in _batched(unmapped_text, BATCH_SIZE):
                for fpath in batch:
                    try:
                        self._emit("analyzing", file=fpath, model="deepseek-r1:8b")
                        content     = extract_text(fpath)
                        dest_folder = ollama_client.classify_text(
                            content, self.folder_list
                        )
                        if dest_folder == "indefinidos":
                            self.stats["indefinidos"] += 1
                        else:
                            self.stats["ai_text"] += 1
                        self._move(fpath, dest_folder, method="deepseek-r1:8b")
                    except Exception as e:
                        logger.error("Erro ao processar %s: %s", fpath, e)
                        self._emit("error", file=fpath,
                                   message=f"Erro: {e}")
                        self._move(fpath, INDEFINIDOS_FOLDER, method="error")
                        self.stats["errors"] += 1

            # Descarrega ANTES de carregar o modelo de visão
            self._emit("model_unload", model="deepseek-r1:8b")
            ollama_client.unload_model("deepseek-r1:8b")

        # ── Fase 2b: imagens com Llama 3.2 Vision ─────────────────────────────
        if unmapped_images:
            self._emit("model_load", model="llama3.2-vision:11b")
            for batch in _batched(unmapped_images, BATCH_SIZE):
                for fpath in batch:
                    try:
                        self._emit("analyzing", file=fpath,
                                   model="llama3.2-vision:11b")
                        img_b64     = extract_image_base64(fpath)
                        dest_folder = ollama_client.classify_image(
                            img_b64, self.folder_list
                        )
                        if dest_folder == "indefinidos":
                            self.stats["indefinidos"] += 1
                        else:
                            self.stats["ai_image"] += 1
                        self._move(fpath, dest_folder, method="llama-vision")
                    except Exception as e:
                        logger.error("Erro ao processar %s: %s", fpath, e)
                        self._emit("error", file=fpath, message=f"Erro: {e}")
                        self._move(fpath, INDEFINIDOS_FOLDER, method="error")
                        self.stats["errors"] += 1

            self._emit("model_unload", model="llama3.2-vision:11b")
            ollama_client.unload_model("llama3.2-vision:11b")

        ollama_client.unload_all()
        self._emit("done", stats=self.stats,
                   message="Pipeline concluído!")

    # ── helpers ───────────────────────────────────────────────────────────────

    def _move(self, src: str, dest_folder: str, method: str):
        src_path  = Path(src)
        dest_path = self.dest_dir / dest_folder / src_path.name

        # Evita colisão de nomes
        counter = 1
        original_stem   = dest_path.stem
        original_suffix = dest_path.suffix
        while dest_path.exists():
            dest_path = dest_path.parent / f"{original_stem}_{counter}{original_suffix}"
            counter  += 1

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src_path), str(dest_path))

        self._emit(
            "moved",
            file=src_path.name,
            destination=dest_folder,
            method=method,
            message=f"[{method}] {src_path.name}  →  {dest_folder}/",
        )

    def _emit(self, event_type: str, **kwargs):
        import datetime
        payload = {
            "type":      event_type,
            "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
            **kwargs,
        }
        self.broadcast(payload)
        logger.debug("SSE %s", payload)

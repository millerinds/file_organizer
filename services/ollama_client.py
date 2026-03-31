"""
Gerenciamento do Ollama: carga, descarga e inferência.

CRÍTICO – 24 GB RAM:
  Nunca dois modelos grandes na memória ao mesmo tempo.
  Unload é feito via keep_alive=0 antes de trocar de modelo.
"""
import json
import logging
import re
import time
from typing import Optional

import requests

from config import (OLLAMA_BASE_URL, OLLAMA_TIMEOUT,
                    TEXT_MODEL, VISION_MODEL)

logger = logging.getLogger(__name__)

# Modelo que está carregado no momento (rastreado localmente)
_current_model: Optional[str] = None


# ── carga / descarga ──────────────────────────────────────────────────────────

def unload_model(model: str) -> None:
    """Descarta o modelo da memória (keep_alive=0)."""
    global _current_model
    logger.info("Descarregando modelo %s…", model)
    try:
        requests.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json={"model": model, "keep_alive": 0},
            timeout=30,
        )
    except Exception as e:
        logger.warning("Falha ao descarregar %s: %s", model, e)
    _current_model = None
    time.sleep(1)  # pequena pausa para o Ollama liberar a memória


def ensure_model(model: str) -> None:
    """Garante que apenas este modelo esteja carregado."""
    global _current_model
    if _current_model == model:
        return
    if _current_model is not None:
        unload_model(_current_model)
    logger.info("Carregando modelo %s…", model)
    _current_model = model


def unload_all() -> None:
    """Descarta qualquer modelo carregado (chamado ao final do job)."""
    global _current_model
    if _current_model:
        unload_model(_current_model)


# ── system prompts ─────────────────────────────────────────────────────────────

_TEXT_SYSTEM = """\
Você é um classificador de arquivos corporativos. Analise o conteúdo fornecido.

REGRAS ESTRITAS:
1. Retorne SOMENTE o nome exato de UMA pasta da lista abaixo, sem aspas, sem pontuação extra.
2. Se o conteúdo não se encaixar com confiança ≥ 80% em nenhuma pasta, retorne exatamente: INDEFINIDO
3. Não escreva explicações, raciocínio ou qualquer outro texto além do nome da pasta.

PASTAS DISPONÍVEIS:
{folder_list}
"""

_VISION_SYSTEM = """\
You are a corporate file classifier. Analyze the image provided.

STRICT RULES:
1. Return ONLY the exact name of ONE folder from the list below. No quotes, no punctuation.
2. If the image content does not match any folder with ≥ 80% confidence, return exactly: INDEFINIDO
3. Do not write explanations, reasoning, or any other text besides the folder name.

AVAILABLE FOLDERS:
{folder_list}
"""


# ── inferência ────────────────────────────────────────────────────────────────

def classify_text(content: str, folder_list: list[str]) -> str:
    """Envia texto ao DeepSeek R1 e retorna pasta de destino."""
    ensure_model(TEXT_MODEL)
    folders_str = "\n".join(f"- {f}" for f in folder_list)
    system_msg  = _TEXT_SYSTEM.format(folder_list=folders_str)

    payload = {
        "model":    TEXT_MODEL,
        "messages": [
            {"role": "system",  "content": system_msg},
            {"role": "user",    "content": f"CONTEÚDO DO ARQUIVO:\n{content}"},
        ],
        "stream":     False,
        "keep_alive": "10m",
        "options":    {"temperature": 0.0},
    }
    return _call_chat(payload, folder_list)


def classify_image(image_b64: str, folder_list: list[str]) -> str:
    """Envia imagem ao Llama 3.2 Vision e retorna pasta de destino."""
    ensure_model(VISION_MODEL)
    folders_str = "\n".join(f"- {f}" for f in folder_list)
    system_msg  = _VISION_SYSTEM.format(folder_list=folders_str)

    payload = {
        "model":    VISION_MODEL,
        "messages": [
            {"role": "system", "content": system_msg},
            {
                "role":    "user",
                "content": "Classify this image into one of the listed folders.",
                "images":  [image_b64],
            },
        ],
        "stream":     False,
        "keep_alive": "10m",
        "options":    {"temperature": 0.0},
    }
    return _call_chat(payload, folder_list)


# ── helpers ───────────────────────────────────────────────────────────────────

def _call_chat(payload: dict, folder_list: list[str]) -> str:
    try:
        resp = requests.post(
            f"{OLLAMA_BASE_URL}/api/chat",
            json=payload,
            timeout=OLLAMA_TIMEOUT,
        )
        resp.raise_for_status()
        raw = resp.json()["message"]["content"]
        return _parse_response(raw, folder_list)
    except Exception as e:
        logger.error("Erro na chamada Ollama: %s", e)
        return "indefinidos"


def _parse_response(raw: str, folder_list: list[str]) -> str:
    """Remove <think>…</think> do DeepSeek R1 e valida a pasta."""
    # Strip DeepSeek R1 chain-of-thought
    clean = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    # Pega apenas a primeira linha não-vazia
    for line in clean.splitlines():
        candidate = line.strip().strip('"').strip("'")
        if candidate:
            clean = candidate
            break

    if "INDEFINIDO" in clean.upper():
        return "indefinidos"

    # Correspondência exata (case-insensitive)
    for f in folder_list:
        if f.strip().lower() == clean.lower():
            return f

    # Correspondência parcial como fallback
    for f in folder_list:
        if f.strip().lower() in clean.lower() or clean.lower() in f.strip().lower():
            return f

    logger.warning("Resposta IA não reconhecida: %r  →  indefinidos", clean)
    return "indefinidos"

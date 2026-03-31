"""
Fase 1 – Mapeamento rule-based (de-para por nome de pasta normalizado).
Fase 3 – Fallback para /indefinidos.
"""
import re
import unicodedata
from pathlib import Path


def normalize(name: str) -> str:
    """Normaliza nome de pasta para comparação fuzzy."""
    name = name.lower()
    # Remove acentos
    name = unicodedata.normalize("NFD", name)
    name = "".join(c for c in name if unicodedata.category(c) != "Mn")
    # Remove tudo que não seja letra, dígito ou espaço
    name = re.sub(r"[^a-z0-9\s]", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def build_dest_map(folder_list: list[str]) -> dict[str, str]:
    """
    Constrói mapa:  normalize(pasta_destino) -> nome_original_da_pasta_destino
    Ex: {"escritorio de projetos": "Escritório de Projetos"}
    """
    return {normalize(f): f for f in folder_list}


def rule_based_route(
    source_file: str,
    source_root: str,
    dest_map: dict[str, str],
) -> str | None:
    """
    Tenta mapear pelo nome da pasta-pai do arquivo no source.
    Retorna o nome da pasta de destino ou None se sem correspondência.
    """
    src_path    = Path(source_file)
    src_root    = Path(source_root)

    # Pega todos os componentes do caminho relativo (excluindo o arquivo)
    try:
        rel_parts = src_path.relative_to(src_root).parts[:-1]  # sem o filename
    except ValueError:
        return None

    # Testa do mais específico (subpasta mais profunda) ao mais geral
    for part in reversed(rel_parts):
        key = normalize(part)
        if key in dest_map:
            return dest_map[key]

    return None


def parse_folder_structure(raw_text: str) -> list[str]:
    """
    Converte texto da UI em lista flat de caminhos de destino.

    Entrada esperada (indentação por 2 ou 4 espaços ou tabs):
        Escritório de Projetos
          Projetos Ativos
          Projetos Concluídos
        Financeiro
          Contas a Pagar

    Saída:
        ["Escritório de Projetos",
         "Escritório de Projetos/Projetos Ativos",
         "Escritório de Projetos/Projetos Concluídos",
         "Financeiro",
         "Financeiro/Contas a Pagar"]
    """
    lines  = raw_text.splitlines()
    stack: list[tuple[int, str]] = []   # (indent_level, name)
    result: list[str]            = []

    def indent_of(line: str) -> int:
        stripped = line.lstrip()
        if not stripped:
            return -1
        spaces = len(line) - len(stripped)
        return spaces

    for line in lines:
        name = line.strip()
        if not name:
            continue
        level = indent_of(line)

        # Pop stack até achar nível pai correto
        while stack and stack[-1][0] >= level:
            stack.pop()

        stack.append((level, name))
        path = "/".join(item[1] for item in stack)
        result.append(path)

    # Deduplicar preservando ordem
    seen = set()
    flat = []
    for p in result:
        if p not in seen:
            seen.add(p)
            flat.append(p)

    return flat


def scan_source(source_root: str) -> list[str]:
    """
    Retorna lista de caminhos absolutos de TODOS os arquivos
    dentro de source_root (recursivo).
    """
    root  = Path(source_root)
    files = [str(f) for f in root.rglob("*") if f.is_file()]
    return sorted(files)

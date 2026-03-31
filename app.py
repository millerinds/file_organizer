"""
File Organizer – Backend Flask
"""
import json
import logging
import queue
import threading
from pathlib import Path

from flask import (Flask, Response, jsonify, render_template,
                   request, stream_with_context)

from config import DEFAULT_SOURCE_DIR, DEFAULT_DEST_DIR
from services.mapper    import scan_source, parse_folder_structure
from services.processor import Processor

# ── logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s – %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# ── estado global ─────────────────────────────────────────────────────────────
_job_lock    = threading.Lock()
_job_running = False

# Lista de filas SSE (uma por cliente conectado)
_sse_clients:     list[queue.Queue] = []
_sse_clients_lock = threading.Lock()


# ── broadcast SSE ──────────────────────────────────────────────────────────────

def broadcast(event: dict):
    data = json.dumps(event, ensure_ascii=False)
    with _sse_clients_lock:
        dead = []
        for q in _sse_clients:
            try:
                q.put_nowait(data)
            except queue.Full:
                dead.append(q)
        for q in dead:
            _sse_clients.remove(q)


# ── rotas ─────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html",
                           default_source=DEFAULT_SOURCE_DIR,
                           default_dest=DEFAULT_DEST_DIR)


@app.route("/api/scan", methods=["POST"])
def api_scan():
    """Retorna a árvore de arquivos do diretório de origem."""
    data       = request.get_json(force=True)
    source_dir = data.get("source_dir", DEFAULT_SOURCE_DIR).strip()

    if not Path(source_dir).is_dir():
        return jsonify({"error": f"Diretório não encontrado: {source_dir}"}), 400

    files = scan_source(source_dir)
    tree  = _build_tree(files, source_dir)
    return jsonify({"files": files, "tree": tree, "total": len(files)})


@app.route("/api/parse_structure", methods=["POST"])
def api_parse_structure():
    """Valida e retorna a lista de pastas destino parseada."""
    data   = request.get_json(force=True)
    raw    = data.get("structure", "")
    parsed = parse_folder_structure(raw)
    return jsonify({"folders": parsed, "count": len(parsed)})


@app.route("/api/start", methods=["POST"])
def api_start():
    """Inicia o pipeline de organização em background."""
    global _job_running

    with _job_lock:
        if _job_running:
            return jsonify({"error": "Um job já está em execução."}), 409
        _job_running = True

    data       = request.get_json(force=True)
    source_dir = data.get("source_dir", DEFAULT_SOURCE_DIR).strip()
    dest_dir   = data.get("dest_dir",   DEFAULT_DEST_DIR).strip()
    structure  = data.get("structure",  "").strip()

    if not Path(source_dir).is_dir():
        with _job_lock:
            _job_running = False
        return jsonify({"error": f"Origem não encontrada: {source_dir}"}), 400

    if not structure:
        with _job_lock:
            _job_running = False
        return jsonify({"error": "Estrutura de destino não informada."}), 400

    def _run():
        global _job_running
        try:
            proc = Processor(
                source_dir    = source_dir,
                dest_dir      = dest_dir,
                folder_struct = structure,
                broadcast     = broadcast,
            )
            proc.run()
        except Exception as e:
            logger.exception("Erro no pipeline")
            broadcast({"type": "error", "message": str(e)})
        finally:
            with _job_lock:
                _job_running = False

    threading.Thread(target=_run, daemon=True, name="pipeline").start()
    return jsonify({"status": "started"})


@app.route("/api/status")
def api_status():
    return jsonify({"running": _job_running})


@app.route("/api/events")
def api_events():
    """Server-Sent Events – stream de logs em tempo real."""
    client_q: queue.Queue = queue.Queue(maxsize=500)

    with _sse_clients_lock:
        _sse_clients.append(client_q)

    def generate():
        try:
            while True:
                try:
                    data = client_q.get(timeout=25)
                    yield f"data: {data}\n\n"
                except queue.Empty:
                    # heartbeat para manter a conexão viva
                    yield f"data: {json.dumps({'type':'heartbeat'})}\n\n"
        finally:
            with _sse_clients_lock:
                if client_q in _sse_clients:
                    _sse_clients.remove(client_q)

    return Response(
        stream_with_context(generate()),
        content_type="text/event-stream",
        headers={
            "Cache-Control":   "no-cache",
            "X-Accel-Buffering": "no",
            "Connection":      "keep-alive",
        },
    )


# ── helper: constrói árvore JSON ──────────────────────────────────────────────

def _build_tree(files: list[str], root: str) -> dict:
    tree: dict = {}
    root_path  = Path(root)
    for f in files:
        parts = Path(f).relative_to(root_path).parts
        node  = tree
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = None   # folha = arquivo
    return tree


# ── entrypoint ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5050, threaded=True)

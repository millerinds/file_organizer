/**
 * File Organizer – Frontend
 * SSE para log em tempo real + controle do pipeline.
 */

// ── Referências DOM ───────────────────────────────────────────────────────────
const btnScan      = document.getElementById('btn-scan');
const btnParse     = document.getElementById('btn-parse');
const btnStart     = document.getElementById('btn-start');
const btnClearLog  = document.getElementById('btn-clear-log');
const sourceDir    = document.getElementById('source-dir');
const destDir      = document.getElementById('dest-dir');
const folderStruct = document.getElementById('folder-structure');
const parseResult  = document.getElementById('parse-result');
const fileTree     = document.getElementById('file-tree');
const fileCount    = document.getElementById('file-count');
const logContainer = document.getElementById('log-container');
const statusBadge  = document.getElementById('status-badge');
const statsBar     = document.getElementById('stats-bar');

// stat counters
const sRule  = document.getElementById('s-rule');
const sText  = document.getElementById('s-text');
const sImg   = document.getElementById('s-img');
const sIndef = document.getElementById('s-indef');
const sErr   = document.getElementById('s-err');

// ── Estado local ──────────────────────────────────────────────────────────────
let evtSource    = null;
let isRunning    = false;
let foldersParsed = [];

// ── Escanear diretório de origem ──────────────────────────────────────────────
btnScan.addEventListener('click', async () => {
  const dir = sourceDir.value.trim();
  if (!dir) return alert('Informe o diretório de origem.');

  btnScan.disabled = true;
  btnScan.textContent = '⏳ Escaneando…';
  fileTree.innerHTML = '<em class="muted">Carregando…</em>';

  try {
    const res  = await fetch('/api/scan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_dir: dir }),
    });
    const data = await res.json();

    if (data.error) {
      fileTree.innerHTML = `<span style="color:var(--error)">${escHtml(data.error)}</span>`;
      return;
    }

    fileCount.textContent = `${data.total} arquivo(s)`;
    fileCount.className   = 'badge done';
    renderTree(data.tree, fileTree, '');
    _checkStartReady();
  } catch (e) {
    fileTree.innerHTML = `<span style="color:var(--error)">Erro de conexão: ${e.message}</span>`;
  } finally {
    btnScan.disabled    = false;
    btnScan.textContent = '🔍 Escanear origem';
  }
});

// ── Validar estrutura de pastas ───────────────────────────────────────────────
btnParse.addEventListener('click', async () => {
  const raw = folderStruct.value.trim();
  if (!raw) return alert('Informe a estrutura de pastas.');

  const res  = await fetch('/api/parse_structure', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ structure: raw }),
  });
  const data = await res.json();
  foldersParsed = data.folders || [];

  parseResult.classList.remove('hidden');
  parseResult.innerHTML = `
    <strong style="color:var(--success)">${foldersParsed.length} pasta(s) identificada(s):</strong>
    <ul>${foldersParsed.map(f => `<li>${escHtml(f)}</li>`).join('')}</ul>
  `;
  _checkStartReady();
});

// ── Iniciar pipeline ──────────────────────────────────────────────────────────
btnStart.addEventListener('click', async () => {
  if (isRunning) return;

  const src  = sourceDir.value.trim();
  const dst  = destDir.value.trim();
  const stru = folderStruct.value.trim();

  if (!src || !dst || !stru) {
    return alert('Preencha origem, destino e estrutura de pastas.');
  }

  // Limpa log anterior
  logContainer.innerHTML = '';
  statsBar.classList.add('hidden');
  [sRule, sText, sImg, sIndef, sErr].forEach(el => el.textContent = '0');

  // Conecta SSE ANTES de disparar o job
  _connectSSE();

  const res  = await fetch('/api/start', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ source_dir: src, dest_dir: dst, structure: stru }),
  });
  const data = await res.json();

  if (data.error) {
    alert(`Erro: ${data.error}`);
    _disconnectSSE();
    return;
  }

  _setRunning(true);
});

// ── Limpar log ────────────────────────────────────────────────────────────────
btnClearLog.addEventListener('click', () => {
  logContainer.innerHTML = '<div class="log-entry muted">Log limpo.</div>';
});

// ── SSE ───────────────────────────────────────────────────────────────────────
function _connectSSE() {
  _disconnectSSE();
  evtSource = new EventSource('/api/events');

  evtSource.onmessage = (e) => {
    let payload;
    try { payload = JSON.parse(e.data); } catch { return; }

    if (payload.type === 'heartbeat') return;

    _appendLog(payload);
    _updateStats(payload);

    if (payload.type === 'done' || payload.type === 'error') {
      _setRunning(false);
      if (payload.type === 'done') {
        statusBadge.textContent = 'Concluído';
        statusBadge.className   = 'badge done';
        statsBar.classList.remove('hidden');
      } else {
        statusBadge.textContent = 'Erro';
        statusBadge.className   = 'badge error';
      }
      setTimeout(_disconnectSSE, 3000);
    }
  };

  evtSource.onerror = () => {
    if (!isRunning) _disconnectSSE();
  };
}

function _disconnectSSE() {
  if (evtSource) {
    evtSource.close();
    evtSource = null;
  }
}

// ── Helpers de UI ─────────────────────────────────────────────────────────────
function _setRunning(val) {
  isRunning         = val;
  btnStart.disabled = val;
  if (val) {
    statusBadge.textContent = 'Processando';
    statusBadge.className   = 'badge running';
    btnStart.textContent    = '⏳ Processando…';
  } else {
    btnStart.textContent    = '▶️ Iniciar Organização';
  }
}

function _checkStartReady() {
  btnStart.disabled = !(
    foldersParsed.length > 0 &&
    fileCount.textContent !== ''
  );
}

function _appendLog(p) {
  // Remove placeholder inicial
  const placeholder = logContainer.querySelector('em, .muted');
  if (placeholder && logContainer.children.length === 1) {
    logContainer.innerHTML = '';
  }

  const ts  = (p.timestamp || '').substring(11, 19); // HH:MM:SS
  const msg = _formatMessage(p);

  const entry = document.createElement('div');
  entry.className = `log-entry type-${p.type}`;
  entry.innerHTML = `<span class="ts">${ts}</span><span class="msg">${msg}</span>`;
  logContainer.appendChild(entry);

  // Auto-scroll
  logContainer.scrollTop = logContainer.scrollHeight;
}

function _formatMessage(p) {
  const icons = {
    start:        '🚀',
    phase:        '🔄',
    analyzing:    '🔎',
    moved:        '✅',
    error:        '❌',
    warning:      '⚠️',
    model_load:   '🧠',
    model_unload: '💤',
    done:         '🎉',
    info:         'ℹ️',
  };
  const icon = icons[p.type] || 'ℹ️';
  const text = p.message || `${p.file || ''} → ${p.destination || ''}`;
  return `${icon} ${escHtml(text)}`;
}

function _updateStats(p) {
  if (p.type !== 'done' || !p.stats) return;
  sRule.textContent  = p.stats.rule        || 0;
  sText.textContent  = p.stats.ai_text     || 0;
  sImg.textContent   = p.stats.ai_image    || 0;
  sIndef.textContent = p.stats.indefinidos || 0;
  sErr.textContent   = p.stats.errors      || 0;
  statsBar.classList.remove('hidden');
}

// ── Renderizar árvore de arquivos ─────────────────────────────────────────────
function renderTree(node, container, indent) {
  container.innerHTML = '';
  _renderNode(node, container, 0);
}

function _renderNode(node, container, depth) {
  for (const [key, val] of Object.entries(node)) {
    if (val === null) {
      // arquivo
      const el = document.createElement('div');
      el.className   = 'tree-file';
      el.style.paddingLeft = `${(depth + 1) * 14}px`;
      el.textContent = key;
      container.appendChild(el);
    } else {
      // diretório
      const dir = document.createElement('div');
      dir.className   = 'tree-dir';
      dir.style.paddingLeft = `${depth * 14}px`;
      dir.textContent = `📁 ${key}`;
      container.appendChild(dir);

      const children = document.createElement('div');
      children.className = 'tree-children';
      _renderNode(val, children, depth + 1);
      container.appendChild(children);

      // Toggle collapse
      dir.addEventListener('click', () => {
        children.style.display =
          children.style.display === 'none' ? '' : 'none';
      });
    }
  }
}

// ── Utils ─────────────────────────────────────────────────────────────────────
function escHtml(str) {
  return String(str)
    .replace(/&/g,  '&amp;')
    .replace(/</g,  '&lt;')
    .replace(/>/g,  '&gt;')
    .replace(/"/g,  '&quot;');
}

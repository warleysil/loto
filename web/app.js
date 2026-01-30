
const state = {
  principal: {
    selected: new Set(),
    jogos: [],
    linhas: [],
  },
  salvos: {
    list: [],
    selectedId: null,
    selected: null,
  },
  avancada: {
    concursos: { ids: [], dezenas: [] },
    selectedIndex: -1,
    grupoA: [],
    grupoB: [],
    jogos: [],
    rows: [],
  },
  corrigidor: {
    loteria: "lotofacil",
    concursos: {
      ids: [],
      dezenas: [],
    },
    selectedIndex: -1,
    apostas: [],
    resultado: [],
    lastRows: null,
    summary: "",
    copyText: "",
  },
};

const costTable = {
  15: 3.5,
  16: 56.0,
  17: 476.0,
  18: 2856.0,
  19: 13566.0,
};

function qs(selector) {
  return document.querySelector(selector);
}

function qsa(selector) {
  return Array.from(document.querySelectorAll(selector));
}

function formatCurrency(value) {
  return value.toLocaleString("pt-BR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function formatNum(num) {
  return String(num).padStart(2, "0");
}

function formatNums(nums) {
  return (nums || [])
    .slice()
    .sort((a, b) => a - b)
    .map((n) => formatNum(n))
    .join(" ");
}

function parseNumbers(text, minVal, maxVal) {
  const matches = String(text || "").match(/\d{1,2}/g) || [];
  const nums = matches
    .map((m) => parseInt(m, 10))
    .filter((n) => !Number.isNaN(n) && n >= minVal && n <= maxVal);
  return Array.from(new Set(nums)).sort((a, b) => a - b);
}

function combBigInt(n, k) {
  if (k < 0 || n < k) return 0n;
  let kk = Math.min(k, n - k);
  let result = 1n;
  for (let i = 1; i <= kk; i += 1) {
    result = (result * BigInt(n - kk + i)) / BigInt(i);
  }
  return result;
}

function formatBigInt(value) {
  const raw = value.toString();
  return raw.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

async function postJSON(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload || {}),
  });
  let data;
  try {
    data = await res.json();
  } catch (err) {
    throw new Error("Resposta invalida do servidor.");
  }
  if (!res.ok) {
    throw new Error(data.error || "Erro inesperado.");
  }
  return data;
}

function copyToClipboard(text) {
  if (!text) {
    return Promise.reject(new Error("Nada para copiar."));
  }
  if (navigator.clipboard && window.isSecureContext) {
    return navigator.clipboard.writeText(text);
  }
  const helper = document.createElement("textarea");
  helper.value = text;
  helper.setAttribute("readonly", "");
  helper.style.position = "absolute";
  helper.style.left = "-9999px";
  document.body.appendChild(helper);
  helper.select();
  const ok = document.execCommand("copy");
  document.body.removeChild(helper);
  return ok ? Promise.resolve() : Promise.reject(new Error("Falha ao copiar."));
}

function fallbackCopyPrompt(text) {
  const overlay = qs("#copy-overlay");
  const textarea = qs("#copy-text");
  if (!overlay || !textarea) {
    try {
      window.prompt("Copie manualmente:", text);
    } catch (err) {
      // no-op
    }
    return;
  }
  textarea.value = text;
  overlay.classList.add("active");
  overlay.setAttribute("aria-hidden", "false");
  textarea.focus();
  textarea.select();
}

function initCopyOverlay() {
  const overlay = qs("#copy-overlay");
  const closeBtn = qs("#copy-close");
  if (!overlay || !closeBtn) return;
  const close = () => {
    overlay.classList.remove("active");
    overlay.setAttribute("aria-hidden", "true");
  };
  closeBtn.addEventListener("click", close);
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) close();
  });
}

function safePrompt(message, fallbackValue) {
  try {
    return window.prompt(message, fallbackValue);
  } catch (err) {
    return null;
  }
}

function isQtWebEngine() {
  const ua = navigator.userAgent || "";
  return /QtWebEngine|Qt\//i.test(ua);
}

function setStatus(el, msg, isError = false) {
  const target = typeof el === "string" ? qs(el) : el;
  if (!target) return;
  target.textContent = msg || "";
  target.style.color = isError ? "#b33434" : "";
}

function switchTab(tabId) {
  qsa(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabId);
  });
  qsa(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === tabId);
  });
  const cfgBtn = qs("#config-open");
  if (cfgBtn) {
    cfgBtn.classList.toggle("active", tabId === "config");
  }
}

function initTabs() {
  qsa(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
}

function updateHeroUrl() {
  const target = qs("#hero-url");
  if (!target) return;
  target.textContent = `URL atual: ${window.location.origin}`;
}

function formatDateTime(value) {
  if (!value) return "-";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return parsed.toLocaleString("pt-BR");
}

function normalizeLines(value) {
  if (!value) return [];
  if (Array.isArray(value)) return value.filter(Boolean);
  return String(value).split("\n").filter(Boolean);
}

function buildOutput(sections) {
  const lines = [];
  sections.forEach((section) => {
    const part = normalizeLines(section);
    if (!part.length) return;
    if (lines.length) lines.push("");
    lines.push(...part);
  });
  return lines.join("\n");
}

function renderChipList(el, items, formatter) {
  const target = typeof el === "string" ? qs(el) : el;
  if (!target) return;
  if (!items || !items.length) {
    target.textContent = "-";
    return;
  }
  target.innerHTML = "";
  items.forEach((item) => {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.textContent = formatter ? formatter(item) : formatNum(item);
    target.appendChild(chip);
  });
}

function renderInsights(prefix, data) {
  renderChipList(`#${prefix}-quentes`, data.quentes || []);
  renderChipList(`#${prefix}-frios`, data.frios || []);
  renderChipList(`#${prefix}-mortos`, data.mortos || []);
  renderChipList(`#${prefix}-ultimo`, data.ultimo || []);
}

function buildGrid(containerSelector, min, max, selectedSet, options = {}) {
  const grid = typeof containerSelector === "string" ? qs(containerSelector) : containerSelector;
  if (!grid) return;
  grid.innerHTML = "";
  const maxSelected = options.maxSelected;
  for (let i = min; i <= max; i += 1) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "num-btn";
    btn.textContent = formatNum(i);
    btn.dataset.num = String(i);
    btn.classList.toggle("active", selectedSet.has(i));
    btn.addEventListener("click", () => {
      if (selectedSet.has(i)) {
        selectedSet.delete(i);
        btn.classList.remove("active");
        if (options.onChange) options.onChange(selectedSet);
        return;
      }
      const limit = typeof maxSelected === "function" ? maxSelected() : maxSelected;
      if (limit && selectedSet.size >= limit) {
        if (options.onLimit) options.onLimit(limit);
        return;
      }
      selectedSet.add(i);
      btn.classList.add("active");
      if (options.onChange) options.onChange(selectedSet);
    });
    grid.appendChild(btn);
  }
}

function syncGrid(containerSelector, selectedSet) {
  qsa(`${containerSelector} .num-btn`).forEach((btn) => {
    const num = parseInt(btn.dataset.num, 10);
    btn.classList.toggle("active", selectedSet.has(num));
  });
}

function setSelection(selectedSet, values) {
  selectedSet.clear();
  (values || []).forEach((n) => selectedSet.add(n));
}

function formatJogosLines(jogos) {
  return (jogos || []).map((j) => formatNums(j));
}

function detectLoteriaFromJogos(jogos) {
  return "lotofacil";
}

function pushJogosToCorrigidor(loteria, jogos) {
  if (!jogos || !jogos.length) return;
  const list = state.corrigidor.apostas;
  jogos.forEach((jogo) => {
    if (Array.isArray(jogo) && jogo.length) {
      list.push(jogo.slice());
    }
  });
  state.corrigidor.lastRows = null;
  state.corrigidor.summary = "";
  state.corrigidor.copyText = "";
  renderCorrTable();
  switchTab("corrigidor");
  setStatus("#corr-status", "Jogos recebidos.");
}

function updatePrincipalSummary() {
  const selectedCount = state.principal.selected.size;
  const dezenas = parseInt(qs("#principal-dezenas").value, 10);
  const qtd = Math.max(1, parseInt(qs("#principal-qtd").value, 10) || 1);

  qs("#principal-selected").textContent = `Selecionados: ${selectedCount}`;

  const comb = selectedCount >= dezenas ? combBigInt(selectedCount, dezenas) : 0n;
  qs("#principal-comb").textContent = `Combinacoes (sem filtro): ${formatBigInt(comb)}`;

  const custo = (costTable[dezenas] || 0) * qtd;
  qs("#principal-cost").textContent = `Custo total: R$ ${formatCurrency(custo)}`;
}

function buildPrincipalGrid() {
  buildGrid("#num-grid", 1, 25, state.principal.selected, {
    onChange: updatePrincipalSummary,
  });
}

function clearPrincipalSelection() {
  state.principal.selected.clear();
  syncGrid("#num-grid", state.principal.selected);
  state.principal.jogos = [];
  state.principal.linhas = [];
  qs("#principal-output").textContent = "Nenhum jogo gerado ainda.";
  updatePrincipalSummary();
}

async function gerarPrincipal() {
  setStatus("#principal-status", "Gerando jogos...");
  const dezenas = parseInt(qs("#principal-dezenas").value, 10);
  const qtd = parseInt(qs("#principal-qtd").value, 10) || 1;
  const maxHits = parseInt(qs("#principal-maxhits").value, 10);
  const selected = Array.from(state.principal.selected.values());
  if (selected.length < dezenas) {
    setStatus("#principal-status", "Selecione dezenas suficientes.", true);
    return;
  }

  try {
    const data = await postJSON("/api/principal/generate", {
      dezenas,
      qtd,
      max_acertos: maxHits,
      selected,
    });
    state.principal.jogos = data.jogos || [];
    state.principal.linhas = data.linhas || [];
    if (state.principal.linhas.length > 0) {
      qs("#principal-output").textContent = state.principal.linhas.join("\n");
    } else {
      qs("#principal-output").textContent = "Nenhum jogo gerado com os filtros atuais.";
    }
    qs("#principal-cost").textContent = `Custo total: R$ ${formatCurrency(data.custo || 0)}`;
    setStatus("#principal-status", "Jogos gerados.");
  } catch (err) {
    setStatus("#principal-status", err.message, true);
  }
}

async function gerarPrincipalInteligente() {
  setStatus("#principal-status", "Gerando inteligente...");
  const k = parseInt(qs("#principal-dezenas").value, 10);
  const qtd = parseInt(qs("#principal-qtd").value, 10) || 1;
  const trocaN = parseInt(qs("#principal-troca-n").value, 10) || 3;
  const trocarBlocos = qs("#principal-trocar-blocos").checked;
  const blocos = qs("#principal-blocos").value || "";
  const usaFixas = qs("#principal-usa-fixas").checked;
  const fixas = usaFixas ? parseNumbers(qs("#principal-fixas").value, 1, 25) : [];

  try {
    const data = await postJSON("/api/principal/inteligente", {
      k,
      qtd,
      troca_n: trocaN,
      trocar_blocos: trocarBlocos,
      blocos,
      fixas,
    });
    state.principal.jogos = data.jogos || [];
    state.principal.linhas = data.linhas || [];
    const output = buildOutput([data.header || [], state.principal.linhas]);
    qs("#principal-output").textContent = output || "Nenhum jogo gerado.";
    qs("#principal-cost").textContent = `Custo total: R$ ${formatCurrency(data.custo || 0)}`;
    setStatus("#principal-status", "Jogos gerados.");
  } catch (err) {
    setStatus("#principal-status", err.message, true);
  }
}

async function salvarPrincipal() {
  if (!state.principal.jogos.length) {
    setStatus("#principal-status", "Nenhum jogo para salvar.", true);
    return;
  }
  const descricao = safePrompt(
    "Descricao do conjunto:",
    `${state.principal.jogos.length} jogos de ${state.principal.jogos[0].length} dezenas`
  );
  try {
    const data = await postJSON("/api/principal/salvar", {
      jogos: state.principal.jogos,
      descricao: descricao || undefined,
      modo: "lotofacil",
    });
    setStatus("#principal-status", `Salvo com ID ${data.id || 0}.`);
    carregarSalvos();
  } catch (err) {
    setStatus("#principal-status", err.message, true);
  }
}

function sortearPrincipal() {
  clearPrincipalSelection();
  const size = Math.floor(Math.random() * 11) + 15;
  const pool = Array.from({ length: 25 }, (_, idx) => idx + 1);
  const selected = [];
  while (selected.length < size && pool.length) {
    const idx = Math.floor(Math.random() * pool.length);
    selected.push(pool.splice(idx, 1)[0]);
  }
  setSelection(state.principal.selected, selected);
  syncGrid("#num-grid", state.principal.selected);
  updatePrincipalSummary();
}

function copyPrincipal() {
  const text = qs("#principal-output").textContent;
  if (!text || text.startsWith("Nenhum jogo")) {
    setStatus("#principal-status", "Nenhum jogo para copiar.", true);
    return;
  }
  copyToClipboard(text)
    .then(() => {
      setStatus("#principal-status", "Jogos copiados.");
    })
    .catch((err) => {
      fallbackCopyPrompt(text);
      setStatus("#principal-status", err.message || "Copie manualmente.", true);
    });
}

function enviarParaCorrigidor() {
  if (!state.principal.jogos || state.principal.jogos.length === 0) {
    setStatus("#principal-status", "Gere jogos antes de enviar.", true);
    return;
  }
  pushJogosToCorrigidor("lotofacil", state.principal.jogos);
}

async function carregarInsights(prefix) {
  try {
    const data = await postJSON("/api/insights", { janela: 7 });
    renderInsights(prefix, data);
  } catch (err) {
    const target = prefix === "cfg" ? "#cfg-status" : "#principal-status";
    setStatus(target, err.message, true);
  }
}

function initPrincipal() {
  buildPrincipalGrid();
  updatePrincipalSummary();
  qs("#principal-sortear").addEventListener("click", sortearPrincipal);
  qs("#principal-limpar").addEventListener("click", clearPrincipalSelection);
  qs("#principal-gerar").addEventListener("click", gerarPrincipal);
  qs("#principal-gerar-intel").addEventListener("click", gerarPrincipalInteligente);
  qs("#principal-salvar").addEventListener("click", salvarPrincipal);
  const saveBtn = qs("#principal-save");
  if (saveBtn) saveBtn.addEventListener("click", salvarPrincipal);
  qs("#principal-copy").addEventListener("click", copyPrincipal);
  qs("#principal-send").addEventListener("click", enviarParaCorrigidor);
  qs("#principal-dezenas").addEventListener("change", updatePrincipalSummary);
  qs("#principal-qtd").addEventListener("input", updatePrincipalSummary);
  qs("#principal-insights").addEventListener("click", () => carregarInsights("principal"));
}
async function carregarSalvos() {
  try {
    const data = await postJSON("/api/salvos/list", {});
    state.salvos.list = data.batches || [];
    renderSalvosList();
    setStatus("#salvos-status", "");
  } catch (err) {
    setStatus("#salvos-status", err.message, true);
  }
}

function renderSalvosList() {
  const tbody = qs("#salvos-body");
  tbody.innerHTML = "";
  if (!state.salvos.list.length) {
    qs("#salvos-info").textContent = "Nenhum jogo salvo ainda.";
    return;
  }
  qs("#salvos-info").textContent = `${state.salvos.list.length} conjunto(s) salvos.`;
  state.salvos.list.forEach((batch, idx) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${idx + 1}</td>
      <td>${formatDateTime(batch.criado_em)}</td>
      <td>${batch.descricao || "-"}</td>
      <td>${batch.qtd || 0}</td>
    `;
    tr.addEventListener("click", () => selecionarSalvo(batch));
    if (batch.id === state.salvos.selectedId) {
      tr.classList.add("selected");
    }
    tbody.appendChild(tr);
  });
}

function selecionarSalvo(batch) {
  state.salvos.selected = batch;
  state.salvos.selectedId = batch.id;
  const linhas = (batch.linhas && batch.linhas.length)
    ? batch.linhas
    : formatJogosLines(batch.jogos || []);
  qs("#salvos-preview").textContent = linhas.length ? linhas.join("\n") : "Selecione um conjunto.";
  renderSalvosList();
}

function copySalvos() {
  const text = qs("#salvos-preview").textContent;
  if (!text || text.startsWith("Selecione")) {
    setStatus("#salvos-status", "Selecione um conjunto primeiro.", true);
    return;
  }
  copyToClipboard(text)
    .then(() => {
      setStatus("#salvos-status", "Jogos copiados.");
    })
    .catch((err) => {
      fallbackCopyPrompt(text);
      setStatus("#salvos-status", err.message || "Copie manualmente.", true);
    });
}

function enviarSalvos() {
  const batch = state.salvos.selected;
  if (!batch) {
    setStatus("#salvos-status", "Selecione um conjunto primeiro.", true);
    return;
  }
  const jogos = batch.jogos && batch.jogos.length ? batch.jogos : [];
  const loteria = detectLoteriaFromJogos(jogos);
  pushJogosToCorrigidor(loteria, jogos);
}

async function apagarSalvo() {
  const batch = state.salvos.selected;
  if (!batch) {
    setStatus("#salvos-status", "Selecione um conjunto primeiro.", true);
    return;
  }
  if (!window.confirm(`Apagar conjunto ${batch.id}?`)) return;
  try {
    await postJSON("/api/salvos/delete", { id: batch.id });
    setStatus("#salvos-status", "Conjunto apagado.");
    state.salvos.selected = null;
    state.salvos.selectedId = null;
    qs("#salvos-preview").textContent = "Selecione um conjunto.";
    carregarSalvos();
  } catch (err) {
    setStatus("#salvos-status", err.message, true);
  }
}

function initSalvos() {
  qs("#salvos-refresh").addEventListener("click", carregarSalvos);
  qs("#salvos-copy").addEventListener("click", copySalvos);
  qs("#salvos-send").addEventListener("click", enviarSalvos);
  qs("#salvos-delete").addEventListener("click", apagarSalvo);
  carregarSalvos();
}
function renderAdvTable() {
  const tbody = qs("#adv-table-body");
  tbody.innerHTML = "";
  if (!state.avancada.rows.length) return;
  state.avancada.rows.forEach((row) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${row.idx}</td>
      <td>${row.dezenas}</td>
      <td>${row.a_count}</td>
      <td>${row.b_count}</td>
      <td>${row.soma}</td>
      <td>${row.pares}</td>
      <td>${row.seq_max}</td>
    `;
    tbody.appendChild(tr);
  });
}

function getAvancadaJogos() {
  if (state.avancada.jogos && state.avancada.jogos.length) {
    return state.avancada.jogos;
  }
  if (!state.avancada.rows || !state.avancada.rows.length) {
    return [];
  }
  const jogos = [];
  state.avancada.rows.forEach((row) => {
    const nums = parseNumbers(row.dezenas || "", 1, 25);
    if (nums.length) jogos.push(nums);
  });
  return jogos;
}

function renderAvancadaGrupos() {
  const a = state.avancada.grupoA || [];
  const b = state.avancada.grupoB || [];
  qs("#adv-grupo-a").textContent = a.length ? formatNums(a) : "-";
  qs("#adv-grupo-b").textContent = b.length ? formatNums(b) : "-";
}

function updateAvancadaGrupos() {
  const data = state.avancada.concursos;
  const idx = state.avancada.selectedIndex;
  const dezenas = data.dezenas[idx] || [];
  state.avancada.grupoA = dezenas.slice().sort((a, b) => a - b);
  const setA = new Set(state.avancada.grupoA);
  const grupoB = [];
  for (let n = 1; n <= 25; n += 1) {
    if (!setA.has(n)) grupoB.push(n);
  }
  state.avancada.grupoB = grupoB;
  renderAvancadaGrupos();
}

function renderAvancadaConcursos() {
  const select = qs("#adv-concurso");
  select.innerHTML = "";
  const ids = state.avancada.concursos.ids || [];
  if (!ids.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "-";
    select.appendChild(opt);
    qs("#adv-concurso-info").textContent = "Sem concursos.";
    state.avancada.selectedIndex = -1;
    state.avancada.grupoA = [];
    state.avancada.grupoB = [];
    renderAvancadaGrupos();
    return;
  }
  ids.forEach((id, index) => {
    const opt = document.createElement("option");
    opt.value = String(index);
    opt.textContent = String(id);
    select.appendChild(opt);
  });
  const target = state.avancada.selectedIndex >= 0 ? state.avancada.selectedIndex : ids.length - 1;
  state.avancada.selectedIndex = Math.max(0, Math.min(target, ids.length - 1));
  select.value = String(state.avancada.selectedIndex);
  qs("#adv-concurso-info").textContent = `Concursos: ${ids.length}.`;
  updateAvancadaGrupos();
}

async function carregarAvancadaConcursos() {
  setStatus("#adv-status", "Carregando concursos...");
  try {
    const data = await postJSON("/api/simulador/concursos", {});
    state.avancada.concursos = data;
    renderAvancadaConcursos();
    setStatus("#adv-status", "Concursos carregados.");
  } catch (err) {
    setStatus("#adv-status", err.message, true);
  }
}

async function gerarAvancada() {
  setStatus("#adv-status", "Gerando jogos...");
  const idx = parseInt(qs("#adv-concurso").value, 10);
  if (Number.isNaN(idx) || idx < 0) {
    setStatus("#adv-status", "Selecione um concurso valido.", true);
    return;
  }
  state.avancada.selectedIndex = idx;
  updateAvancadaGrupos();
  const qtd = parseInt(qs("#adv-qtd").value, 10) || 1;
  const seed = parseInt(qs("#adv-seed").value, 10) || 0;
  const aInput = qs("#adv-a-count");
  if (aInput) {
    aInput.value = "7-10";
  }
  const randPct = parseInt(qs("#adv-rand").value, 10) || 0;
  const distMin = parseInt(qs("#adv-dist-min").value, 10) || 0;
  const usarHist = qs("#adv-usa-hist").checked;
  const histMax = parseInt(qs("#adv-hist-max").value, 10) || 13;
  const autoExcluir = qs("#adv-auto-exc").checked;
  const autoExcA = parseInt(qs("#adv-auto-a").value, 10) || 0;
  const autoExcB = parseInt(qs("#adv-auto-b").value, 10) || 0;
  const autoExcRefresh = parseInt(qs("#adv-auto-refresh").value, 10) || 1;
  const excluirA = qs("#adv-exc-a").value || "";
  const excluirB = qs("#adv-exc-b").value || "";
  const excluirBlocos = qs("#adv-exc-blocos").value || "";

  try {
    const data = await postJSON("/api/avancada/gerar", {
      idx,
      qtd,
      seed,
      a_random: true,
      random_pct: randPct,
      dist_min: distMin,
      usar_hist: usarHist,
      hist_max: histMax,
      auto_excluir: autoExcluir,
      auto_exc_a: autoExcA,
      auto_exc_b: autoExcB,
      auto_exc_refresh: autoExcRefresh,
      excluir_a: excluirA,
      excluir_b: excluirB,
      excluir_blocos: excluirBlocos,
    });
    state.avancada.rows = data.rows || [];
    state.avancada.jogos = data.jogos || [];
    if (data.grupo_a) state.avancada.grupoA = data.grupo_a;
    if (data.grupo_b) state.avancada.grupoB = data.grupo_b;
    renderAdvTable();
    renderAvancadaGrupos();
    const msg = data.msg ? ` ${data.msg}` : "";
    setStatus("#adv-status", `${state.avancada.rows.length} jogos gerados.${msg}`);
  } catch (err) {
    setStatus("#adv-status", err.message, true);
  }
}

function copyAvancada() {
  const jogos = getAvancadaJogos();
  if (!jogos.length) {
    setStatus("#adv-status", "Nenhum jogo para copiar.", true);
    return;
  }
  const linhas = formatJogosLines(jogos);
  const text = linhas.join("\n");
  if (isQtWebEngine()) {
    fallbackCopyPrompt(text);
    setStatus("#adv-status", "Copie manualmente (Ctrl+C).");
    return;
  }
  copyToClipboard(text)
    .then(() => {
      setStatus("#adv-status", "Jogos copiados.");
    })
    .catch((err) => {
      fallbackCopyPrompt(text);
      setStatus("#adv-status", err.message || "Copie manualmente.", true);
    });
}

async function salvarAvancada() {
  const jogos = getAvancadaJogos();
  if (!jogos.length) {
    setStatus("#adv-status", "Nenhum jogo para salvar.", true);
    return;
  }
  const descricao = safePrompt(
    "Descricao do conjunto:",
    `${jogos.length} jogos de ${jogos[0].length} dezenas`
  );
  try {
    const data = await postJSON("/api/principal/salvar", {
      jogos,
      descricao: descricao || undefined,
      modo: "lotofacil",
    });
    setStatus("#adv-status", `Salvo com ID ${data.id || 0}.`);
    carregarSalvos();
  } catch (err) {
    setStatus("#adv-status", err.message, true);
  }
}

function initAvancada() {
  qs("#adv-carregar").addEventListener("click", carregarAvancadaConcursos);
  qs("#adv-concurso").addEventListener("change", () => {
    state.avancada.selectedIndex = parseInt(qs("#adv-concurso").value, 10);
    updateAvancadaGrupos();
  });
  qs("#adv-gerar").addEventListener("click", gerarAvancada);
  qs("#adv-copy").addEventListener("click", copyAvancada);
  const advSave = qs("#adv-save");
  if (advSave) advSave.addEventListener("click", salvarAvancada);
  carregarAvancadaConcursos();
}

function currentLot() {
  return "lotofacil";
}

function setCorrSummary(text) {
  const summary = qs("#corr-summary");
  summary.textContent = text || "Resumo: -";
}

function updateCorrigidorPlaceholders() {
  const manual = qs("#corr-manual");
  const text = qs("#corr-text");
  manual.placeholder = "Ex.: 01 02 03 ... (15 numeros)";
  text.placeholder = "Ex.: 01 02 03 ... (15-19 numeros)";
}

function renderConcursos() {
  const select = qs("#corr-concurso");
  const data = state.corrigidor.concursos;
  select.innerHTML = "";
  if (!data.ids.length) {
    select.disabled = true;
    const opt = document.createElement("option");
    opt.textContent = "-";
    opt.value = "";
    select.appendChild(opt);
    qs("#corr-concurso-nums").textContent = "-";
    return;
  }
  data.ids.forEach((id, index) => {
    const opt = document.createElement("option");
    opt.value = String(index);
    opt.textContent = String(id);
    select.appendChild(opt);
  });
  select.disabled = false;
  const idx = state.corrigidor.selectedIndex;
  const targetIndex = idx >= 0 ? idx : data.ids.length - 1;
  state.corrigidor.selectedIndex = targetIndex;
  select.value = String(targetIndex);
  updateConcursoDisplay();
}

function updateConcursoDisplay() {
  const data = state.corrigidor.concursos;
  const select = qs("#corr-concurso");
  const idx = parseInt(select.value, 10);
  const nums = data.dezenas[idx] || [];
  qs("#corr-concurso-nums").textContent = nums.length ? formatNums(nums) : "-";
}

async function carregarConcursosCorrigidor(atualizar) {
  const msg = atualizar ? "Baixando concursos..." : "Carregando concursos...";
  setStatus("#corr-status", msg);
  try {
    const data = await postJSON("/api/corrigidor/concursos", { atualizar: !!atualizar });
    state.corrigidor.concursos = data;
    state.corrigidor.selectedIndex = data.ids.length - 1;
    renderConcursos();
    setStatus("#corr-status", `Concursos carregados: ${data.ids.length}.`);
    qs("#corr-download-info").textContent = `Itens: ${data.ids.length}`;
  } catch (err) {
    setStatus("#corr-status", err.message, true);
  }
}

async function baixarConcursos() {
  return carregarConcursosCorrigidor(true);
}

async function sortearResultado() {
  const seed = parseInt(qs("#corr-seed").value, 10) || 0;
  try {
    const data = await postJSON("/api/corrigidor/sortear", { seed });
    state.corrigidor.resultado = data.resultado;
    qs("#corr-resultado").textContent = `Resultado em uso (aleatorio): ${formatNums(data.resultado)}`;
    qs('input[name="corr-mode"][value="aleatorio"]').checked = true;
  } catch (err) {
    setStatus("#corr-status", err.message, true);
  }
}

function addApostasFromText() {
  const lines = qs("#corr-text").value.split("\n").map((l) => l.trim()).filter(Boolean);
  if (!lines.length) {
    setStatus("#corr-status", "Cole uma ou mais linhas primeiro.", true);
    return;
  }
  let added = 0;
  lines.forEach((line) => {
    const nums = parseNumbers(line, 1, 25);
    if (nums.length >= 15 && nums.length <= 19) {
      state.corrigidor.apostas.push(nums);
      added += 1;
    }
  });
  state.corrigidor.lastRows = null;
  state.corrigidor.summary = "";
  state.corrigidor.copyText = "";
  renderCorrTable();
  if (!added) {
    setStatus("#corr-status", "Nenhuma linha valida para adicionar.", true);
  } else {
    setStatus("#corr-status", `Apostas adicionadas: ${added}.`);
    qs("#corr-text").value = "";
  }
}

function getResultadoFromMode() {
  const mode = qs('input[name="corr-mode"]:checked').value;
  if (mode === "oficial") {
    const data = state.corrigidor.concursos;
    const idx = state.corrigidor.selectedIndex;
    const nums = data.dezenas[idx] || [];
    if (!nums.length) {
      setStatus("#corr-status", "Selecione um concurso valido.", true);
      return null;
    }
    qs("#corr-resultado").textContent = `Resultado em uso: ${formatNums(nums)}`;
    return nums;
  }
  if (mode === "manual") {
    const expected = 15;
    const nums = parseNumbers(
      qs("#corr-manual").value,
      1,
      25
    );
    if (nums.length !== expected) {
      setStatus("#corr-status", `Digite exatamente ${expected} numeros.`, true);
      return null;
    }
    qs("#corr-resultado").textContent = `Resultado em uso (manual): ${formatNums(nums)}`;
    return nums;
  }
  const stored = state.corrigidor.resultado;
  if (!stored || !stored.length) {
    setStatus("#corr-status", "Clique em sortear resultado primeiro.", true);
    return null;
  }
  return stored;
}

async function corrigirApostas() {
  const apostas = state.corrigidor.apostas;
  if (!apostas.length) {
    setStatus("#corr-status", "Adicione apostas primeiro.", true);
    return;
  }
  const resultado = getResultadoFromMode();
  if (!resultado) return;
  setStatus("#corr-status", "Corrigindo...");
  try {
    const data = await postJSON("/api/corrigidor/corrigir", {
      apostas,
      resultado,
    });
    state.corrigidor.lastRows = data.rows || [];
    state.corrigidor.summary = (data.resumo || []).join("\n");
    state.corrigidor.copyText = data.copy_text || "";
    state.corrigidor.resultado = data.resultado || resultado;
    renderCorrTable();
    setStatus("#corr-status", "Correcao concluida.");
  } catch (err) {
    setStatus("#corr-status", err.message, true);
  }
}

function copiarResumo() {
  const text = state.corrigidor.copyText || state.corrigidor.summary;
  if (!text) {
    setStatus("#corr-status", "Rode a correcao antes de copiar.", true);
    return;
  }
  copyToClipboard(text)
    .then(() => {
      setStatus("#corr-status", "Resumo copiado.");
    })
    .catch((err) => {
      fallbackCopyPrompt(text);
      setStatus("#corr-status", err.message || "Copie manualmente.", true);
    });
}

function limparApostas() {
  state.corrigidor.apostas = [];
  state.corrigidor.lastRows = null;
  state.corrigidor.summary = "";
  state.corrigidor.copyText = "";
  renderCorrTable();
  setStatus("#corr-status", "Apostas removidas.");
}

function renderCorrTable() {
  const tbody = qs("#corr-table-body");
  tbody.innerHTML = "";
  const rows = state.corrigidor.lastRows;
  if (rows && rows.length) {
    rows.forEach((row) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${row.idx}</td>
        <td>${row.jogo}</td>
        <td>${row.hits}</td>
        <td>${row.premio}</td>
        <td>${row.acertados}</td>
        <td>${row.faltantes}</td>
      `;
      tbody.appendChild(tr);
    });
  } else {
    state.corrigidor.apostas.forEach((jogo, idx) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${idx + 1}</td>
        <td>${formatNums(jogo)}  (K=${jogo.length})</td>
        <td>-</td>
        <td>-</td>
        <td>-</td>
        <td>-</td>
      `;
      tbody.appendChild(tr);
    });
  }
  setCorrSummary(state.corrigidor.summary);
}

function initCorrigidor() {
  qs("#corr-download").addEventListener("click", baixarConcursos);
  qs("#corr-concurso").addEventListener("change", () => {
    state.corrigidor.selectedIndex = parseInt(qs("#corr-concurso").value, 10);
    updateConcursoDisplay();
  });
  qs("#corr-sortear").addEventListener("click", sortearResultado);
  qs("#corr-add").addEventListener("click", addApostasFromText);
  qs("#corr-corrigir").addEventListener("click", corrigirApostas);
  qs("#corr-copy").addEventListener("click", copiarResumo);
  qs("#corr-clear").addEventListener("click", limparApostas);
  updateCorrigidorPlaceholders();
  renderConcursos();
  renderCorrTable();
  carregarConcursosCorrigidor(false);
}
function setTheme(value) {
  const theme = value === "dark" ? "dark" : "light";
  document.body.dataset.theme = theme;
  const select = qs("#cfg-theme");
  if (select) select.value = theme;
  localStorage.setItem("theme", theme);
}

async function carregarDbStats() {
  try {
    const data = await postJSON("/api/config/db_stats", {});
    qs("#cfg-db-info").textContent = `Concursos no banco: ${data.total || 0} | Ultimo: ${data.ultimo || "-"}`;
  } catch (err) {
    setStatus("#cfg-status", err.message, true);
  }
}

async function atualizarDb() {
  setStatus("#cfg-status", "Atualizando banco...");
  try {
    const data = await postJSON("/api/config/db_update", {});
    qs("#cfg-db-info").textContent = `Concursos no banco: ${data.total || 0} | Ultimo: ${data.ultimo || "-"}`;
    setStatus("#cfg-status", `Atualizado: +${data.added || 0}`);
  } catch (err) {
    setStatus("#cfg-status", err.message, true);
  }
}

async function apagarUltimoDb() {
  setStatus("#cfg-status", "Apagando ultimo...");
  try {
    const data = await postJSON("/api/config/db_delete_last", {});
    setStatus("#cfg-status", `Apagados: ${data.deleted || 0}`);
    carregarDbStats();
  } catch (err) {
    setStatus("#cfg-status", err.message, true);
  }
}

function initConfig() {
  const stored = localStorage.getItem("theme");
  if (stored) {
    setTheme(stored);
  } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
    setTheme("dark");
  }
  qs("#cfg-theme").addEventListener("change", (e) => setTheme(e.target.value));
  qs("#cfg-update").addEventListener("click", atualizarDb);
  qs("#cfg-delete-last").addEventListener("click", apagarUltimoDb);
  qs("#cfg-insights").addEventListener("click", () => carregarInsights("cfg"));
  carregarDbStats();
  carregarInsights("cfg");
  carregarPremiosConfig();
  const saveBtn = qs("#cfg-premios-save");
  if (saveBtn) saveBtn.addEventListener("click", salvarPremiosConfig);
}

async function carregarPremiosConfig() {
  try {
    const data = await postJSON("/api/config/premios_get", {});
    const premios = data.premios || {};
    if (qs("#cfg-premio-11")) qs("#cfg-premio-11").value = premios[11] ?? "";
    if (qs("#cfg-premio-12")) qs("#cfg-premio-12").value = premios[12] ?? "";
    if (qs("#cfg-premio-13")) qs("#cfg-premio-13").value = premios[13] ?? "";
    if (qs("#cfg-premio-14")) qs("#cfg-premio-14").value = premios[14] ?? "";
  } catch (err) {
    setStatus("#cfg-status", err.message, true);
  }
}

async function salvarPremiosConfig() {
  const p11 = parseFloat(qs("#cfg-premio-11")?.value);
  const p12 = parseFloat(qs("#cfg-premio-12")?.value);
  const p13 = parseFloat(qs("#cfg-premio-13")?.value);
  const p14 = parseFloat(qs("#cfg-premio-14")?.value);
  if ([p11, p12, p13, p14].some((v) => Number.isNaN(v) || v < 0)) {
    setStatus("#cfg-status", "Valores de premio invalidos.", true);
    return;
  }
  try {
    await postJSON("/api/config/premios_set", {
      premios: { 11: p11, 12: p12, 13: p13, 14: p14 },
    });
    setStatus("#cfg-status", "Premios atualizados.");
  } catch (err) {
    setStatus("#cfg-status", err.message, true);
  }
}

function initConfigFab() {
  const btn = qs("#config-open");
  if (!btn) return;
  btn.addEventListener("click", () => switchTab("config"));
}

document.addEventListener("DOMContentLoaded", () => {
  initTabs();
  updateHeroUrl();
  initPrincipal();
  initSalvos();
  initAvancada();
  initCorrigidor();
  initConfig();
  initConfigFab();
  initCopyOverlay();
});

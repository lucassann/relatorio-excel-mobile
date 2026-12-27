const STORAGE_KEY = "ir_relatorio_atual_v1";
const IDB_NAME = "ir_relatorio_db_v1";
const IDB_STORE = "kv";
const TOTAL_PHOTO_SLOTS = 12;
const CLIENTS_KEY = "ir_relatorio_clientes_v1";
const EQUIPS_KEY = "ir_relatorio_equipamentos_v1";
const TECH_KEY = "ir_relatorio_tecnico_v1";
const APIKEY_KEY = "ir_gemini_apikey_v1";

const CLIENT_FIELDS = ["cliente", "contato", "depto", "email", "tel_comercial", "tel_celular", "endereco", "cnpj"];
const EQUIP_FIELDS = [
  "cod_produto", "modelo", "serie", "lubrificante", "vazao_cfm",
  "pressao", "potencia", "hrs_totais", "manutencao_realizada", "hrs_ano", "hrs_carga",
];

const TAB_ORDER = ["tab-cliente", "tab-slam", "tab-diag", "tab-horas", "tab-comp", "tab-fim"];

let state = null;
let schema = null;
let lastPdfBlob = null;
let lastPdfUrl = null;
let lastPdfName = "Relatorio.pdf";
let currentDraftId = null;
let sigPads = {};
let extraFotosExpanded = false;
let _saveTimer = null;
const photoLoadingSlots = new Set();

const FIELD_TAB_MAP = {
  numero_atividade: "tab-cliente",
  data: "tab-cliente",
  numero_visita: "tab-cliente",
  tipo_servico: "tab-cliente",
  tipo_cobranca: "tab-cliente",
  prioridade: "tab-cliente",
  cliente: "tab-cliente",
  contato: "tab-cliente",
  depto: "tab-cliente",
  email: "tab-cliente",
  tel_comercial: "tab-cliente",
  tel_celular: "tab-cliente",
  endereco: "tab-cliente",
  cnpj: "tab-cliente",
  cod_produto: "tab-cliente",
  modelo: "tab-cliente",
  serie: "tab-cliente",
  lubrificante: "tab-cliente",
  vazao_cfm: "tab-cliente",
  pressao: "tab-cliente",
  hrs_totais: "tab-cliente",
  manutencao_realizada: "tab-cliente",
  hrs_ano: "tab-cliente",
  potencia: "tab-cliente",
  hrs_carga: "tab-cliente",
  slam_loto_padrao: "tab-slam",
  slam_respostas: "tab-slam",
  horas_estimadas_retorno: "tab-diag",
  motivo_atendimento: "tab-diag",
  estado_inicial: "tab-diag",
  diagnostico_aplicado: "tab-diag",
  servicos_executados: "tab-diag",
  horarios: "tab-horas",
  estado_final: "tab-comp",
  novo_atendimento: "tab-comp",
  enviar_oficina: "tab-comp",
  nome_cliente: "tab-fim",
  nome_tecnico: "tab-fim",
};

function loadSavedTech() {
  try {
    return JSON.parse(localStorage.getItem(TECH_KEY) || "null");
  } catch {
    return null;
  }
}

function stripBinaryFields(data) {
  const clean = {};
  for (const [k, v] of Object.entries(data || {})) {
    if (k === "assinatura_cliente" || k === "assinatura_tecnico") continue;
    if (k === "fotos") {
      clean.fotos = (Array.isArray(v) ? v : []).map((f, idx) => ({
        slot: idx + 1,
        tem_foto: Boolean(f?.image_data),
        legenda: f?.legenda || "",
      }));
      continue;
    }
    clean[k] = v;
  }
  return clean;
}

function mergePatchedState(base, patched) {
  if (!patched || typeof patched !== "object") return base;
  return {
    ...patched,
    fotos: base.fotos,
    assinatura_cliente: base.assinatura_cliente,
    assinatura_tecnico: base.assinatura_tecnico,
  };
}

function formatCnpj(raw) {
  const d = String(raw || "").replace(/\D/g, "").slice(0, 14);
  if (d.length <= 2) return d;
  if (d.length <= 5) return `${d.slice(0, 2)}.${d.slice(2)}`;
  if (d.length <= 8) return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5)}`;
  if (d.length <= 12) return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8)}`;
  return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12)}`;
}

function formatPhone(raw) {
  const d = String(raw || "").replace(/\D/g, "").slice(0, 11);
  if (d.length <= 2) return d ? `(${d}` : "";
  if (d.length <= 6) return `(${d.slice(0, 2)}) ${d.slice(2)}`;
  if (d.length <= 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
  return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
}

function parseLocaleNumber(val) {
  if (val === null || val === undefined) return 0;
  const s = String(val).trim().replace(",", ".");
  if (!s) return 0;
  const n = Number(s);
  return Number.isFinite(n) ? n : 0;
}

function parseHhmmToHours(val) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(val || "").trim());
  if (!m) return null;
  const h = Number(m[1]);
  const mn = Number(m[2]);
  if (h < 0 || h > 24 || mn < 0 || mn >= 60) return null;
  return h + mn / 60;
}

function calcElapsedHours(startStr, endStr) {
  const a = parseHhmmToHours(startStr);
  const b = parseHhmmToHours(endStr);
  if (a === null || b === null) return 0;
  let diff = b - a;
  if (diff < 0) diff += 24;
  return diff;
}

function formatHoursPt(val) {
  return `${val.toFixed(2).replace(".", ",")} h`;
}

function formatBrl(val) {
  return val.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

function emptyHorarioRow(dateStr) {
  return {
    data: dateStr || new Date().toISOString().slice(0, 10),
    km_ida: "",
    km_volta: "",
    ida_extra_saida: "",
    ida_extra_chegada: "",
    ida_norm_saida: "",
    ida_norm_chegada: "",
    exec_norm_inicio: "",
    exec_norm_termino: "",
    exec_extra_inicio: "",
    exec_extra_termino: "",
    volta_norm_saida: "",
    volta_norm_chegada: "",
    volta_extra_saida: "",
    volta_extra_chegada: "",
    ad_noturno: "",
  };
}

function openAppDb() {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === "undefined") return reject(new Error("IndexedDB unavailable"));
    const req = indexedDB.open(IDB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(IDB_STORE)) db.createObjectStore(IDB_STORE);
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function idbGet(key) {
  try {
    const db = await openAppDb();
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, "readonly");
      const req = tx.objectStore(IDB_STORE).get(key);
      req.onsuccess = () => resolve(req.result ?? null);
      req.onerror = () => reject(req.error);
    });
  } catch {
    return null;
  }
}

async function idbSet(key, value) {
  try {
    const db = await openAppDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, "readwrite");
      const req = tx.objectStore(IDB_STORE).put(value, key);
      req.onsuccess = () => resolve();
      req.onerror = () => reject(req.error);
    });
    return true;
  } catch {
    return false;
  }
}

function normalizeFotos(targetState = state) {
  if (!targetState) return;
  const arr = Array.isArray(targetState.fotos) ? targetState.fotos.slice(0, TOTAL_PHOTO_SLOTS) : [];
  while (arr.length < TOTAL_PHOTO_SLOTS) arr.push({ image_data: "", legenda: "" });
  targetState.fotos = arr.map((f) => ({
    image_data: f?.image_data || "",
    legenda: f?.legenda || "",
  }));
}

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function showToast(msg, ms = 2600) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), ms);
}

function saveLocal(immediate = false) {
  refreshMissingCount();
  updateHorasResumo();
  const persist = async () => {
    const ok = await idbSet(STORAGE_KEY, state);
    if (!ok) {
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
      } catch (e) {
        console.warn("Armazenamento cheio:", e);
      }
    }
  };
  clearTimeout(_saveTimer);
  if (immediate) {
    persist();
  } else {
    _saveTimer = setTimeout(persist, 120);
  }
}

async function apiPost(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const txt = await res.text();
    let msg = txt || `Erro HTTP ${res.status}`;
    try {
      const parsed = JSON.parse(txt);
      if (parsed && typeof parsed.error === "string" && parsed.error.trim()) {
        msg = parsed.error;
      }
    } catch {}
    throw new Error(msg);
  }
  return res;
}

function switchTab(tabId) {
  $$(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
  $$(".panel").forEach((p) => p.classList.toggle("active", p.id === tabId));
  const activeBtn = $(`.tab-btn[data-tab="${tabId}"]`);
  if (activeBtn) activeBtn.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
  window.scrollTo({ top: 0, behavior: "smooth" });
  updateBottomButtons();
  if (tabId === "tab-fim") {
    requestAnimationFrame(() => {
      sigPads.cliente?.resize();
      sigPads.tecnico?.resize();
    });
  }
}

function updateBottomButtons() {
  const cur = $(".panel.active")?.id || TAB_ORDER[0];
  const idx = TAB_ORDER.indexOf(cur);
  $("#btn-prev").disabled = idx <= 0;
  $("#btn-prev").style.opacity = idx <= 0 ? "0.45" : "1";
  $("#btn-next").textContent = idx >= TAB_ORDER.length - 1 ? "📄 Gerar PDF" : "Próximo →";
}

function populateSelects() {
  const selLub = $("#sel-lubrificante");
  selLub.innerHTML = "";
  [...schema.lubrificantes, "Outro"].forEach((opt) => {
    const o = document.createElement("option");
    o.value = opt;
    o.textContent = opt;
    selLub.appendChild(o);
  });

  const selMan = $("#sel-manutencao");
  selMan.innerHTML = '<option value="">-- Selecione --</option>';
  schema.manutencoes.forEach((opt) => {
    const o = document.createElement("option");
    o.value = opt;
    o.textContent = opt === "Outro" ? "Outro" : `${opt} horas`;
    selMan.appendChild(o);
  });
}

function syncQuickChips() {
  $$("[data-quick-field]").forEach((chip) => {
    const field = chip.dataset.quickField;
    const val = chip.dataset.quickVal;
    const active = (state?.[field] || "").trim().toLowerCase() === val.toLowerCase();
    chip.classList.toggle("active", active);
  });
}

function updateHorasResumo() {
  const card = $("#horas-resumo-card");
  if (!card || !state) return;
  const list = state.horarios || [];
  let sumKm = 0;
  let dNorm = 0;
  let dExtra = 0;
  let eNorm = 0;
  let eExtra = 0;
  let adNot = 0;

  list.forEach((h) => {
    sumKm += parseLocaleNumber(h.km_ida) + parseLocaleNumber(h.km_volta);
    dNorm += calcElapsedHours(h.ida_norm_saida, h.ida_norm_chegada) + calcElapsedHours(h.volta_norm_saida, h.volta_norm_chegada);
    dExtra += calcElapsedHours(h.ida_extra_saida, h.ida_extra_chegada) + calcElapsedHours(h.volta_extra_saida, h.volta_extra_chegada);
    eNorm += calcElapsedHours(h.exec_norm_inicio, h.exec_norm_termino);
    eExtra += calcElapsedHours(h.exec_extra_inicio, h.exec_extra_termino);
    adNot += parseLocaleNumber(h.ad_noturno);
  });

  const desp = state.despesas || {};
  let totalDesp =
    parseLocaleNumber(desp.passagem_aerea) +
    parseLocaleNumber(desp.hotel) +
    parseLocaleNumber(desp.aluguel) +
    parseLocaleNumber(desp.taxi) +
    parseLocaleNumber(desp.refeicao) +
    parseLocaleNumber(desp.pedagio);
  (desp.outros || []).forEach((it) => {
    totalDesp += parseLocaleNumber(it?.valor);
  });

  $("#resumo-dias-pill").textContent = `${list.length} ${list.length === 1 ? "dia" : "dias"}`;
  $("#sum-km").textContent = `${Number.isInteger(sumKm) ? sumKm : sumKm.toFixed(1).replace(".", ",")} km`;
  $("#sum-desloc").textContent = formatHoursPt(dNorm + dExtra);
  $("#sum-exec").textContent = formatHoursPt(eNorm + eExtra);
  $("#sum-desp").textContent = formatBrl(totalDesp);
  $("#sum-breakdown").textContent =
    `Desloc. Normal: ${formatHoursPt(dNorm)} • Extra: ${formatHoursPt(dExtra)} | ` +
    `Exec. Normal: ${formatHoursPt(eNorm)} • Extra: ${formatHoursPt(eExtra)} | ` +
    `Ad. Not.: ${formatHoursPt(adNot)}`;
}

function syncFieldsToUI() {
  $$("[data-field]").forEach((el) => {
    const k = el.dataset.field;
    let val = state[k] ?? "";
    if (el.dataset.mask === "cnpj") val = formatCnpj(val);
    else if (el.dataset.mask === "phone") val = formatPhone(val);
    el.value = val;
  });
  syncQuickChips();

  // Lubricant select + custom
  const lub = state.lubrificante || "";
  const isKnown = schema.lubrificantes.includes(lub);
  if (isKnown || !lub) {
    $("#sel-lubrificante").value = lub || "Ultra Coolant";
    $("#wrap-lub-outro").style.display = "none";
  } else {
    $("#sel-lubrificante").value = "Outro";
    $("#wrap-lub-outro").style.display = "block";
    $("#inp-lub-outro").value = lub;
  }

  // LOTO
  $$("[data-loto]").forEach((btn) => {
    const active = state.slam_loto_padrao === btn.dataset.loto;
    btn.classList.toggle("active-SIM", active);
  });

  // Despesas
  const desp = state.despesas || {};
  $$("[data-desp]").forEach((el) => {
    el.value = desp[el.dataset.desp] ?? "";
  });

  renderSlamQuestions();
  renderPecas("pecas_aplicadas", "#pecas-aplicadas-list");
  renderPecas("pecas_recomendadas", "#pecas-recomendadas-list");
  renderHorarios();
  renderOutrosDesp();
  renderLiberacoes();
  renderFotos();
  sigPads.cliente?.loadDataUrl(state.assinatura_cliente || "");
  sigPads.tecnico?.loadDataUrl(state.assinatura_tecnico || "");
  refreshMissingCount();
  updateHorasResumo();
}

function renderSlamQuestions() {
  const container = $("#slam-sections-container");
  container.innerHTML = "";
  const groups = {};
  schema.slam_questions.forEach((q) => {
    groups[q.section] = groups[q.section] || [];
    groups[q.section].push(q);
  });

  Object.entries(groups).forEach(([secName, items]) => {
    const card = document.createElement("div");
    card.className = "card";
    card.innerHTML = `<h3 class="card-title">${escapeHtml(secName)}</h3>`;
    items.forEach((q) => {
      const val = (state.slam_respostas && state.slam_respostas[q.id]) || "";
      const row = document.createElement("div");
      row.className = "slam-item";
      row.dataset.slamRow = q.id;
      row.innerHTML = `
        <div class="slam-q"><strong>${escapeHtml(q.num)}</strong>${escapeHtml(q.text)}</div>
        <div class="seg-group">
          <button type="button" class="seg-btn ${val === "NA" ? "active-NA" : ""}" data-qid="${escapeHtml(q.id)}" data-ans="NA">NA</button>
          <button type="button" class="seg-btn ${val === "SIM" ? "active-SIM" : ""}" data-qid="${escapeHtml(q.id)}" data-ans="SIM">SIM</button>
          <button type="button" class="seg-btn ${val === "NAO" ? "active-NAO" : ""}" data-qid="${escapeHtml(q.id)}" data-ans="NAO">NÃO</button>
        </div>
      `;
      card.appendChild(row);
    });
    container.appendChild(card);
  });

  $$("[data-qid]", container).forEach((btn) => {
    btn.addEventListener("click", () => {
      const qid = btn.dataset.qid;
      const ans = btn.dataset.ans;
      state.slam_respostas = state.slam_respostas || {};
      const next = state.slam_respostas[qid] === ans ? "" : ans;
      state.slam_respostas[qid] = next;
      const group = btn.closest(".seg-group");
      if (group) {
        $$(".seg-btn", group).forEach((b) => {
          b.classList.toggle("active-NA", b.dataset.ans === "NA" && next === "NA");
          b.classList.toggle("active-SIM", b.dataset.ans === "SIM" && next === "SIM");
          b.classList.toggle("active-NAO", b.dataset.ans === "NAO" && next === "NAO");
        });
      }
      saveLocal();
    });
  });
}

function renderPecas(listKey, selector) {
  const root = $(selector);
  const items = state[listKey] || [];
  root.innerHTML = items.length ? "" : '<p class="hint">Nenhuma peça adicionada.</p>';
  items.forEach((item, idx) => {
    const div = document.createElement("div");
    div.className = "item-row";
    div.innerHTML = `
      <div class="item-row-head">
        <span>Peça #${idx + 1}</span>
        <button type="button" class="btn btn-sm btn-outline" data-del="${idx}">Remover</button>
      </div>
      <div class="parts-grid">
        <div class="field"><label>Nº Peça</label><input type="text" data-k="codigo" value="${escapeHtml(item.codigo || "")}" placeholder="Código" /></div>
        <div class="field"><label>Descrição</label><input type="text" data-k="descricao" value="${escapeHtml(item.descricao || "")}" placeholder="Descrição" /></div>
        <div class="field"><label>Qtd</label><input type="number" step="any" inputmode="decimal" data-k="qtd" value="${escapeHtml(item.qtd || "")}" placeholder="1" /></div>
      </div>
    `;
    $("[data-del]", div).addEventListener("click", () => {
      const hasData = (item.codigo || "").trim() || (item.descricao || "").trim();
      if (hasData && !confirm(`Remover a Peça #${idx + 1}${item.descricao ? ` (${item.descricao})` : ""}?`)) return;
      state[listKey].splice(idx, 1);
      saveLocal();
      renderPecas(listKey, selector);
    });
    $$("input[data-k]", div).forEach((inp) => {
      inp.addEventListener("input", () => {
        state[listKey][idx][inp.dataset.k] = inp.value;
        saveLocal();
      });
    });
    root.appendChild(div);
  });
}

function renderHorarios() {
  const root = $("#horarios-list");
  const list = state.horarios || [];
  root.innerHTML = "";
  list.forEach((h, idx) => {
    const div = document.createElement("div");
    div.className = "item-row";
    const hasExtras = Boolean(
      h.ida_extra_saida || h.ida_extra_chegada || h.exec_extra_inicio ||
      h.exec_extra_termino || h.volta_extra_saida || h.volta_extra_chegada || h.ad_noturno
    );
    div.innerHTML = `
      <div class="item-row-head">
        <span>Dia #${idx + 1}</span>
        ${list.length > 1 ? `<button type="button" class="btn btn-sm btn-outline" data-del="${idx}">Remover</button>` : ""}
      </div>
      <div class="grid-3">
        <div class="field"><label>Data</label><input type="date" data-hk="data" value="${escapeHtml(h.data || "")}" /></div>
        <div class="field"><label>KM Ida</label><input type="number" step="0.1" inputmode="decimal" data-hk="km_ida" value="${escapeHtml(h.km_ida || "")}" placeholder="0" /></div>
        <div class="field"><label>KM Volta</label><input type="number" step="0.1" inputmode="decimal" data-hk="km_volta" value="${escapeHtml(h.km_volta || "")}" placeholder="0" /></div>
      </div>
      <div class="time-grid">
        <div class="field"><label>Ida Normal Saída</label><input type="time" data-hk="ida_norm_saida" value="${escapeHtml(h.ida_norm_saida || "")}" /></div>
        <div class="field"><label>Ida Normal Chegada</label><input type="time" data-hk="ida_norm_chegada" value="${escapeHtml(h.ida_norm_chegada || "")}" /></div>
        <div class="field"><label>Execução Normal Início</label><input type="time" data-hk="exec_norm_inicio" value="${escapeHtml(h.exec_norm_inicio || "")}" /></div>
        <div class="field"><label>Execução Normal Término</label><input type="time" data-hk="exec_norm_termino" value="${escapeHtml(h.exec_norm_termino || "")}" /></div>
        <div class="field"><label>Volta Normal Saída</label><input type="time" data-hk="volta_norm_saida" value="${escapeHtml(h.volta_norm_saida || "")}" /></div>
        <div class="field"><label>Volta Normal Chegada</label><input type="time" data-hk="volta_norm_chegada" value="${escapeHtml(h.volta_norm_chegada || "")}" /></div>
      </div>
      <details style="margin-top:6px;" ${hasExtras ? "open" : ""}>
        <summary style="font-size:12px;font-weight:600;color:#2563eb;cursor:pointer;">+ Horários Extras e Ad. Noturno (se houver)</summary>
        <div class="time-grid" style="margin-top:8px;">
          <div class="field"><label>Ida Extra Saída</label><input type="time" data-hk="ida_extra_saida" value="${escapeHtml(h.ida_extra_saida || "")}" /></div>
          <div class="field"><label>Ida Extra Chegada</label><input type="time" data-hk="ida_extra_chegada" value="${escapeHtml(h.ida_extra_chegada || "")}" /></div>
          <div class="field"><label>Exec. Extra Início</label><input type="time" data-hk="exec_extra_inicio" value="${escapeHtml(h.exec_extra_inicio || "")}" /></div>
          <div class="field"><label>Exec. Extra Término</label><input type="time" data-hk="exec_extra_termino" value="${escapeHtml(h.exec_extra_termino || "")}" /></div>
          <div class="field"><label>Volta Extra Saída</label><input type="time" data-hk="volta_extra_saida" value="${escapeHtml(h.volta_extra_saida || "")}" /></div>
          <div class="field"><label>Volta Extra Chegada</label><input type="time" data-hk="volta_extra_chegada" value="${escapeHtml(h.volta_extra_chegada || "")}" /></div>
          <div class="field"><label>Ad. Noturno (hrs)</label><input type="number" step="0.5" inputmode="decimal" data-hk="ad_noturno" value="${escapeHtml(h.ad_noturno || "")}" placeholder="0" /></div>
        </div>
      </details>
    `;
    const delBtn = $("[data-del]", div);
    if (delBtn) {
      delBtn.addEventListener("click", () => {
        if (!confirm(`Remover o Dia #${idx + 1}?`)) return;
        state.horarios.splice(idx, 1);
        saveLocal();
        renderHorarios();
      });
    }
    $$("[data-hk]", div).forEach((inp) => {
      inp.addEventListener("input", () => {
        state.horarios[idx][inp.dataset.hk] = inp.value;
        saveLocal();
      });
    });
    root.appendChild(div);
  });
}

function renderOutrosDesp() {
  const root = $("#outros-desp-list");
  state.despesas = state.despesas || {};
  state.despesas.outros = state.despesas.outros || [
    { descricao: "1", valor: "" },
    { descricao: "2", valor: "" },
    { descricao: "3", valor: "" },
    { descricao: "4", valor: "" },
  ];
  root.innerHTML = "";
  state.despesas.outros.forEach((it, idx) => {
    const row = document.createElement("div");
    row.className = "grid-2";
    row.innerHTML = `
      <div class="field"><input type="text" data-ok="descricao" value="${escapeHtml(it.descricao || "")}" placeholder="Descrição ${idx + 1}" /></div>
      <div class="field"><input type="number" step="0.01" inputmode="decimal" data-ok="valor" value="${escapeHtml(it.valor || "")}" placeholder="Valor R$" /></div>
    `;
    $$("[data-ok]", row).forEach((inp) => {
      inp.addEventListener("input", () => {
        state.despesas.outros[idx][inp.dataset.ok] = inp.value;
        saveLocal();
      });
    });
    root.appendChild(row);
  });
}

function renderLiberacoes() {
  const root = $("#liberacoes-list");
  const list = state.liberacoes || [];
  root.innerHTML = list.length ? "" : '<p class="hint">Nenhuma liberação registrada.</p>';
  list.forEach((it, idx) => {
    const div = document.createElement("div");
    div.className = "item-row";
    div.innerHTML = `
      <div class="item-row-head">
        <span>Liberação #${idx + 1}</span>
        <button type="button" class="btn btn-sm btn-outline" data-del="${idx}">Remover</button>
      </div>
      <div class="field"><label>Descrição</label><input type="text" data-lk="descricao" value="${escapeHtml(it.descricao || "")}" placeholder="Ex: Aguardando liberação de acesso / EPI" /></div>
      <div class="time-grid">
        <div class="field"><label>Hora início</label><input type="time" data-lk="hora_inicio" value="${escapeHtml(it.hora_inicio || "")}" /></div>
        <div class="field"><label>Hora término</label><input type="time" data-lk="hora_termino" value="${escapeHtml(it.hora_termino || "")}" /></div>
      </div>
    `;
    $("[data-del]", div).addEventListener("click", () => {
      const hasData = (it.descricao || "").trim() || it.hora_inicio || it.hora_termino;
      if (hasData && !confirm(`Remover a Liberação #${idx + 1}?`)) return;
      state.liberacoes.splice(idx, 1);
      saveLocal();
      renderLiberacoes();
    });
    $$("[data-lk]", div).forEach((inp) => {
      inp.addEventListener("input", () => {
        state.liberacoes[idx][inp.dataset.lk] = inp.value;
        saveLocal();
      });
    });
    root.appendChild(div);
  });
}

function compressPhotoFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const max = 1800;
        let { width, height } = img;
        if (width > max || height > max) {
          const r = Math.min(max / width, max / height);
          width = Math.round(width * r);
          height = Math.round(height * r);
        }
        const cv = document.createElement("canvas");
        cv.width = width;
        cv.height = height;
        cv.getContext("2d").drawImage(img, 0, 0, width, height);
        resolve(cv.toDataURL("image/jpeg", 0.88));
      };
      img.onerror = reject;
      img.src = reader.result;
    };
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function rotatePhotoDataUrl(dataUrl) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const cv = document.createElement("canvas");
      cv.width = img.height;
      cv.height = img.width;
      const ctx = cv.getContext("2d");
      ctx.translate(cv.width / 2, cv.height / 2);
      ctx.rotate(Math.PI / 2);
      ctx.drawImage(img, -img.width / 2, -img.height / 2);
      resolve(cv.toDataURL("image/jpeg", 0.9));
    };
    img.onerror = reject;
    img.src = dataUrl;
  });
}

function updateFotosCountBadge() {
  const pill = $("#fotos-count-pill");
  if (!pill || !state?.fotos) return;
  const count = state.fotos.filter((f) => Boolean(f?.image_data)).length;
  pill.textContent = `${count} / ${TOTAL_PHOTO_SLOTS}`;
  pill.classList.toggle("detected", count > 0);
}

function updatePhotoSlot(idx) {
  const existing = $(`[data-photo-slot="${idx}"]`);
  if (!existing) {
    renderFotos();
    return;
  }
  const f = state.fotos[idx] || { image_data: "", legenda: "" };
  existing.replaceWith(createPhotoCard(f, idx));
  updateFotosCountBadge();
}

function updateExtraPanelVisibility() {
  const extraPanel = $("#fotos-extra-panel");
  const toggleBtn = $("#btn-toggle-extra-fotos");
  if (!extraPanel || !toggleBtn) return;
  extraPanel.style.display = extraFotosExpanded ? "block" : "none";
  toggleBtn.textContent = extraFotosExpanded
    ? "▲ Ocultar fotos extras (Página 2: Fotos 7 a 12)"
    : "➕ Adicionar fotos extras (Página 2: Fotos 7 a 12)";
}

async function handleMultiPhotoFiles(fileList) {
  const files = Array.from(fileList || []).filter((f) => f && f.type.startsWith("image/"));
  if (!files.length) return;
  normalizeFotos();
  const emptyIndices = [];
  for (let i = 0; i < TOTAL_PHOTO_SLOTS; i++) {
    if (!state.fotos[i].image_data) emptyIndices.push(i);
  }
  if (!emptyIndices.length) {
    showToast("Todos os 12 slots de foto já estão preenchidos.");
    return;
  }
  const countToLoad = Math.min(files.length, emptyIndices.length);
  const targetSlots = emptyIndices.slice(0, countToLoad);
  if (targetSlots.some((i) => i >= 6)) {
    extraFotosExpanded = true;
    updateExtraPanelVisibility();
  }
  targetSlots.forEach((slotIdx) => {
    photoLoadingSlots.add(slotIdx);
    updatePhotoSlot(slotIdx);
  });

  let loaded = 0;
  let failed = 0;
  for (let j = 0; j < countToLoad; j++) {
    const slotIdx = targetSlots[j];
    try {
      state.fotos[slotIdx].image_data = await compressPhotoFile(files[j]);
      loaded += 1;
    } catch {
      failed += 1;
    } finally {
      photoLoadingSlots.delete(slotIdx);
      updatePhotoSlot(slotIdx);
    }
  }
  saveLocal(true);
  const skipped = files.length - countToLoad;
  if (failed) {
    showToast(`${loaded} foto(s) adicionada(s), ${failed} falha(s).`);
  } else if (skipped > 0) {
    showToast(`${loaded} foto(s) adicionada(s). ${skipped} não coube(ram) no limite de 12.`);
  } else {
    showToast(`${loaded} foto(s) adicionada(s)!`);
  }
}

function createPhotoCard(f, idx) {
  const isLoading = photoLoadingSlots.has(idx);
  const card = document.createElement("div");
  card.className = "photo-card";
  card.dataset.photoSlot = String(idx);
  card.innerHTML = `
    <div class="item-row-head">
      <span>Foto ${idx + 1}</span>
      <div class="photo-head-actions">
        ${f.image_data ? `<button type="button" class="btn btn-sm btn-outline" data-rot="${idx}" title="Girar 90°" ${isLoading ? "disabled" : ""}>↻ 90°</button>` : ""}
        ${f.image_data ? `<button type="button" class="btn btn-sm btn-outline" data-rem="${idx}" title="Remover foto" ${isLoading ? "disabled" : ""}>Remover</button>` : ""}
      </div>
    </div>
    <div class="photo-media">
      ${
        f.image_data
          ? `<img class="photo-preview" src="${f.image_data}" alt="Foto ${idx + 1}" />`
          : `<div class="photo-placeholder">Sem foto</div>`
      }
      ${isLoading ? `<div class="photo-loading">⏳ Processando...</div>` : ""}
    </div>
    <input type="file" accept="image/*" style="display:none;" id="foto-input-${idx}" />
    <div class="photo-actions">
      <button type="button" class="btn btn-sm btn-outline" data-pick="${idx}" ${isLoading ? "disabled" : ""}>📷 ${f.image_data ? "Trocar" : "Tirar / Escolher"}</button>
    </div>
    <input type="text" data-cap="${idx}" value="${escapeHtml(f.legenda || "")}" placeholder="Legenda da foto ${idx + 1}" />
  `;
  $(`[data-pick="${idx}"]`, card).addEventListener("click", () => $(`#foto-input-${idx}`, card).click());
  $(`#foto-input-${idx}`, card).addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    photoLoadingSlots.add(idx);
    updatePhotoSlot(idx);
    try {
      state.fotos[idx].image_data = await compressPhotoFile(file);
      saveLocal(true);
    } catch {
      showToast("Não foi possível carregar a imagem.");
    } finally {
      photoLoadingSlots.delete(idx);
      updatePhotoSlot(idx);
    }
  });
  const rotBtn = $(`[data-rot="${idx}"]`, card);
  if (rotBtn) {
    rotBtn.addEventListener("click", async () => {
      if (!state.fotos[idx].image_data) return;
      photoLoadingSlots.add(idx);
      updatePhotoSlot(idx);
      try {
        state.fotos[idx].image_data = await rotatePhotoDataUrl(state.fotos[idx].image_data);
        saveLocal(true);
      } catch {
        showToast("Não foi possível girar a imagem.");
      } finally {
        photoLoadingSlots.delete(idx);
        updatePhotoSlot(idx);
      }
    });
  }
  const remBtn = $(`[data-rem="${idx}"]`, card);
  if (remBtn) {
    remBtn.addEventListener("click", () => {
      if (!confirm(`Remover a Foto ${idx + 1}?`)) return;
      state.fotos[idx].image_data = "";
      saveLocal(true);
      updatePhotoSlot(idx);
    });
  }
  $(`[data-cap="${idx}"]`, card).addEventListener("input", (e) => {
    state.fotos[idx].legenda = e.target.value;
    saveLocal();
  });
  return card;
}

function renderFotos() {
  normalizeFotos();
  const root = $("#fotos-grid");
  const extraRoot = $("#fotos-extra-grid");
  root.innerHTML = "";
  extraRoot.innerHTML = "";

  state.fotos.slice(0, 6).forEach((f, idx) => root.appendChild(createPhotoCard(f, idx)));

  const extraFotos = state.fotos.slice(6, TOTAL_PHOTO_SLOTS);
  const hasAnyExtra = extraFotos.some((f) => f.image_data || f.legenda);
  if (hasAnyExtra) extraFotosExpanded = true;

  extraFotos.forEach((f, offset) => extraRoot.appendChild(createPhotoCard(f, 6 + offset)));
  updateExtraPanelVisibility();
  updateFotosCountBadge();
}

function setupSignaturePad(canvasId, stateKey) {
  const canvas = $(canvasId);
  const ctx = canvas.getContext("2d");
  let drawing = false;
  let last = null;

  function resize() {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width) return;
    const saved = state[stateKey];
    canvas.width = rect.width * 2;
    canvas.height = rect.height * 2;
    ctx.setTransform(2, 0, 0, 2, 0, 0);
    ctx.lineWidth = 2.4;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.strokeStyle = "#0f172a";
    if (saved) loadDataUrl(saved);
  }

  function loadDataUrl(url) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!url) return;
    const img = new Image();
    img.onload = () => {
      const rect = canvas.getBoundingClientRect();
      ctx.drawImage(img, 0, 0, rect.width || 300, rect.height || 150);
    };
    img.src = url;
  }

  function pos(e) {
    const rect = canvas.getBoundingClientRect();
    const pt = e.touches ? e.touches[0] : e;
    return { x: pt.clientX - rect.left, y: pt.clientY - rect.top };
  }

  function start(e) {
    e.preventDefault();
    drawing = true;
    last = pos(e);
  }

  function move(e) {
    if (!drawing) return;
    e.preventDefault();
    const p = pos(e);
    ctx.beginPath();
    ctx.moveTo(last.x, last.y);
    ctx.lineTo(p.x, p.y);
    ctx.stroke();
    last = p;
  }

  function end() {
    if (!drawing) return;
    drawing = false;
    state[stateKey] = canvas.toDataURL("image/png");
    saveLocal();
  }

  canvas.addEventListener("mousedown", start);
  canvas.addEventListener("mousemove", move);
  window.addEventListener("mouseup", end);
  canvas.addEventListener("touchstart", start, { passive: false });
  canvas.addEventListener("touchmove", move, { passive: false });
  canvas.addEventListener("touchend", end);

  return {
    resize,
    loadDataUrl,
    clear() {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      state[stateKey] = "";
      saveLocal();
    },
  };
}

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function computeMissingFields(data) {
  const missing = [];
  const defs = schema?.missing_fields || [];
  defs.forEach(({ field, label }) => {
    const val = String(data?.[field] ?? "").trim();
    if (!val) missing.push({ field, label });
  });

  const respostas = data?.slam_respostas || {};
  const slamEmpty = (schema?.slam_questions || [])
    .filter((q) => !String(respostas[q.id] ?? "").trim())
    .map((q) => q.id);
  if (slamEmpty.length) {
    const preview = slamEmpty.slice(0, 6).join(", ");
    missing.push({
      field: "slam_respostas",
      label: `Checklist SLAM TOOL (${slamEmpty.length} perguntas sem resposta: ${preview}${slamEmpty.length > 6 ? "..." : ""})`,
    });
  }

  const horarios = data?.horarios || [];
  const hasExec = horarios.some((h) => h?.exec_norm_inicio || h?.exec_extra_inicio);
  if (!hasExec) {
    missing.push({
      field: "horarios",
      label: "Horários de deslocamento / execução (aba REL.)",
    });
  }
  return missing;
}

function jumpToMissingField(field) {
  const tabId = FIELD_TAB_MAP[field] || "tab-cliente";
  switchTab(tabId);
  requestAnimationFrame(() => {
    let target = null;
    if (field === "slam_respostas") {
      const respostas = state?.slam_respostas || {};
      const firstEmpty = (schema?.slam_questions || []).find((q) => !String(respostas[q.id] ?? "").trim());
      target = firstEmpty ? $(`[data-slam-row="${firstEmpty.id}"]`) : $("#slam-sections-container");
    } else if (field === "slam_loto_padrao") {
      target = $("[data-loto]");
    } else if (field === "horarios") {
      target = $("#horarios-list [data-hk='exec_norm_inicio']") || $("#horarios-list");
    } else if (field === "lubrificante") {
      target = $("#sel-lubrificante");
    } else {
      target = $(`[data-field="${field}"]`);
    }
    if (!target) return;
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    target.classList.remove("field-highlight");
    void target.offsetWidth;
    target.classList.add("field-highlight");
    setTimeout(() => target.classList.remove("field-highlight"), 2300);
    if (typeof target.focus === "function" && ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName)) {
      target.focus({ preventScroll: true });
    }
  });
}

function refreshMissingCount() {
  if (!state || !schema) return;
  const missing = computeMissingFields(state);
  const badge = $("#missing-badge");
  if (badge) {
    badge.textContent = missing.length ? `${missing.length} pendentes` : "Tudo pronto";
    badge.classList.toggle("ok", missing.length === 0);
  }

  const ul = $("#missing-list-preview");
  if (!ul) return;
  if (!missing.length) {
    ul.innerHTML = '<li style="color:#15803d;">Todos os campos principais foram preenchidos!</li>';
    return;
  }
  ul.innerHTML = missing
    .map((m) => `<li class="missing-link" data-jump-field="${escapeHtml(m.field)}">${escapeHtml(m.label)}</li>`)
    .join("");
  $$("[data-jump-field]", ul).forEach((li) => {
    li.addEventListener("click", () => jumpToMissingField(li.dataset.jumpField));
  });
}

function openModal(id) {
  $(`#${id}`).classList.add("open");
}

function closeModal(id) {
  $(`#${id}`).classList.remove("open");
}

async function loadDraftsModal() {
  const res = await fetch("/api/drafts");
  const { drafts } = await res.json();
  const root = $("#drafts-list");
  root.innerHTML = drafts.length ? "" : '<p class="hint">Nenhum rascunho salvo no servidor.</p>';
  drafts.forEach((d) => {
    const row = document.createElement("div");
    row.className = "item-row";
    const isCurrent = currentDraftId && currentDraftId === d.id;
    row.innerHTML = `
      <div class="item-row-head">
        <span>${escapeHtml(d.title)}${isCurrent ? '<span class="badge-tag">Aberto</span>' : ""}</span>
        <div style="display:flex;gap:6px;">
          <button type="button" class="btn btn-sm btn-accent" data-open="${escapeHtml(d.id)}">Abrir</button>
          <button type="button" class="btn btn-sm btn-outline" data-del="${escapeHtml(d.id)}">🗑️</button>
        </div>
      </div>
      <div class="hint" style="margin:0;">${escapeHtml(d.updated_at || "")}</div>
    `;
    $("[data-open]", row).addEventListener("click", () => {
      state = d.data;
      currentDraftId = d.id;
      extraFotosExpanded = false;
      normalizeFotos();
      saveLocal();
      syncFieldsToUI();
      closeModal("modal-menu");
      showToast("Rascunho carregado!");
    });
    $("[data-del]", row).addEventListener("click", async () => {
      if (!confirm(`Excluir o rascunho "${d.title}"?`)) return;
      await fetch(`/api/drafts/${encodeURIComponent(d.id)}`, { method: "DELETE" });
      if (currentDraftId === d.id) currentDraftId = null;
      loadDraftsModal();
    });
    root.appendChild(row);
  });
}

function _normText(v) {
  return String(v || "").trim().toLowerCase();
}

function _clientKey(c) {
  return _normText(c?.cliente);
}

function _equipKey(eq) {
  const serie = _normText(eq?.serie);
  if (serie) return `s:${serie}`;
  return `m:${_normText(eq?.modelo)}|${_normText(eq?.cod_produto)}|${_normText(eq?.cliente_ref)}`;
}

function _loadLocalList(key) {
  try {
    const raw = JSON.parse(localStorage.getItem(key) || "[]");
    return Array.isArray(raw) ? raw : [];
  } catch {
    return [];
  }
}

function _mergeLists(primary, secondary, keyFn, limit) {
  const seen = new Set();
  const out = [];
  for (const item of [...primary, ...secondary]) {
    if (!item) continue;
    const k = keyFn(item);
    if (!k || seen.has(k)) continue;
    seen.add(k);
    out.push(item);
    if (out.length >= limit) break;
  }
  return out;
}

function migrateLegacyClients() {
  const rawClients = _loadLocalList(CLIENTS_KEY);
  let equips = _loadLocalList(EQUIPS_KEY);
  let migrated = false;
  const cleanClients = rawClients.map((entry) => {
    const hasEquip = entry.modelo || entry.serie || entry.cod_produto;
    if (hasEquip) {
      const eq = { cliente_ref: entry.cliente || "" };
      EQUIP_FIELDS.forEach((f) => {
        if (entry[f] !== undefined) eq[f] = entry[f];
      });
      const k = _equipKey(eq);
      if (k && !equips.some((e) => _equipKey(e) === k)) {
        equips.push(eq);
        migrated = true;
      }
    }
    const cli = {};
    CLIENT_FIELDS.forEach((f) => (cli[f] = entry[f] || ""));
    return cli;
  });
  if (migrated) {
    localStorage.setItem(CLIENTS_KEY, JSON.stringify(cleanClients));
    localStorage.setItem(EQUIPS_KEY, JSON.stringify(equips));
  }
}

async function syncCatalogWithServer() {
  migrateLegacyClients();
  const localClients = _loadLocalList(CLIENTS_KEY);
  const localEquips = _loadLocalList(EQUIPS_KEY);
  try {
    const res = await fetch("/api/catalog");
    if (!res.ok) return;
    const srv = await res.json();
    const mergedClients = _mergeLists(localClients, srv.clients || [], _clientKey, 200);
    const mergedEquips = _mergeLists(localEquips, srv.equipments || [], _equipKey, 300);
    localStorage.setItem(CLIENTS_KEY, JSON.stringify(mergedClients));
    localStorage.setItem(EQUIPS_KEY, JSON.stringify(mergedEquips));
    if (
      mergedClients.length !== (srv.clients || []).length ||
      mergedEquips.length !== (srv.equipments || []).length
    ) {
      await apiPost("/api/catalog", { clients: mergedClients, equipments: mergedEquips });
    }
  } catch (e) {
    console.warn("Catálogo offline (usando localStorage):", e);
  }
}

function persistCatalog(clients, equipments) {
  const payload = {};
  if (clients) {
    localStorage.setItem(CLIENTS_KEY, JSON.stringify(clients));
    payload.clients = clients;
  }
  if (equipments) {
    localStorage.setItem(EQUIPS_KEY, JSON.stringify(equipments));
    payload.equipments = equipments;
  }
  apiPost("/api/catalog", payload).catch(() => {});
}

function renderClientesModal() {
  const list = _loadLocalList(CLIENTS_KEY);
  const equips = _loadLocalList(EQUIPS_KEY);
  const q = _normText($("#search-clientes")?.value);
  const filtered = list
    .map((c, idx) => ({ c, idx }))
    .filter(({ c }) => {
      if (!q) return true;
      return [c.cliente, c.contato, c.cnpj, c.endereco].some((v) => _normText(v).includes(q));
    });

  const root = $("#clientes-list");
  if (!list.length) {
    root.innerHTML = '<p class="hint">Nenhum cliente salvo ainda. Preencha os dados do cliente e toque em "💾 Salvar".</p>';
    return;
  }
  root.innerHTML = filtered.length ? "" : '<p class="hint">Nenhum cliente encontrado para essa busca.</p>';
  filtered.forEach(({ c, idx }) => {
    const eqCount = equips.filter((e) => _normText(e.cliente_ref) && _normText(e.cliente_ref) === _normText(c.cliente)).length;
    const row = document.createElement("div");
    row.className = "item-row";
    row.innerHTML = `
      <div class="item-row-head">
        <span>${escapeHtml(c.cliente || "Sem nome")}${eqCount ? `<span class="badge-tag">${eqCount} equip.</span>` : ""}</span>
        <div style="display:flex;gap:6px;">
          <button type="button" class="btn btn-sm btn-accent" data-use="${idx}">Usar</button>
          <button type="button" class="btn btn-sm btn-outline" data-del="${idx}">🗑️</button>
        </div>
      </div>
      <div class="hint" style="margin:0;">${escapeHtml([c.contato, c.cnpj, c.endereco].filter(Boolean).join(" • ") || "Sem detalhes extras")}</div>
    `;
    $("[data-use]", row).addEventListener("click", () => {
      CLIENT_FIELDS.forEach((f) => (state[f] = c[f] || ""));
      saveLocal();
      syncFieldsToUI();
      closeModal("modal-clientes");
      showToast(eqCount ? `Cliente carregado! (${eqCount} equip. salvo(s) para ele)` : "Dados do cliente carregados!");
    });
    $("[data-del]", row).addEventListener("click", () => {
      if (!confirm(`Remover o cliente "${c.cliente || "Sem nome"}" dos salvos?`)) return;
      list.splice(idx, 1);
      persistCatalog(list, null);
      renderClientesModal();
    });
    root.appendChild(row);
  });
}

function renderEquipamentosModal() {
  const list = _loadLocalList(EQUIPS_KEY);
  const curClient = _normText(state?.cliente);
  const q = _normText($("#search-equipamentos")?.value);

  const items = list
    .map((eq, idx) => ({ eq, idx, matchClient: Boolean(curClient && _normText(eq.cliente_ref) === curClient) }))
    .filter(({ eq }) => {
      if (!q) return true;
      return [eq.modelo, eq.serie, eq.cod_produto, eq.cliente_ref, eq.potencia].some((v) => _normText(v).includes(q));
    })
    .sort((a, b) => Number(b.matchClient) - Number(a.matchClient));

  const root = $("#equipamentos-list");
  if (!list.length) {
    root.innerHTML = '<p class="hint">Nenhum equipamento salvo ainda. Preencha os dados do equipamento e toque em "💾 Salvar".</p>';
    return;
  }
  root.innerHTML = items.length ? "" : '<p class="hint">Nenhum equipamento encontrado para essa busca.</p>';
  items.forEach(({ eq, idx, matchClient }) => {
    const title = [eq.modelo || "Sem modelo", eq.serie ? `Série: ${eq.serie}` : ""].filter(Boolean).join(" • ");
    const details = [
      eq.cliente_ref ? `Cliente: ${eq.cliente_ref}` : "",
      eq.cod_produto ? `Cód: ${eq.cod_produto}` : "",
      eq.potencia,
      eq.pressao ? `${eq.pressao} bar` : "",
      eq.lubrificante,
    ].filter(Boolean).join(" • ");
    const row = document.createElement("div");
    row.className = "item-row";
    row.innerHTML = `
      <div class="item-row-head">
        <span>${escapeHtml(title)}${matchClient ? '<span class="badge-tag">Deste cliente</span>' : ""}</span>
        <div style="display:flex;gap:6px;">
          <button type="button" class="btn btn-sm btn-accent" data-use="${idx}">Usar</button>
          <button type="button" class="btn btn-sm btn-outline" data-del="${idx}">🗑️</button>
        </div>
      </div>
      <div class="hint" style="margin:0;">${escapeHtml(details || "Sem especificações")}</div>
    `;
    $("[data-use]", row).addEventListener("click", () => {
      EQUIP_FIELDS.forEach((f) => {
        if (eq[f] !== undefined) state[f] = eq[f];
      });
      saveLocal();
      syncFieldsToUI();
      closeModal("modal-equipamentos");
      showToast("Dados do equipamento carregados!");
    });
    $("[data-del]", row).addEventListener("click", () => {
      if (!confirm(`Remover o equipamento "${title}" dos salvos?`)) return;
      list.splice(idx, 1);
      persistCatalog(null, list);
      renderEquipamentosModal();
    });
    root.appendChild(row);
  });
}

let pastePreviewState = { values: {}, status: {} };
let pasteParseTimer = null;

function getReportTextFields() {
  return schema?.report_text_fields || [
    { key: "motivo_atendimento", label: "Motivo do atendimento solicitado pelo cliente" },
    { key: "estado_inicial", label: "Estado da máquina no início do atendimento (alarmes e defeitos)" },
    { key: "diagnostico_aplicado", label: "Diagnóstico a ser aplicado" },
    { key: "servicos_executados", label: "Descrição dos serviços executados" },
    { key: "estado_final", label: "Estado final da máquina após o atendimento" },
    { key: "novo_atendimento", label: "Haverá novo atendimento e serviços a executar" },
    { key: "enviar_oficina", label: "Necessidade de enviar a máquina para a oficina" },
  ];
}

function resetPastePreviewFromCurrent() {
  pastePreviewState = { values: {}, status: {} };
  getReportTextFields().forEach(({ key }) => {
    pastePreviewState.values[key] = state[key] || "";
    pastePreviewState.status[key] = "current";
  });
}

function setPasteStatus(msg, kind = "") {
  const el = $("#paste-parse-status");
  if (!el) return;
  el.textContent = msg;
  el.className = "parse-status" + (kind ? ` ${kind}` : "");
}

function renderPastePreviewFields() {
  const root = $("#paste-preview-fields");
  if (!root) return;
  root.innerHTML = "";
  const fields = getReportTextFields();

  fields.forEach(({ key, label }) => {
    const val = pastePreviewState.values[key] ?? "";
    const st = pastePreviewState.status[key] || "current";
    const card = document.createElement("div");
    card.className = `preview-field-card${st === "detected" ? " detected" : st === "edited" ? " edited" : ""}`;

    let pillText = val.trim() ? "Atual" : "Vazio";
    let pillCls = "pill-mini";
    if (st === "detected") {
      pillText = "✨ Detectado";
      pillCls = "pill-mini detected";
    } else if (st === "edited") {
      pillText = "✏️ Editado";
      pillCls = "pill-mini edited";
    }

    const minH = key === "servicos_executados" ? "110px" : key === "enviar_oficina" ? "48px" : "76px";
    const oficinaChips =
      key === "enviar_oficina"
        ? `<div class="chips" style="margin-bottom:6px;">
             <button type="button" class="chip" data-prev-oficina="Não há necessidade de enviar a máquina para a oficina.">Não enviar</button>
             <button type="button" class="chip" data-prev-oficina="Sim, necessário enviar a máquina para a oficina.">Sim, enviar</button>
           </div>`
        : "";

    card.innerHTML = `
      <div class="preview-field-head">
        <label>${escapeHtml(label)}</label>
        <span class="${pillCls}" data-pill="${key}">${pillText}</span>
      </div>
      ${oficinaChips}
      <textarea data-preview-field="${key}" style="min-height:${minH};"></textarea>
    `;

    const ta = $("[data-preview-field]", card);
    ta.value = val;
    ta.addEventListener("input", () => {
      pastePreviewState.values[key] = ta.value;
      pastePreviewState.status[key] = "edited";
      card.className = "preview-field-card edited";
      const pill = $(`[data-pill="${key}"]`, card);
      if (pill) {
        pill.textContent = "✏️ Editado";
        pill.className = "pill-mini edited";
      }
    });

    $$("[data-prev-oficina]", card).forEach((chip) => {
      chip.addEventListener("click", () => {
        ta.value = chip.dataset.prevOficina;
        ta.dispatchEvent(new Event("input"));
      });
    });

    root.appendChild(card);
  });
}

function applyParsedFieldsToPreview(fields, sourceLabel = "texto colado") {
  const overwrite = $("#chk-paste-overwrite")?.checked ?? true;
  let updatedCount = 0;
  let skippedCount = 0;

  getReportTextFields().forEach(({ key }) => {
    const incoming = (fields?.[key] || "").trim();
    if (!incoming) return;
    const currentVal = (pastePreviewState.values[key] || "").trim();
    if (overwrite || !currentVal) {
      pastePreviewState.values[key] = incoming;
      pastePreviewState.status[key] = "detected";
      updatedCount += 1;
    } else {
      skippedCount += 1;
    }
  });

  renderPastePreviewFields();

  if (updatedCount > 0) {
    const skippedNote = skippedCount ? ` (${skippedCount} já preenchido(s) mantido(s))` : "";
    setPasteStatus(
      `✅ ${updatedCount} tópico(s) ajustado(s) do ${sourceLabel}${skippedNote}. Edite o que quiser abaixo e clique em Aplicar.`,
      "ok"
    );
  } else if (skippedCount > 0) {
    setPasteStatus(
      `⚠️ ${skippedCount} tópico(s) encontrados, mas os campos já estavam preenchidos. Marque "Substituir já preenchidos" para atualizar.`,
      "warn"
    );
  } else {
    setPasteStatus(
      "⚠️ Não identifiquei títulos de tópicos nesse texto. Use '✨ Organizar com IA' ou edite manualmente os campos abaixo.",
      "warn"
    );
  }
}

async function runTopicParse(rawText) {
  const text = (rawText ?? $("#paste-topics-input")?.value ?? "").trim();
  if (!text) {
    setPasteStatus("Cole o texto acima ou edite diretamente qualquer tópico abaixo.");
    return;
  }
  try {
    const res = await apiPost("/api/report-texts/parse", { text });
    const out = await res.json();
    const label = out.method === "json" ? "JSON" : "texto por tópicos";
    applyParsedFieldsToPreview(out.fields || {}, label);
  } catch (e) {
    setPasteStatus("Erro ao analisar texto: " + e.message, "warn");
  }
}

function openPasteTopicsModal() {
  resetPastePreviewFromCurrent();
  renderPastePreviewFields();
  const existingPaste = $("#paste-topics-input")?.value?.trim();
  if (existingPaste) {
    runTopicParse(existingPaste);
  } else {
    setPasteStatus("Cole o texto acima ou edite diretamente qualquer tópico abaixo.");
  }
  openModal("modal-paste-topics");
}

async function generatePdf() {
  const btn = $("#btn-gerar-pdf");
  const orig = btn.textContent;
  btn.disabled = true;
  const startedAt = Date.now();
  const timer = setInterval(() => {
    const secs = Math.floor((Date.now() - startedAt) / 1000);
    btn.textContent = `⏳ Gerando PDF (layout original)... ${secs}s`;
  }, 1000);
  btn.textContent = "⏳ Gerando PDF (layout original)...";
  try {
    const res = await apiPost("/api/export/pdf", { data: state });
    lastPdfBlob = await res.blob();
    const num = (state.numero_atividade || "Relatorio").replace(/[^A-Za-z0-9_-]+/g, "_");
    lastPdfName = `Relatorio_${num}.pdf`;
    if (lastPdfUrl) URL.revokeObjectURL(lastPdfUrl);
    lastPdfUrl = URL.createObjectURL(lastPdfBlob);
    $("#pdf-preview-frame").src = lastPdfUrl;
    $("#pdf-download-link").href = lastPdfUrl;
    $("#pdf-download-link").download = lastPdfName;
    const openLink = $("#pdf-open-link");
    if (openLink) openLink.href = lastPdfUrl;
    $("#pdf-result-box").style.display = "block";
    if (navigator.canShare && navigator.canShare({ files: [new File([lastPdfBlob], lastPdfName, { type: "application/pdf" })] })) {
      $("#btn-compartilhar-pdf").style.display = "inline-flex";
    }
    showToast("PDF gerado com sucesso!");
  } catch (e) {
    alert("Erro ao gerar PDF: " + e.message);
  } finally {
    clearInterval(timer);
    btn.disabled = false;
    btn.textContent = orig;
  }
}

async function init() {
  const res = await fetch("/api/schema");
  schema = await res.json();
  populateSelects();

  sigPads.cliente = setupSignaturePad("#sig-cliente", "assinatura_cliente");
  sigPads.tecnico = setupSignaturePad("#sig-tecnico", "assinatura_tecnico");

  let savedState = await idbGet(STORAGE_KEY);
  if (!savedState) {
    const savedRaw = localStorage.getItem(STORAGE_KEY);
    if (savedRaw) {
      try {
        savedState = JSON.parse(savedRaw);
        await idbSet(STORAGE_KEY, savedState);
        localStorage.removeItem(STORAGE_KEY);
      } catch {}
    }
  }
  state = savedState || schema.empty;
  normalizeFotos();
  const initialTech = loadSavedTech();
  if (!state.nome_tecnico && initialTech?.nome_tecnico) state.nome_tecnico = initialTech.nome_tecnico;
  if (!state.assinatura_tecnico && initialTech?.assinatura_tecnico) state.assinatura_tecnico = initialTech.assinatura_tecnico;

  $("#gemini-api-key").value = localStorage.getItem(APIKEY_KEY) || "";
  if (schema.server_has_gemini_key) {
    $("#gemini-server-status").style.display = "block";
    $("#gemini-apikey-wrap").style.display = "none";
  }
  $("#lan-url-text").textContent = schema.lan_url || window.location.origin;

  try {
    const qrRes = await fetch("/api/qr");
    $("#qr-container").innerHTML = await qrRes.text();
  } catch {}

  // Bind top/bottom navigation
  $$(".tab-btn").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  $("#btn-prev").addEventListener("click", () => {
    const idx = TAB_ORDER.indexOf($(".panel.active").id);
    if (idx > 0) switchTab(TAB_ORDER[idx - 1]);
  });
  $("#btn-next").addEventListener("click", () => {
    const idx = TAB_ORDER.indexOf($(".panel.active").id);
    if (idx < TAB_ORDER.length - 1) switchTab(TAB_ORDER[idx + 1]);
    else generatePdf();
  });

  // Simple field bindings with optional masks
  $$("[data-field]").forEach((el) => {
    const evt = el.tagName === "SELECT" ? "change" : "input";
    el.addEventListener(evt, () => {
      if (el.dataset.mask === "cnpj") el.value = formatCnpj(el.value);
      else if (el.dataset.mask === "phone") el.value = formatPhone(el.value);
      state[el.dataset.field] = el.value;
      if (el.dataset.field === "tipo_servico" || el.dataset.field === "tipo_cobranca" || el.dataset.field === "prioridade") {
        syncQuickChips();
      }
      saveLocal();
    });
  });

  // Quick-select chips (tipo_servico, tipo_cobranca, prioridade)
  $$("[data-quick-field]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const field = chip.dataset.quickField;
      const val = chip.dataset.quickVal;
      state[field] = val;
      const inp = $(`[data-field="${field}"]`);
      if (inp) inp.value = val;
      syncQuickChips();
      saveLocal();
    });
  });

  $("#sel-lubrificante").addEventListener("change", (e) => {
    if (e.target.value === "Outro") {
      $("#wrap-lub-outro").style.display = "block";
      state.lubrificante = $("#inp-lub-outro").value;
    } else {
      $("#wrap-lub-outro").style.display = "none";
      state.lubrificante = e.target.value;
    }
    saveLocal();
  });
  $("#inp-lub-outro").addEventListener("input", (e) => {
    state.lubrificante = e.target.value;
    saveLocal();
  });

  $$("[data-loto]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.slam_loto_padrao = btn.dataset.loto;
      $$("[data-loto]").forEach((b) => b.classList.toggle("active-SIM", b.dataset.loto === state.slam_loto_padrao));
      saveLocal();
    });
  });

  $$("[data-desp]").forEach((el) => {
    el.addEventListener("input", () => {
      state.despesas = state.despesas || {};
      state.despesas[el.dataset.desp] = el.value;
      saveLocal();
    });
  });

  $$("[data-oficina]").forEach((chip) => {
    chip.addEventListener("click", () => {
      state.enviar_oficina = chip.dataset.oficina;
      const inp = $('[data-field="enviar_oficina"]');
      if (inp) inp.value = state.enviar_oficina;
      saveLocal();
    });
  });

  $("#btn-slam-padrao").addEventListener("click", () => {
    schema.slam_questions.forEach((q) => {
      state.slam_respostas[q.id] = q.default;
    });
    state.slam_loto_padrao = "ingersoll";
    $$("[data-loto]").forEach((b) => b.classList.toggle("active-SIM", b.dataset.loto === "ingersoll"));
    renderSlamQuestions();
    saveLocal();
    showToast("Padrão seguro aplicado no SLAM TOOL!");
  });

  $("#btn-add-peca-apl").addEventListener("click", () => {
    state.pecas_aplicadas = state.pecas_aplicadas || [];
    if (state.pecas_aplicadas.length >= 15) return showToast("Máximo de 15 peças na planilha.");
    state.pecas_aplicadas.push({ codigo: "", descricao: "", qtd: "1" });
    saveLocal();
    renderPecas("pecas_aplicadas", "#pecas-aplicadas-list");
  });

  $("#btn-add-peca-rec").addEventListener("click", () => {
    state.pecas_recomendadas = state.pecas_recomendadas || [];
    if (state.pecas_recomendadas.length >= 15) return showToast("Máximo de 15 peças na planilha.");
    state.pecas_recomendadas.push({ codigo: "", descricao: "", qtd: "1" });
    saveLocal();
    renderPecas("pecas_recomendadas", "#pecas-recomendadas-list");
  });

  $("#btn-add-dia").addEventListener("click", () => {
    state.horarios = state.horarios || [];
    if (state.horarios.length >= 7) return showToast("Máximo de 7 dias na planilha.");
    state.horarios.push(emptyHorarioRow());
    saveLocal();
    renderHorarios();
  });

  $("#btn-add-lib").addEventListener("click", () => {
    state.liberacoes = state.liberacoes || [];
    if (state.liberacoes.length >= 3) return showToast("Máximo de 3 liberações na planilha.");
    state.liberacoes.push({ descricao: "", hora_inicio: "", hora_termino: "" });
    saveLocal();
    renderLiberacoes();
  });

  $("#btn-clear-sig-cli").addEventListener("click", () => sigPads.cliente.clear());
  $("#btn-clear-sig-tec").addEventListener("click", () => sigPads.tecnico.clear());
  $("#btn-save-tec").addEventListener("click", () => {
    localStorage.setItem(TECH_KEY, JSON.stringify({ nome_tecnico: state.nome_tecnico, assinatura_tecnico: state.assinatura_tecnico }));
    showToast("Nome e assinatura do técnico salvos como padrão!");
  });

  // Modals
  $$("[data-close]").forEach((b) => b.addEventListener("click", () => closeModal(b.dataset.close)));
  [$("#btn-open-gemini"), $("#btn-gemini-diag"), $("#btn-gemini-comp"), $("#btn-open-gemini-2")].forEach((b) =>
    b?.addEventListener("click", () => openModal("modal-gemini"))
  );
  [$("#btn-open-paste-topics"), $("#btn-paste-diag"), $("#btn-paste-comp")].forEach((b) =>
    b?.addEventListener("click", openPasteTopicsModal)
  );

  $("#paste-topics-input")?.addEventListener("paste", () => {
    setTimeout(() => runTopicParse($("#paste-topics-input").value), 30);
  });
  $("#paste-topics-input")?.addEventListener("input", () => {
    clearTimeout(pasteParseTimer);
    pasteParseTimer = setTimeout(() => runTopicParse($("#paste-topics-input").value), 250);
  });
  $("#chk-paste-overwrite")?.addEventListener("change", () => {
    const txt = $("#paste-topics-input")?.value?.trim();
    if (txt) {
      resetPastePreviewFromCurrent();
      runTopicParse(txt);
    }
  });
  $("#btn-parse-topics-now")?.addEventListener("click", () => {
    resetPastePreviewFromCurrent();
    runTopicParse($("#paste-topics-input").value);
  });
  $("#btn-clipboard-paste")?.addEventListener("click", async () => {
    try {
      const clip = await navigator.clipboard.readText();
      if (!clip.trim()) return showToast("Área de transferência vazia.");
      $("#paste-topics-input").value = clip;
      resetPastePreviewFromCurrent();
      await runTopicParse(clip);
    } catch {
      $("#paste-topics-input")?.focus();
      showToast("Toque na caixa e cole normalmente (Ctrl+V / Colar).");
    }
  });
  $("#btn-copy-text-prompt")?.addEventListener("click", async () => {
    try {
      const merged = { ...stripBinaryFields(state), ...pastePreviewState.values };
      const res = await apiPost("/api/report-texts/prompt", {
        data: merged,
        raw_text: $("#paste-topics-input").value,
      });
      const { prompt } = await res.json();
      await navigator.clipboard.writeText(prompt);
      showToast("Prompt copiado! Cole no Gemini e depois traga a resposta.");
    } catch (e) {
      alert("Erro ao copiar prompt: " + e.message);
    }
  });
  $("#btn-copy-current-texts")?.addEventListener("click", async () => {
    try {
      const merged = { ...stripBinaryFields(state), ...pastePreviewState.values };
      const res = await apiPost("/api/report-texts/prompt", { data: merged });
      const { export_text } = await res.json();
      await navigator.clipboard.writeText(export_text);
      showToast("Textos dos 7 tópicos copiados!");
    } catch (e) {
      alert("Erro ao copiar textos: " + e.message);
    }
  });
  $("#btn-ai-organize-texts")?.addEventListener("click", async () => {
    const btn = $("#btn-ai-organize-texts");
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳ Organizando...";
    try {
      const key = $("#gemini-api-key")?.value?.trim() || localStorage.getItem(APIKEY_KEY) || "";
      const merged = { ...stripBinaryFields(state), ...pastePreviewState.values };
      const res = await apiPost("/api/report-texts/organize", {
        raw_text: $("#paste-topics-input").value,
        data: merged,
        api_key: key,
      });
      const out = await res.json();
      applyParsedFieldsToPreview(out.fields || {}, "Gemini IA");
    } catch (e) {
      alert("Erro ao organizar com IA: " + e.message);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });
  $("#btn-reset-paste-preview")?.addEventListener("click", () => {
    resetPastePreviewFromCurrent();
    renderPastePreviewFields();
    setPasteStatus("Campos restaurados com os valores atuais do relatório.");
  });
  $("#btn-apply-paste-topics")?.addEventListener("click", () => {
    let applied = 0;
    getReportTextFields().forEach(({ key }) => {
      const nextVal = (pastePreviewState.values[key] || "").trim();
      if (nextVal !== (state[key] || "").trim()) applied += 1;
      state[key] = nextVal;
      const inp = $(`[data-field="${key}"]`);
      if (inp) inp.value = nextVal;
    });
    saveLocal();
    $("#paste-topics-input").value = "";
    closeModal("modal-paste-topics");
    showToast(applied ? `${applied} tópico(s) aplicado(s) no relatório!` : "Textos atualizados no relatório!");
  });
  $("#btn-open-menu").addEventListener("click", () => {
    loadDraftsModal();
    openModal("modal-menu");
  });
  $("#btn-clientes-salvos").addEventListener("click", () => {
    if ($("#search-clientes")) $("#search-clientes").value = "";
    renderClientesModal();
    openModal("modal-clientes");
  });
  $("#search-clientes")?.addEventListener("input", renderClientesModal);

  $("#btn-save-client").addEventListener("click", () => {
    if (!state.cliente || !state.cliente.trim()) return showToast("Digite o nome do cliente primeiro.");
    const entry = {};
    CLIENT_FIELDS.forEach((f) => (entry[f] = (state[f] || "").trim()));
    const list = _loadLocalList(CLIENTS_KEY).filter((x) => _clientKey(x) !== _clientKey(entry));
    list.unshift(entry);
    const trimmed = list.slice(0, 200);
    persistCatalog(trimmed, null);
    showToast("Cliente salvo!");
  });

  $("#btn-equipamentos-salvos").addEventListener("click", () => {
    if ($("#search-equipamentos")) $("#search-equipamentos").value = "";
    renderEquipamentosModal();
    openModal("modal-equipamentos");
  });
  $("#search-equipamentos")?.addEventListener("input", renderEquipamentosModal);

  $("#btn-save-equip").addEventListener("click", () => {
    if (!state.modelo?.trim() && !state.serie?.trim() && !state.cod_produto?.trim()) {
      return showToast("Digite ao menos o Modelo, Série ou Cód. Produto do equipamento.");
    }
    const entry = { cliente_ref: (state.cliente || "").trim() };
    EQUIP_FIELDS.forEach((f) => (entry[f] = (state[f] || "").trim()));
    const key = _equipKey(entry);
    const list = _loadLocalList(EQUIPS_KEY).filter((x) => _equipKey(x) !== key);
    list.unshift(entry);
    const trimmed = list.slice(0, 300);
    persistCatalog(null, trimmed);
    showToast(entry.cliente_ref ? `Equipamento salvo para ${entry.cliente_ref}!` : "Equipamento salvo!");
  });

  // Gemini actions (send lightweight payload without base64 photos/signatures)
  $("#btn-copy-prompt").addEventListener("click", async () => {
    const res = await apiPost("/api/gemini/prompt", { data: stripBinaryFields(state), user_notes: $("#gemini-notes").value });
    const { prompt } = await res.json();
    await navigator.clipboard.writeText(prompt);
    showToast("Copiado! Cole no app Gemini e depois cole a resposta abaixo.");
  });

  $("#btn-share-prompt").addEventListener("click", async () => {
    const res = await apiPost("/api/gemini/prompt", { data: stripBinaryFields(state), user_notes: $("#gemini-notes").value });
    const { prompt } = await res.json();
    if (navigator.share) {
      await navigator.share({ title: "Completar Relatório Técnico", text: prompt });
    } else {
      await navigator.clipboard.writeText(prompt);
      showToast("Copiado para a área de transferência!");
    }
  });

  $("#btn-apply-gemini-reply").addEventListener("click", async () => {
    try {
      const res = await apiPost("/api/gemini/parse", {
        data: stripBinaryFields(state),
        response_text: $("#gemini-paste-reply").value,
      });
      const out = await res.json();
      state = mergePatchedState(state, out.data);
      $("#gemini-paste-reply").value = "";
      saveLocal();
      syncFieldsToUI();
      closeModal("modal-gemini");
      showToast(`Preenchidos ${out.changed.length} campo(s) pelo Gemini!`);
    } catch (e) {
      alert("Não consegui ler a resposta do Gemini: " + e.message);
    }
  });

  $("#btn-run-gemini-api").addEventListener("click", async () => {
    const key = $("#gemini-api-key").value.trim();
    localStorage.setItem(APIKEY_KEY, key);
    const btn = $("#btn-run-gemini-api");
    btn.disabled = true;
    btn.textContent = "⏳ Consultando Gemini...";
    try {
      const res = await apiPost("/api/gemini/complete", {
        data: stripBinaryFields(state),
        api_key: key,
        user_notes: $("#gemini-notes").value,
      });
      const out = await res.json();
      state = mergePatchedState(state, out.data);
      saveLocal();
      syncFieldsToUI();
      closeModal("modal-gemini");
      showToast(`Gemini completou ${out.changed.length} campo(s)!`);
    } catch (e) {
      alert(e.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "⚡ Completar automaticamente agora";
    }
  });

  // Drafts / Template / New
  $("#btn-save-draft").addEventListener("click", async () => {
    const title = `${state.numero_atividade || "Sem OS"} - ${state.cliente || "Sem cliente"}`;
    try {
      const res = await apiPost("/api/drafts", { id: currentDraftId, title, data: state });
      const out = await res.json();
      const updated = Boolean(currentDraftId && out.id === currentDraftId);
      currentDraftId = out.id || currentDraftId;
      loadDraftsModal();
      showToast(updated ? "Rascunho atualizado no servidor!" : "Rascunho salvo no servidor!");
    } catch (e) {
      alert("Erro ao salvar rascunho: " + e.message);
    }
  });

  $("#btn-load-sample").addEventListener("click", async () => {
    const r = await fetch("/api/template-data");
    const { data } = await r.json();
    state = data;
    currentDraftId = null;
    extraFotosExpanded = false;
    normalizeFotos();
    saveLocal();
    syncFieldsToUI();
    closeModal("modal-menu");
    showToast("Dados originais carregados!");
  });

  $("#btn-new-report").addEventListener("click", () => {
    if (!confirm("Limpar o relatório atual e começar um novo?")) return;
    state = JSON.parse(JSON.stringify(schema.empty));
    currentDraftId = null;
    extraFotosExpanded = false;
    normalizeFotos();
    const freshTech = loadSavedTech();
    if (freshTech?.nome_tecnico) state.nome_tecnico = freshTech.nome_tecnico;
    if (freshTech?.assinatura_tecnico) state.assinatura_tecnico = freshTech.assinatura_tecnico;
    saveLocal(true);
    syncFieldsToUI();
    closeModal("modal-menu");
    showToast("Novo relatório iniciado!");
  });

  // Multi-photo upload & extra photos toggle
  $("#btn-multi-fotos")?.addEventListener("click", () => $("#fotos-multi-input")?.click());
  $("#fotos-multi-input")?.addEventListener("change", async (e) => {
    const files = e.target.files;
    if (files?.length) await handleMultiPhotoFiles(files);
    e.target.value = "";
  });

  $("#btn-toggle-extra-fotos")?.addEventListener("click", () => {
    extraFotosExpanded = !extraFotosExpanded;
    updateExtraPanelVisibility();
  });

  // Export PDF & XLSM
  $("#btn-gerar-pdf").addEventListener("click", generatePdf);
  $("#btn-compartilhar-pdf").addEventListener("click", async () => {
    if (!lastPdfBlob) return;
    const file = new File([lastPdfBlob], lastPdfName, { type: "application/pdf" });
    await navigator.share({ title: lastPdfName, files: [file] });
  });

  $("#btn-baixar-xlsm").addEventListener("click", async () => {
    const btn = $("#btn-baixar-xlsm");
    btn.disabled = true;
    try {
      const res = await apiPost("/api/export/xlsm", { data: state });
      const blob = await res.blob();
      const num = (state.numero_atividade || "Relatorio").replace(/[^A-Za-z0-9_-]+/g, "_");
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `Relatorio_${num}.xlsm`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      showToast("Excel (.xlsm) baixado!");
    } catch (e) {
      alert("Erro ao gerar Excel: " + e.message);
    } finally {
      btn.disabled = false;
    }
  });

  syncFieldsToUI();
  updateBottomButtons();
  syncCatalogWithServer();
}

init();

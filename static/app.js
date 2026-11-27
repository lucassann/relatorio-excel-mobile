const STORAGE_KEY = "ir_relatorio_atual_v1";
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
let lastPdfName = "Relatorio.pdf";
let sigPads = {};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function showToast(msg, ms = 2600) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), ms);
}

function saveLocal() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch (e) {
    console.warn("LocalStorage cheio:", e);
  }
  refreshMissingCount();
}

async function apiPost(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(txt || `Erro HTTP ${res.status}`);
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

function syncFieldsToUI() {
  $$("[data-field]").forEach((el) => {
    const k = el.dataset.field;
    el.value = state[k] ?? "";
  });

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
    card.innerHTML = `<h3 class="card-title">${secName}</h3>`;
    items.forEach((q) => {
      const val = (state.slam_respostas && state.slam_respostas[q.id]) || "";
      const row = document.createElement("div");
      row.className = "slam-item";
      row.innerHTML = `
        <div class="slam-q"><strong>${q.num}</strong>${q.text}</div>
        <div class="seg-group">
          <button type="button" class="seg-btn ${val === "NA" ? "active-NA" : ""}" data-qid="${q.id}" data-ans="NA">NA</button>
          <button type="button" class="seg-btn ${val === "SIM" ? "active-SIM" : ""}" data-qid="${q.id}" data-ans="SIM">SIM</button>
          <button type="button" class="seg-btn ${val === "NAO" ? "active-NAO" : ""}" data-qid="${q.id}" data-ans="NAO">NÃO</button>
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
      state.slam_respostas[qid] = state.slam_respostas[qid] === ans ? "" : ans;
      saveLocal();
      renderSlamQuestions();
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
        <div class="field"><label>Qtd</label><input type="number" data-k="qtd" value="${escapeHtml(item.qtd || "")}" placeholder="1" /></div>
      </div>
    `;
    $("[data-del]", div).addEventListener("click", () => {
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
    div.innerHTML = `
      <div class="item-row-head">
        <span>Dia #${idx + 1}</span>
        ${list.length > 1 ? `<button type="button" class="btn btn-sm btn-outline" data-del="${idx}">Remover</button>` : ""}
      </div>
      <div class="grid-3">
        <div class="field"><label>Data</label><input type="date" data-hk="data" value="${escapeHtml(h.data || "")}" /></div>
        <div class="field"><label>KM Ida</label><input type="number" step="0.1" data-hk="km_ida" value="${escapeHtml(h.km_ida || "")}" placeholder="0" /></div>
        <div class="field"><label>KM Volta</label><input type="number" step="0.1" data-hk="km_volta" value="${escapeHtml(h.km_volta || "")}" placeholder="0" /></div>
      </div>
      <div class="time-grid">
        <div class="field"><label>Ida Normal Saída</label><input type="time" data-hk="ida_norm_saida" value="${escapeHtml(h.ida_norm_saida || "")}" /></div>
        <div class="field"><label>Ida Normal Chegada</label><input type="time" data-hk="ida_norm_chegada" value="${escapeHtml(h.ida_norm_chegada || "")}" /></div>
        <div class="field"><label>Execução Normal Início</label><input type="time" data-hk="exec_norm_inicio" value="${escapeHtml(h.exec_norm_inicio || "")}" /></div>
        <div class="field"><label>Execução Normal Término</label><input type="time" data-hk="exec_norm_termino" value="${escapeHtml(h.exec_norm_termino || "")}" /></div>
        <div class="field"><label>Volta Normal Saída</label><input type="time" data-hk="volta_norm_saida" value="${escapeHtml(h.volta_norm_saida || "")}" /></div>
        <div class="field"><label>Volta Normal Chegada</label><input type="time" data-hk="volta_norm_chegada" value="${escapeHtml(h.volta_norm_chegada || "")}" /></div>
      </div>
      <details style="margin-top:6px;">
        <summary style="font-size:12px;font-weight:600;color:#2563eb;cursor:pointer;">+ Horários Extras e Ad. Noturno (se houver)</summary>
        <div class="time-grid" style="margin-top:8px;">
          <div class="field"><label>Ida Extra Saída</label><input type="time" data-hk="ida_extra_saida" value="${escapeHtml(h.ida_extra_saida || "")}" /></div>
          <div class="field"><label>Ida Extra Chegada</label><input type="time" data-hk="ida_extra_chegada" value="${escapeHtml(h.ida_extra_chegada || "")}" /></div>
          <div class="field"><label>Exec. Extra Início</label><input type="time" data-hk="exec_extra_inicio" value="${escapeHtml(h.exec_extra_inicio || "")}" /></div>
          <div class="field"><label>Exec. Extra Término</label><input type="time" data-hk="exec_extra_termino" value="${escapeHtml(h.exec_extra_termino || "")}" /></div>
          <div class="field"><label>Volta Extra Saída</label><input type="time" data-hk="volta_extra_saida" value="${escapeHtml(h.volta_extra_saida || "")}" /></div>
          <div class="field"><label>Volta Extra Chegada</label><input type="time" data-hk="volta_extra_chegada" value="${escapeHtml(h.volta_extra_chegada || "")}" /></div>
          <div class="field"><label>Ad. Noturno (hrs)</label><input type="number" step="0.5" data-hk="ad_noturno" value="${escapeHtml(h.ad_noturno || "")}" placeholder="0" /></div>
        </div>
      </details>
    `;
    const delBtn = $("[data-del]", div);
    if (delBtn) {
      delBtn.addEventListener("click", () => {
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
      <div class="field"><input type="number" step="0.01" data-ok="valor" value="${escapeHtml(it.valor || "")}" placeholder="Valor R$" /></div>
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
        const max = 1200;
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
        resolve(cv.toDataURL("image/jpeg", 0.82));
      };
      img.onerror = reject;
      img.src = reader.result;
    };
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function renderFotos() {
  const root = $("#fotos-grid");
  root.innerHTML = "";
  state.fotos = state.fotos || Array.from({ length: 6 }, () => ({ image_data: "", legenda: "" }));
  state.fotos.forEach((f, idx) => {
    const card = document.createElement("div");
    card.className = "photo-card";
    card.innerHTML = `
      <div class="item-row-head">
        <span>Foto ${idx + 1}</span>
        ${f.image_data ? `<button type="button" class="btn btn-sm btn-outline" data-rem="${idx}">Remover</button>` : ""}
      </div>
      ${
        f.image_data
          ? `<img class="photo-preview" src="${f.image_data}" alt="Foto ${idx + 1}" />`
          : `<div class="photo-placeholder">Sem foto</div>`
      }
      <input type="file" accept="image/*" style="display:none;" id="foto-input-${idx}" />
      <button type="button" class="btn btn-sm btn-outline" style="width:100%;margin-bottom:8px;" data-pick="${idx}">📷 Tirar / Escolher Foto</button>
      <input type="text" data-cap="${idx}" value="${escapeHtml(f.legenda || "")}" placeholder="Legenda da foto ${idx + 1}" />
    `;
    $(`[data-pick="${idx}"]`, card).addEventListener("click", () => $(`#foto-input-${idx}`, card).click());
    $(`#foto-input-${idx}`, card).addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      try {
        state.fotos[idx].image_data = await compressPhotoFile(file);
        saveLocal();
        renderFotos();
      } catch {
        showToast("Não foi possível carregar a imagem.");
      }
    });
    const remBtn = $(`[data-rem="${idx}"]`, card);
    if (remBtn) {
      remBtn.addEventListener("click", () => {
        state.fotos[idx].image_data = "";
        saveLocal();
        renderFotos();
      });
    }
    $(`[data-cap="${idx}"]`, card).addEventListener("input", (e) => {
      state.fotos[idx].legenda = e.target.value;
      saveLocal();
    });
    root.appendChild(card);
  });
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
    .replaceAll('"', "&quot;");
}

async function refreshMissingCount() {
  if (!state) return;
  try {
    const res = await apiPost("/api/missing", { data: state });
    const { missing } = await res.json();
    const badge = $("#missing-badge");
    badge.textContent = missing.length ? `${missing.length} pendentes` : "Tudo pronto";
    badge.classList.toggle("ok", missing.length === 0);

    const ul = $("#missing-list-preview");
    ul.innerHTML = missing.length
      ? missing.map((m) => `<li>${escapeHtml(m.label)}</li>`).join("")
      : '<li style="color:#15803d;">Todos os campos principais foram preenchidos!</li>';
  } catch (e) {
    console.warn(e);
  }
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
    row.innerHTML = `
      <div class="item-row-head">
        <span>${escapeHtml(d.title)}</span>
        <div style="display:flex;gap:6px;">
          <button type="button" class="btn btn-sm btn-accent" data-open="${d.id}">Abrir</button>
          <button type="button" class="btn btn-sm btn-outline" data-del="${d.id}">🗑️</button>
        </div>
      </div>
      <div class="hint" style="margin:0;">${escapeHtml(d.updated_at || "")}</div>
    `;
    $("[data-open]", row).addEventListener("click", () => {
      state = d.data;
      saveLocal();
      syncFieldsToUI();
      closeModal("modal-menu");
      showToast("Rascunho carregado!");
    });
    $("[data-del]", row).addEventListener("click", async () => {
      await fetch(`/api/drafts/${d.id}`, { method: "DELETE" });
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
      list.splice(idx, 1);
      persistCatalog(null, list);
      renderEquipamentosModal();
    });
    root.appendChild(row);
  });
}

async function generatePdf() {
  const btn = $("#btn-gerar-pdf");
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = "⏳ Gerando PDF (layout original)...";
  try {
    const res = await apiPost("/api/export/pdf", { data: state });
    lastPdfBlob = await res.blob();
    const num = (state.numero_atividade || "Relatorio").replace(/[^A-Za-z0-9_-]+/g, "_");
    lastPdfName = `Relatorio_${num}.pdf`;
    const url = URL.createObjectURL(lastPdfBlob);
    $("#pdf-preview-frame").src = url;
    $("#pdf-download-link").href = url;
    $("#pdf-download-link").download = lastPdfName;
    $("#pdf-result-box").style.display = "block";
    if (navigator.canShare && navigator.canShare({ files: [new File([lastPdfBlob], lastPdfName, { type: "application/pdf" })] })) {
      $("#btn-compartilhar-pdf").style.display = "inline-flex";
    }
    showToast("PDF gerado com sucesso!");
  } catch (e) {
    alert("Erro ao gerar PDF: " + e.message);
  } finally {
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

  const savedRaw = localStorage.getItem(STORAGE_KEY);
  state = savedRaw ? JSON.parse(savedRaw) : schema.empty;
  const savedTech = JSON.parse(localStorage.getItem(TECH_KEY) || "null");
  if (!state.nome_tecnico && savedTech?.nome_tecnico) state.nome_tecnico = savedTech.nome_tecnico;
  if (!state.assinatura_tecnico && savedTech?.assinatura_tecnico) state.assinatura_tecnico = savedTech.assinatura_tecnico;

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

  // Simple field bindings
  $$("[data-field]").forEach((el) => {
    const evt = el.tagName === "SELECT" ? "change" : "input";
    el.addEventListener(evt, () => {
      state[el.dataset.field] = el.value;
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
      saveLocal();
      syncFieldsToUI();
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
      saveLocal();
      syncFieldsToUI();
    });
  });

  $("#btn-slam-padrao").addEventListener("click", () => {
    schema.slam_questions.forEach((q) => {
      state.slam_respostas[q.id] = q.default;
    });
    state.slam_loto_padrao = "ingersoll";
    saveLocal();
    syncFieldsToUI();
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
    state.horarios.push({ data: new Date().toISOString().slice(0, 10) });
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
    b.addEventListener("click", () => openModal("modal-gemini"))
  );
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

  // Gemini actions
  $("#btn-copy-prompt").addEventListener("click", async () => {
    const res = await apiPost("/api/gemini/prompt", { data: state, user_notes: $("#gemini-notes").value });
    const { prompt } = await res.json();
    await navigator.clipboard.writeText(prompt);
    showToast("Copiado! Cole no app Gemini e depois cole a resposta abaixo.");
  });

  $("#btn-share-prompt").addEventListener("click", async () => {
    const res = await apiPost("/api/gemini/prompt", { data: state, user_notes: $("#gemini-notes").value });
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
        data: state,
        response_text: $("#gemini-paste-reply").value,
      });
      const out = await res.json();
      state = out.data;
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
        data: state,
        api_key: key,
        user_notes: $("#gemini-notes").value,
      });
      const out = await res.json();
      state = out.data;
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
    await apiPost("/api/drafts", { title, data: state });
    loadDraftsModal();
    showToast("Rascunho salvo no servidor!");
  });

  $("#btn-load-sample").addEventListener("click", async () => {
    const r = await fetch("/api/template-data");
    const { data } = await r.json();
    state = data;
    saveLocal();
    syncFieldsToUI();
    closeModal("modal-menu");
    showToast("Dados originais carregados!");
  });

  $("#btn-new-report").addEventListener("click", () => {
    if (!confirm("Limpar o relatório atual e começar um novo?")) return;
    state = JSON.parse(JSON.stringify(schema.empty));
    if (savedTech?.nome_tecnico) state.nome_tecnico = savedTech.nome_tecnico;
    if (savedTech?.assinatura_tecnico) state.assinatura_tecnico = savedTech.assinatura_tecnico;
    saveLocal();
    syncFieldsToUI();
    closeModal("modal-menu");
    showToast("Novo relatório iniciado!");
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
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `Relatorio_${num}.xlsm`;
      a.click();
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

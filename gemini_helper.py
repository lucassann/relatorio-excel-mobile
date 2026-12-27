"""Assistente Gemini: detecta campos faltantes, gera prompt para copiar/colar e integra com API."""

from __future__ import annotations

import copy
import json
import re
import unicodedata
from typing import Any

import requests

from excel_engine import SLAM_QUESTIONS

FIELD_LABELS = {
    "numero_atividade": "Nº da Atividade (OS/SA)",
    "data": "Data do atendimento",
    "numero_visita": "Número da Visita",
    "cliente": "Nome do Cliente",
    "contato": "Contato no Cliente",
    "depto": "Departamento",
    "email": "E-mail do Cliente",
    "tel_comercial": "Telefone Comercial",
    "tel_celular": "Telefone Celular",
    "endereco": "Endereço",
    "cnpj": "CNPJ",
    "cod_produto": "Código do Produto (Equipamento)",
    "modelo": "Modelo do Compressor/Equipamento",
    "serie": "Número de Série",
    "lubrificante": "Lubrificante",
    "vazao_cfm": "Vazão (CFM)",
    "pressao": "Pressão (bar/psi)",
    "hrs_totais": "Horas Totais",
    "manutencao_realizada": "Manutenção Realizada (ex: 2000, 4000, 8000, Outro)",
    "hrs_ano": "Horas / Ano",
    "potencia": "Potência (HP/kW)",
    "hrs_carga": "Horas em Carga",
    "tipo_servico": "Tipo de Serviço",
    "tipo_cobranca": "Tipo de Cobrança",
    "prioridade": "Prioridade",
    "horas_estimadas_retorno": "Horas Estimadas para Retorno",
    "motivo_atendimento": "Motivo do atendimento solicitado pelo cliente",
    "estado_inicial": "Estado da máquina no início do atendimento (alarmes / defeitos)",
    "diagnostico_aplicado": "Diagnóstico a ser aplicado",
    "servicos_executados": "Descrição dos serviços executados",
    "estado_final": "Conclusão: Estado final da máquina após o atendimento",
    "novo_atendimento": "Conclusão: Haverá novo atendimento e serviços a executar",
    "enviar_oficina": "Conclusão: Necessidade de enviar máquina para oficina",
    "nome_cliente": "Nome do responsável (Cliente)",
    "nome_tecnico": "Nome do Técnico de Serviço",
    "slam_loto_padrao": "SLAM 5.4 Padrão LOTO (ingersoll ou cliente)",
}

JSON_FIELDS_TEMPLATE = {
    "numero_atividade": "",
    "data": "YYYY-MM-DD",
    "numero_visita": "",
    "cliente": "",
    "contato": "",
    "depto": "",
    "email": "",
    "tel_comercial": "",
    "tel_celular": "",
    "endereco": "",
    "cnpj": "",
    "cod_produto": "",
    "modelo": "",
    "serie": "",
    "lubrificante": "",
    "vazao_cfm": "",
    "pressao": "",
    "hrs_totais": "",
    "manutencao_realizada": "",
    "hrs_ano": "",
    "potencia": "",
    "hrs_carga": "",
    "tipo_servico": "",
    "tipo_cobranca": "",
    "prioridade": "",
    "horas_estimadas_retorno": "",
    "pecas_aplicadas": [{"codigo": "", "descricao": "", "qtd": ""}],
    "pecas_recomendadas": [{"codigo": "", "descricao": "", "qtd": ""}],
    "motivo_atendimento": "",
    "estado_inicial": "",
    "diagnostico_aplicado": "",
    "servicos_executados": "",
    "estado_final": "",
    "novo_atendimento": "",
    "enviar_oficina": "",
    "nome_cliente": "",
    "nome_tecnico": "",
    "slam_observacoes": "",
    "slam_loto_padrao": "ingersoll",
    "slam_respostas": {},
}


def strip_binary_fields(data: dict[str, Any]) -> dict[str, Any]:
    """Return a lightweight copy of report data without base64 photos/signatures."""
    clean = copy.deepcopy(data)
    clean.pop("assinatura_cliente", None)
    clean.pop("assinatura_tecnico", None)
    if "fotos" in clean:
        clean["fotos"] = [
            {"slot": i + 1, "tem_foto": bool(f.get("image_data") or f.get("tem_foto")), "legenda": f.get("legenda", "")}
            for i, f in enumerate(clean.get("fotos") or [])
        ]
    return clean


def find_missing_fields(data: dict[str, Any]) -> list[dict[str, str]]:
    """Return list of empty/missing fields across the 3 tabs."""
    missing: list[dict[str, str]] = []
    for key, label in FIELD_LABELS.items():
        val = str(data.get(key, "") or "").strip()
        if not val:
            missing.append({"field": key, "label": label})

    respostas = data.get("slam_respostas") or {}
    slam_empty = [q["id"] for q in SLAM_QUESTIONS if not str(respostas.get(q["id"], "") or "").strip()]
    if slam_empty:
        missing.append({
            "field": "slam_respostas",
            "label": f"Checklist SLAM TOOL ({len(slam_empty)} perguntas sem resposta: {', '.join(slam_empty[:6])}{'...' if len(slam_empty) > 6 else ''})",
        })

    horarios = data.get("horarios") or []
    has_exec = any(h.get("exec_norm_inicio") or h.get("exec_extra_inicio") for h in horarios)
    if not has_exec:
        missing.append({"field": "horarios", "label": "Horários de deslocamento / execução (aba REL.)"})

    return missing


def build_gemini_prompt(data: dict[str, Any], user_notes: str = "") -> str:
    """Build a copy-paste prompt for the Gemini mobile app or Gemini API."""
    clean = strip_binary_fields(data)
    missing = find_missing_fields(data)
    filled = {k: v for k, v in clean.items() if v not in ("", [], {}, None)}

    missing_lines = "\n".join(f"- {m['field']}: {m['label']}" for m in missing) or "- Nenhum campo obrigatório vazio; revise e melhore a clareza técnica se necessário."
    notes_block = f"\nOBSERVAÇÕES / RASCUNHO DO TÉCNICO (texto livre ou ditado por voz):\n{user_notes.strip()}\n" if user_notes.strip() else ""

    return f"""Você é um assistente técnico especialista em relatórios de manutenção de compressores (Ingersoll Rand) em português do Brasil.

Recebi um relatório técnico de serviço com 3 abas (SLAM TOOL, REL. e COMP. REL.).
Abaixo estão os dados já preenchidos e a lista do que ainda está faltando.

DADOS JÁ PREENCHIDOS (JSON):
{json.dumps(filled, ensure_ascii=False, indent=2)}
{notes_block}
CAMPOS QUE ESTÃO FALTANDO:
{missing_lines}

INSTRUÇÕES:
1. Complete APENAS os campos que estão faltando (ou extraia das observações do técnico / imagens enviadas junto com esta mensagem).
2. Não invente números de série, CNPJ, valores financeiros ou datas se não estiverem nas observações — nesses casos, mantenha "" (vazio).
3. Para textos técnicos (motivo_atendimento, estado_inicial, diagnostico_aplicado, servicos_executados, estado_final, novo_atendimento, enviar_oficina), escreva de forma clara, objetiva e profissional com base no contexto e nas observações.
4. Para slam_respostas, use apenas "SIM", "NAO" ou "NA" para os IDs pendentes.
5. Responda SOMENTE com um único bloco JSON válido contendo os campos completados (pode incluir só os campos novos/completados), no formato:
```json
{{
  "campo": "valor"
}}
```"""


def _extract_json_block(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if not raw:
        raise ValueError("A resposta está vazia.")

    # Prefer fenced ```json ... ```
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    candidate = m.group(1).strip() if m else raw

    # Fallback: first { to last }
    if not candidate.startswith("{"):
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start != -1 and end > start:
            candidate = candidate[start : end + 1]

    parsed = json.loads(candidate)
    if not isinstance(parsed, dict):
        raise ValueError("O JSON retornado não é um objeto chave-valor.")
    return parsed


REPORT_TEXT_FIELDS: list[tuple[str, str]] = [
    ("motivo_atendimento", "Motivo do atendimento solicitado pelo cliente"),
    ("estado_inicial", "Estado da máquina no início do atendimento (alarmes e defeitos)"),
    ("diagnostico_aplicado", "Diagnóstico a ser aplicado"),
    ("servicos_executados", "Descrição dos serviços executados"),
    ("estado_final", "Estado final da máquina após o atendimento"),
    ("novo_atendimento", "Haverá novo atendimento e serviços a executar"),
    ("enviar_oficina", "Necessidade de enviar a máquina para a oficina"),
]
REPORT_TEXT_FIELD_KEYS = {k for k, _ in REPORT_TEXT_FIELDS}

_STOP_SECTION_MARKERS = (
    "pecas aplicadas",
    "pecas substituidas",
    "pecas trocadas",
    "pecas utilizadas",
    "pecas recomendadas",
    "pecas necessarias",
    "dados do cliente",
    "dados do equipamento",
    "dados da atividade",
    "slam tool",
    "observacoes slam",
    "horarios",
    "despesas",
    "liberacoes",
    "assinatura",
    "relatorio fotografico",
    "fotos",
)

_NON_HEADER_PREFIXES = (
    "nao ",
    "sim ",
    "sem ",
    "foi ",
    "foram ",
    "o equipamento ",
    "a maquina ",
    "equipamento ",
    "maquina ",
    "apos ",
    "durante ",
)


def _normalize_label(text: str) -> str:
    no_accents = "".join(
        ch for ch in unicodedata.normalize("NFKD", text or "")
        if not unicodedata.combining(ch)
    )
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", no_accents.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _clean_markdown_text(text: str) -> str:
    cleaned = text or ""
    # Convert common HTML break/block tags to newlines and strip common inline HTML tags
    cleaned = re.sub(r"</?(?:br|p|div|li|ul|ol|h[1-6]|blockquote)\b[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</?(?:b|strong|i|em|u|span|code|pre|a|small)\b[^>]*>", "", cleaned, flags=re.IGNORECASE)
    # Unwrap <<texto>> or <texto> placeholders while preserving math like "< 18 kg" or "> 50V"
    cleaned = re.sub(r"<<([^<>\n]+)>>", r"\1", cleaned)
    cleaned = re.sub(r"<([^<>\n]+)>", r"\1", cleaned)
    cleaned = cleaned.replace("<>", "")

    lines_out: list[str] = []
    for raw in cleaned.splitlines():
        line = raw.rstrip()
        # Strip markdown emphasis/code ticks
        line = re.sub(r"\*\*(.*?)\*\*", r"\1", line)
        line = re.sub(r"__(.*?)__", r"\1", line)
        line = re.sub(r"`([^`]+)`", r"\1", line)
        # Strip leading markdown blockquote/angle brackets (unless followed by a number like "> 50")
        line = re.sub(r"^\s*[-*•]?\s*(?:>\s*)+(?!\d)", "", line)
        line = re.sub(r"^\s*<+(?!\s*\d)\s*", "", line)
        line = re.sub(r"\s*[<>]+\s*$", "", line)
        line = re.sub(r"^\s*\*\s+", "- ", line)
        lines_out.append(line)
    joined = "\n".join(lines_out).strip()
    return re.sub(r"\n{3,}", "\n\n", joined)


def _match_topic_key(norm_label: str) -> str | None:
    if not norm_label:
        return None

    for marker in _STOP_SECTION_MARKERS:
        if marker in norm_label:
            return "__STOP__"

    if (
        "novo atendimento" in norm_label
        or "proximo atendimento" in norm_label
        or "proxima visita" in norm_label
        or "havera novo" in norm_label
        or "servicos a executar" in norm_label
        or norm_label in ("retorno", "pendencias", "servicos pendentes", "recomendacoes futuras")
    ):
        return "novo_atendimento"

    if (
        ("enviar" in norm_label and "oficina" in norm_label)
        or "envio para oficina" in norm_label
        or "envio a oficina" in norm_label
        or "maquina para a oficina" in norm_label
        or "maquina para oficina" in norm_label
        or norm_label in ("oficina", "necessidade de envio", "enviar oficina")
    ):
        return "enviar_oficina"

    if (
        "estado final" in norm_label
        or "condicao final" in norm_label
        or "situacao final" in norm_label
        or "resultado final" in norm_label
        or "estado da maquina apos" in norm_label
        or "apos o atendimento" in norm_label
        or norm_label == "testes finais"
    ):
        return "estado_final"

    if (
        "motivo" in norm_label
        or "solicitacao do cliente" in norm_label
        or "solicitado pelo cliente" in norm_label
        or norm_label in ("solicitacao", "chamado", "ocorrencia", "relato inicial", "relato do cliente", "queixa")
    ):
        return "motivo_atendimento"

    if (
        "estado inicial" in norm_label
        or "estado da maquina no inicio" in norm_label
        or "no inicio do atendimento" in norm_label
        or "condicao inicial" in norm_label
        or "situacao inicial" in norm_label
        or "alarmes e defeitos" in norm_label
        or "alarmes ou defeitos" in norm_label
        or "defeitos encontrados" in norm_label
        or "inspecao inicial" in norm_label
        or "avaliacao inicial" in norm_label
    ):
        return "estado_inicial"

    if (
        "diagnostico" in norm_label
        or "causa raiz" in norm_label
        or "causa provavel" in norm_label
        or "analise tecnica" in norm_label
        or "plano de acao" in norm_label
        or "acoes necessarias" in norm_label
    ):
        return "diagnostico_aplicado"

    if (
        "servicos executados" in norm_label
        or "descricao dos servicos" in norm_label
        or "servicos realizados" in norm_label
        or "atividades realizadas" in norm_label
        or "atividades executadas" in norm_label
        or "procedimentos realizados" in norm_label
        or "procedimentos executados" in norm_label
        or "trabalhos realizados" in norm_label
        or "intervencoes realizadas" in norm_label
        or "o que foi feito" in norm_label
        or "execucao do servico" in norm_label
    ):
        return "servicos_executados"

    if norm_label in ("conclusao", "conclusao do atendimento", "conclusao tecnica", "consideracoes finais"):
        return "__CONCLUSAO__"

    return None


def _strip_heading_decorations(line: str) -> tuple[str, bool, bool]:
    """Strip markdown prefixes/bullets/numbering. Returns (clean, is_md_heading, is_bold)."""
    s = line.strip()
    is_md_heading = bool(re.match(r"^#{1,6}\s+", s))
    s = re.sub(r"^#{1,6}\s*", "", s)
    s = re.sub(r"^>+\s*", "", s)
    s = re.sub(r"^[-*•]\s+", "", s)
    # Strip leading emojis/symbols (non-ascii symbols) before optional numbering
    s = re.sub(r"^[^\w\sÀ-ÿ]+", "", s).strip()
    is_bold = bool(re.match(r"^\*\*[^*]+\*\*\s*$", s) or re.match(r"^__[^_]+__\s*$", s))
    s = s.replace("**", "").replace("__", "").replace("`", "").strip()
    # Strip leading numbering like "1.", "1)", "1 -", "3.1 -"
    s = re.sub(r"^(?:\d+(?:\.\d+)*)\s*[.):\-–—]\s*", "", s).strip()
    return s, is_md_heading, is_bold


def _detect_topic_line(raw_line: str) -> tuple[str | None, str]:
    """Check if raw_line starts a known topic section. Returns (topic_key, inline_content)."""
    s = raw_line.strip()
    if not s:
        return None, ""

    cleaned, is_md_heading, is_bold = _strip_heading_decorations(s)
    if not cleaned:
        return None, ""

    # Pattern 1: "Label: inline content" or "Label:"
    if ":" in cleaned:
        left, right = cleaned.split(":", 1)
        left_clean = left.strip().rstrip("-–—").strip()
        if 0 < len(left_clean) <= 95:
            matched = _match_topic_key(_normalize_label(left_clean))
            if matched:
                return matched, right.strip()

    # Pattern 2: Heading without colon (markdown #, bold **...**, ALL CAPS, or short title without trailing period)
    if len(cleaned) <= 85:
        norm = _normalize_label(cleaned)
        is_all_caps = cleaned.isupper() and any(c.isalpha() for c in cleaned)
        looks_like_sentence = cleaned.endswith(".") or norm.startswith(_NON_HEADER_PREFIXES)
        if is_md_heading or is_bold or is_all_caps or not looks_like_sentence:
            matched = _match_topic_key(norm)
            if matched:
                return matched, ""

    return None, ""


def parse_report_text_topics(text: str) -> tuple[dict[str, str], dict[str, Any]]:
    """Parse pasted Gemini response (JSON or topic-structured Portuguese text) into report text fields."""
    raw = (text or "").strip()
    if not raw:
        return {}, {"method": "none", "matched": []}

    # 1. Try JSON first if the pasted text contains a JSON object
    try:
        patch = _extract_json_block(raw)
        fields: dict[str, str] = {}
        for key, _ in REPORT_TEXT_FIELDS:
            val = patch.get(key)
            if val not in (None, ""):
                fields[key] = _clean_markdown_text(str(val))
        if fields:
            return fields, {"method": "json", "matched": list(fields.keys())}
    except Exception:
        pass

    # 2. Topic-based markdown/plain-text parser
    buckets: dict[str, list[str]] = {}
    current_key: str | None = None
    has_explicit_estado_final = False

    for raw_line in raw.splitlines():
        stripped = raw_line.strip()
        if re.match(r"^[-*_=]{3,}\s*$", stripped):
            if buckets:
                current_key = None
            continue

        topic_key, inline_val = _detect_topic_line(raw_line)
        if topic_key == "__STOP__":
            current_key = None
            continue

        if topic_key == "__CONCLUSAO__":
            # Umbrella "Conclusão:" header: map to estado_final only if no explicit "Estado final" overrides it
            if not has_explicit_estado_final:
                current_key = "estado_final"
                if inline_val:
                    buckets.setdefault("estado_final", []).append(inline_val)
            else:
                current_key = None
            continue

        if topic_key:
            if topic_key == "estado_final":
                if not has_explicit_estado_final:
                    buckets["estado_final"] = []
                has_explicit_estado_final = True
            current_key = topic_key
            buckets.setdefault(current_key, [])
            if inline_val:
                buckets[current_key].append(inline_val)
            continue

        if current_key is not None:
            buckets.setdefault(current_key, []).append(raw_line)

    fields_out: dict[str, str] = {}
    for key, _ in REPORT_TEXT_FIELDS:
        lines = buckets.get(key)
        if not lines:
            continue
        cleaned = _clean_markdown_text("\n".join(lines))
        if cleaned:
            fields_out[key] = cleaned

    matched = list(fields_out.keys())
    return fields_out, {"method": "topics" if matched else "none", "matched": matched}


def format_report_texts_for_copy(data: dict[str, Any]) -> str:
    """Format the 7 narrative report fields with topic headers for easy copy-paste into Gemini."""
    blocks = []
    for key, label in REPORT_TEXT_FIELDS:
        val = str(data.get(key, "") or "").strip()
        blocks.append(f"{label}:\n{val or '(vazio)'}")
    return "\n\n".join(blocks)


def build_report_text_prompt(data: dict[str, Any], raw_text: str = "") -> str:
    """Build a focused prompt to improve/organize ONLY the 7 narrative report fields."""
    source_block = raw_text.strip() if raw_text.strip() else format_report_texts_for_copy(data)
    topics_list = "\n".join(f"- **{label}:**" for _, label in REPORT_TEXT_FIELDS)

    return f"""Você é um assistente técnico especialista em relatórios de manutenção de compressores (Ingersoll Rand) em português do Brasil.

Melhore a clareza, ortografia e tom técnico profissional do texto abaixo e organize-o EXCLUSIVAMENTE nestes 7 tópicos do relatório (sem inventar números de série, datas ou dados não informados):

{topics_list}

TEXTO / ANOTAÇÕES DO TÉCNICO:
{source_block}

REGRAS DE RESPOSTA:
1. Retorne os 7 tópicos exatamente com os títulos acima seguidos de ":" (ex: Motivo do atendimento solicitado pelo cliente:).
2. Não inclua dados de cliente, horários, valores ou assinaturas — somente os 7 tópicos de texto do relatório.
3. Em "Descrição dos serviços executados", use passos numerados claros (1., 2., 3...).
4. Escreva texto limpo, sem citações (>), sem tags (<...>) e sem formatação Markdown excessiva.
5. Se algum tópico não tiver informação no texto acima, deixe uma frase objetiva padrão apenas quando evidente pelo contexto, ou escreva "(não informado)"."""


def parse_gemini_response(
    response_text: str,
    current_data: dict[str, Any],
    overwrite_existing: bool = False,
) -> tuple[dict[str, Any], list[str]]:
    """Parse Gemini reply (JSON or topic-formatted text) and merge into current_data."""
    try:
        patch: dict[str, Any] = _extract_json_block(response_text)
    except Exception:
        topic_fields, info = parse_report_text_topics(response_text)
        if not topic_fields:
            raise ValueError(
                "Não encontrei JSON nem tópicos reconhecidos do relatório no texto colado."
            )
        patch = topic_fields
        _ = info

    updated = copy.deepcopy(current_data)
    changed: list[str] = []

    simple_keys = set(FIELD_LABELS.keys()) | {"slam_observacoes"}
    for key in simple_keys:
        if key not in patch:
            continue
        new_val = patch[key]
        if new_val in (None, ""):
            continue
        cur_val = str(updated.get(key, "") or "").strip()
        if overwrite_existing or not cur_val:
            updated[key] = _clean_markdown_text(str(new_val)) if key in REPORT_TEXT_FIELD_KEYS else str(new_val).strip()
            changed.append(key)

    if isinstance(patch.get("slam_respostas"), dict):
        cur_slam = updated.setdefault("slam_respostas", {})
        slam_changed = False
        for qid, val in patch["slam_respostas"].items():
            norm = str(val or "").strip().upper()
            if norm == "NÃO":
                norm = "NAO"
            if norm not in ("SIM", "NAO", "NA"):
                continue
            if overwrite_existing or not str(cur_slam.get(qid, "") or "").strip():
                cur_slam[qid] = norm
                slam_changed = True
        if slam_changed:
            changed.append("slam_respostas")

    for list_key in ("pecas_aplicadas", "pecas_recomendadas"):
        if isinstance(patch.get(list_key), list) and patch[list_key]:
            cleaned_items = [
                {
                    "codigo": str(it.get("codigo", "") or "").strip(),
                    "descricao": str(it.get("descricao", "") or "").strip(),
                    "qtd": str(it.get("qtd", "") or "").strip(),
                }
                for it in patch[list_key]
                if isinstance(it, dict) and (it.get("codigo") or it.get("descricao"))
            ]
            if cleaned_items and (overwrite_existing or not updated.get(list_key)):
                updated[list_key] = cleaned_items
                changed.append(list_key)

    if isinstance(patch.get("horarios"), list) and patch["horarios"]:
        cur_h = updated.get("horarios") or []
        has_existing = any(h.get("exec_norm_inicio") or h.get("km_ida") for h in cur_h)
        if overwrite_existing or not has_existing:
            updated["horarios"] = patch["horarios"][:7]
            changed.append("horarios")

    return updated, changed


FALLBACK_MODELS = [
    "gemini-3-flash-preview",
    "gemini-3.8-flash",
    "gemini-flash-latest",
    "gemini-3.5-flash",
]


def _call_gemini_rest(prompt: str, api_key: str, model: str = "gemini-3-flash-preview") -> str:
    """Call Gemini REST API with model fallback and return raw response text."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("Informe uma Gemini API Key válida.")

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2},
    }

    candidates = [model] + [m for m in FALLBACK_MODELS if m != model]
    last_err = ""
    body = None
    for m in candidates:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
        try:
            resp = requests.post(url, params={"key": key}, json=payload, timeout=45)
        except requests.RequestException as exc:
            last_err = str(exc)
            continue
        if resp.status_code == 200:
            body = resp.json()
            break
        last_err = f"{m} ({resp.status_code}): {resp.text[:250]}"
        if resp.status_code not in (404, 429, 500, 503):
            raise RuntimeError(f"Erro na API Gemini ({resp.status_code}): {resp.text[:300]}")

    if body is None:
        raise RuntimeError(f"Não foi possível obter resposta da API Gemini. Último erro: {last_err}")

    try:
        return body["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Resposta inesperada da API Gemini: {body}") from exc


def complete_with_gemini_api(
    data: dict[str, Any],
    api_key: str,
    user_notes: str = "",
    model: str = "gemini-3-flash-preview",
    overwrite_existing: bool = False,
) -> tuple[dict[str, Any], list[str], str]:
    """Call Gemini REST API directly to complete missing report fields (with model fallback)."""
    prompt = build_gemini_prompt(data, user_notes=user_notes)
    text = _call_gemini_rest(prompt, api_key=api_key, model=model)
    updated, changed = parse_gemini_response(text, data, overwrite_existing=overwrite_existing)
    return updated, changed, text


def organize_report_texts_with_gemini_api(
    raw_text: str,
    current_data: dict[str, Any],
    api_key: str,
    model: str = "gemini-3-flash-preview",
) -> tuple[dict[str, str], str]:
    """Use Gemini REST API to rewrite/split pasted text ONLY into the 7 narrative report fields."""
    source = (raw_text or "").strip() or format_report_texts_for_copy(current_data)
    if not source.strip():
        raise ValueError("Cole um texto ou preencha algum tópico antes de organizar com IA.")

    keys_desc = "\n".join(f'- "{k}": {label}' for k, label in REPORT_TEXT_FIELDS)
    prompt = f"""Você é um assistente técnico especialista em relatórios de manutenção de compressores (Ingersoll Rand) em português do Brasil.

Recebi o texto/rascunho abaixo. Melhore a redação técnica e distribua o conteúdo EXCLUSIVAMENTE nos 7 campos narrativos do relatório:
{keys_desc}

TEXTO DO TÉCNICO:
{source}

INSTRUÇÕES:
1. Não invente dados técnicos, números de série, valores ou datas não presentes no texto.
2. Mantenha vazio ("") qualquer campo para o qual não haja informação suficiente no texto.
3. Em "servicos_executados", organize em passos numerados claros (1., 2., 3...).
4. Responda SOMENTE com um único bloco JSON válido contendo apenas as chaves aplicáveis dentre as 7 acima."""

    text = _call_gemini_rest(prompt, api_key=api_key, model=model)
    fields, _ = parse_report_text_topics(text)
    if not fields:
        raise RuntimeError("A IA não retornou campos de texto válidos para o relatório.")
    return fields, text

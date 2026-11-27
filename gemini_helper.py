"""Assistente Gemini: detecta campos faltantes, gera prompt para copiar/colar e integra com API."""

from __future__ import annotations

import copy
import json
import re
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
            {"slot": i + 1, "tem_foto": bool(f.get("image_data")), "legenda": f.get("legenda", "")}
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


def parse_gemini_response(
    response_text: str,
    current_data: dict[str, Any],
    overwrite_existing: bool = False,
) -> tuple[dict[str, Any], list[str]]:
    """Parse Gemini JSON reply and merge into current_data. Returns (updated_data, changed_fields)."""
    patch = _extract_json_block(response_text)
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
            updated[key] = str(new_val).strip()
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


def complete_with_gemini_api(
    data: dict[str, Any],
    api_key: str,
    user_notes: str = "",
    model: str = "gemini-3-flash-preview",
    overwrite_existing: bool = False,
) -> tuple[dict[str, Any], list[str], str]:
    """Call Gemini REST API directly to complete missing report fields (with model fallback)."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("Informe uma Gemini API Key válida.")

    prompt = build_gemini_prompt(data, user_notes=user_notes)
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
        text = body["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Resposta inesperada da API Gemini: {body}") from exc

    updated, changed = parse_gemini_response(text, data, overwrite_existing=overwrite_existing)
    return updated, changed, text

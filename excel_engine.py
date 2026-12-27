"""Engine de leitura, preenchimento e exportação PDF/XLSM para o Relatório Técnico."""

from __future__ import annotations

import base64
import copy
import datetime
import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
XDR_NS = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

DEFAULT_TEMPLATE = Path(__file__).parent / "Relatorio Excel.xlsm"

SLAM_QUESTIONS = [
    {"id": "1", "row": 17, "section": "SLAM Geral", "num": "1", "text": "Você possui conhecimento e treinamento para realizar a atividade de acordo com as técnicas e requerimentos da Ingersoll Rand?", "default": "SIM"},
    {"id": "2", "row": 18, "section": "SLAM Geral", "num": "2", "text": "Você está em boas condições físicas e mentais para realizar o trabalho?", "default": "SIM"},
    {"id": "3", "row": 19, "section": "SLAM Geral", "num": "3", "text": "Você sabe quais EPIs são necessários e vai utilizá-los para realizar o trabalho?", "default": "SIM"},
    {"id": "4", "row": 20, "section": "SLAM Geral", "num": "4", "text": "Você solicitará as permissões necessárias? (ex.: trabalho a quente, altura, permissão do cliente)", "default": "SIM"},
    {"id": "5", "row": 21, "section": "SLAM Geral", "num": "5", "text": "Você sabe onde são as rotas de fuga e o que fazer em caso de emergência?", "default": "SIM"},
    {"id": "1.1", "row": 27, "section": "1. Tropeçar / Escorregar / Cair", "num": "1.1", "text": "A área está livre de obstáculos, buracos no piso (dreno, óleos, detritos, lixos, combustíveis e inflamáveis)?", "default": "SIM"},
    {"id": "2.1", "row": 31, "section": "2. Transporte Manual / Ergonomia", "num": "2.1", "text": "Será transportada manualmente apenas carga com peso inferior a 18 kg?", "default": "SIM"},
    {"id": "2.2", "row": 32, "section": "2. Transporte Manual / Ergonomia", "num": "2.2", "text": "O trabalho pode ser realizado com postura adequada?", "default": "SIM"},
    {"id": "2.3", "row": 33, "section": "2. Transporte Manual / Ergonomia", "num": "2.3", "text": "Se precisa elevar carga superior a 18 kg, há equipamento para elevação disponível no local?", "default": "NA"},
    {"id": "2.3a", "row": 34, "section": "2. Transporte Manual / Ergonomia", "num": "Se sim", "text": "Você possui treinamento para operá-lo e inspecionou o equipamento?", "default": "NA"},
    {"id": "2.3b", "row": 35, "section": "2. Transporte Manual / Ergonomia", "num": "Se sim", "text": "Você comunicou levantamento seguro e estratégia de movimentação com as pessoas envolvidas?", "default": "NA"},
    {"id": "3.1", "row": 38, "section": "3. Proteção contra Queda", "num": "3.1", "text": "Será realizado trabalho com altura superior a 1,2 m em área sem guarda-corpo?", "default": "NAO"},
    {"id": "4.1", "row": 42, "section": "4. Escadas", "num": "4.1", "text": "Você vai usar escada?", "default": "NAO"},
    {"id": "4.1a", "row": 43, "section": "4. Escadas", "num": "Se sim", "text": "Você inspecionou a escada, ela está em bom estado e é seguro o uso?", "default": "NA"},
    {"id": "4.2", "row": 45, "section": "4. Escadas", "num": "4.2", "text": "Você vai trabalhar em escada a menos de 3 metros de fonte de energia não protegida?", "default": "NAO"},
    {"id": "5.1", "row": 49, "section": "5. Lockout Tagout (LOTO)", "num": "5.1", "text": "O serviço de manutenção do equipamento será realizado?", "default": "SIM"},
    {"id": "5.1a", "row": 50, "section": "5. Lockout Tagout (LOTO)", "num": "Se sim", "text": "Cliente está notificado que o equipamento será desligado?", "default": "SIM"},
    {"id": "5.2", "row": 51, "section": "5. Lockout Tagout (LOTO)", "num": "5.2", "text": "Fontes de energias identificadas e podem ser bloqueadas (ar, água e eletricidade)?", "default": "SIM"},
    {"id": "5.3", "row": 52, "section": "5. Lockout Tagout (LOTO)", "num": "5.3", "text": "Você usará seu cadeado pessoal com etiqueta e manterá o controle da chave?", "default": "SIM"},
    {"id": "6.1", "row": 56, "section": "6. Trabalho Elétrico", "num": "6.1", "text": "Você vai trabalhar com tensão superior a 50AC ou 120DC?", "default": "NAO"},
    {"id": "6.1a", "row": 57, "section": "6. Trabalho Elétrico", "num": "Se sim", "text": "A manutenção pode ser executada com o equipamento bloqueado e energia ZERO?", "default": "SIM"},
    {"id": "6.1b", "row": 59, "section": "6. Trabalho Elétrico", "num": "Se não", "text": "Formulário EHS 11.04.01.AA preenchido e aprovado pelo Gerente de Serviços?", "default": "NA"},
    {"id": "6.2", "row": 60, "section": "6. Trabalho Elétrico", "num": "6.2", "text": "Exposição à energia elétrica superior a 10 minutos durante todo o dia de trabalho?", "default": "NAO"},
    {"id": "6.3", "row": 61, "section": "6. Trabalho Elétrico", "num": "6.3", "text": "Para testes com equipamento energizado, seguiu os requerimentos IR e usa EPIs para arco voltaico?", "default": "SIM"},
    {"id": "6.3b", "row": 62, "section": "6. Trabalho Elétrico", "num": "6.3", "text": "Será necessário diagnóstico de falha elétrica energizado (>50AC/120DC) com multiteste?", "default": "NAO"},
    {"id": "6.3b_el", "row": 63, "section": "6. Trabalho Elétrico", "num": "Se sim", "text": "Eletricista foi acionado e está disponível para verificações sob suas orientações?", "default": "NA"},
    {"id": "6.3b_ger", "row": 65, "section": "6. Trabalho Elétrico", "num": "Se não", "text": "Gerente de Serviços autorizou realizar o diagnóstico energizado com multiteste?", "default": "NA"},
]

LUBRIFICANTES = [
    "Ultra Coolant",
    "Ultra EL",
    "Ultra FG",
    "0CV Fluid",
    "Techtrol Gold",
    "Turbo Blend",
    "XL 740",
    "Mineral",
]

MANUTENCOES = ["2000", "4000", "6000", "8000", "16000", "40000", "Outro"]

# Photo grid slots on COMP. REL. page 1 (0-indexed cols and rows; 12 cols x 1 row each)
PHOTO_SLOTS = [
    {"from_col": 0, "from_row": 32, "to_col": 12, "to_row": 33, "caption_cell": "A34", "box_w_pt": 342.0, "box_h_pt": 195.0},
    {"from_col": 12, "from_row": 32, "to_col": 24, "to_row": 33, "caption_cell": "M34", "box_w_pt": 342.0, "box_h_pt": 195.0},
    {"from_col": 24, "from_row": 32, "to_col": 36, "to_row": 33, "caption_cell": "Y34", "box_w_pt": 342.0, "box_h_pt": 195.0},
    {"from_col": 0, "from_row": 35, "to_col": 12, "to_row": 36, "caption_cell": "A37", "box_w_pt": 342.0, "box_h_pt": 195.0},
    {"from_col": 12, "from_row": 35, "to_col": 24, "to_row": 36, "caption_cell": "M37", "box_w_pt": 342.0, "box_h_pt": 195.0},
    {"from_col": 24, "from_row": 35, "to_col": 36, "to_row": 36, "caption_cell": "Y37", "box_w_pt": 342.0, "box_h_pt": 195.0},
]

# Extra photo grid slots on COMP. REL. page 2 (2 large columns x 3 rows = 6 big photos, Fotos 7..12)
EXTRA_PHOTO_SLOTS = [
    {"from_col": 0, "from_row": 50, "to_col": 18, "to_row": 51, "caption_cell": "A52", "num_cell": "A50", "box_w_pt": 513.0, "box_h_pt": 355.0},
    {"from_col": 18, "from_row": 50, "to_col": 36, "to_row": 51, "caption_cell": "S52", "num_cell": "S50", "box_w_pt": 513.0, "box_h_pt": 355.0},
    {"from_col": 0, "from_row": 53, "to_col": 18, "to_row": 54, "caption_cell": "A55", "num_cell": "A53", "box_w_pt": 513.0, "box_h_pt": 355.0},
    {"from_col": 18, "from_row": 53, "to_col": 36, "to_row": 54, "caption_cell": "S55", "num_cell": "S53", "box_w_pt": 513.0, "box_h_pt": 355.0},
    {"from_col": 0, "from_row": 56, "to_col": 18, "to_row": 57, "caption_cell": "A58", "num_cell": "A56", "box_w_pt": 513.0, "box_h_pt": 355.0},
    {"from_col": 18, "from_row": 56, "to_col": 36, "to_row": 57, "caption_cell": "S58", "num_cell": "S56", "box_w_pt": 513.0, "box_h_pt": 355.0},
]

TOTAL_PHOTO_SLOTS = len(PHOTO_SLOTS) + len(EXTRA_PHOTO_SLOTS)


def empty_report_data(use_slam_defaults: bool = True) -> dict[str, Any]:
    """Return a clean report dictionary ready to be filled on mobile."""
    today = datetime.date.today().isoformat()
    slam_respostas = {
        q["id"]: (q["default"] if use_slam_defaults else "") for q in SLAM_QUESTIONS
    }
    return {
        "numero_atividade": "",
        "data": today,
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
        "lubrificante": "Ultra Coolant",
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
        "pecas_aplicadas": [],
        "pecas_recomendadas": [],
        "motivo_atendimento": "",
        "estado_inicial": "",
        "diagnostico_aplicado": "",
        "servicos_executados": "",
        "horarios": [
            {
                "data": today,
                "km_ida": "",
                "km_volta": "",
                "ida_extra_saida": "",
                "ida_extra_chegada": "",
                "ida_norm_saida": "",
                "ida_norm_chegada": "",
                "exec_norm_inicio": "",
                "exec_norm_termino": "",
                "exec_extra_inicio": "",
                "exec_extra_termino": "",
                "volta_norm_saida": "",
                "volta_norm_chegada": "",
                "volta_extra_saida": "",
                "volta_extra_chegada": "",
                "ad_noturno": "",
            }
        ],
        "despesas": {
            "passagem_aerea": "",
            "hotel": "",
            "aluguel": "",
            "taxi": "",
            "refeicao": "",
            "pedagio": "",
            "outros": [
                {"descricao": "1", "valor": ""},
                {"descricao": "2", "valor": ""},
                {"descricao": "3", "valor": ""},
                {"descricao": "4", "valor": ""},
            ],
        },
        "liberacoes": [],
        "nome_cliente": "",
        "assinatura_cliente": "",
        "nome_tecnico": "",
        "assinatura_tecnico": "",
        "slam_observacoes": "",
        "slam_loto_padrao": "ingersoll" if use_slam_defaults else "",
        "slam_respostas": slam_respostas,
        "estado_final": "",
        "novo_atendimento": "",
        "enviar_oficina": "",
        "fotos": [{"image_data": "", "legenda": ""} for _ in range(TOTAL_PHOTO_SLOTS)],
    }


def _col_to_idx(col: str) -> int:
    idx = 0
    for ch in col:
        idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return idx


def _split_ref(ref: str) -> tuple[str, int]:
    m = re.match(r"^([A-Za-z]+)(\d+)$", ref)
    if not m:
        raise ValueError(f"Invalid cell ref: {ref}")
    return m.group(1).upper(), int(m.group(2))


def _excel_date_to_iso(val: Any) -> str:
    if val is None or val == "":
        return ""
    try:
        serial = float(val)
        if serial < 1:
            return ""
        dt = datetime.date(1899, 12, 30) + datetime.timedelta(days=int(round(serial)))
        return dt.isoformat()
    except (ValueError, TypeError):
        return str(val)


def _iso_to_excel_date(iso_str: str) -> int | None:
    if not iso_str or not str(iso_str).strip():
        return None
    s = str(iso_str).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y"):
        try:
            dt = datetime.datetime.strptime(s, fmt).date()
            return (dt - datetime.date(1899, 12, 30)).days
        except ValueError:
            continue
    return None


def _excel_time_to_hhmm(val: Any) -> str:
    if val is None or val == "":
        return ""
    try:
        frac = float(val) % 1.0
        total_min = int(round(frac * 24 * 60))
        if total_min >= 24 * 60:
            total_min %= 24 * 60
        return f"{total_min // 60:02d}:{total_min % 60:02d}"
    except (ValueError, TypeError):
        return str(val)


def _hhmm_to_excel_time(hhmm: Any) -> float | None:
    if hhmm is None or str(hhmm).strip() == "":
        return None
    s = str(hhmm).strip()
    m = re.match(r"^(\d{1,2}):(\d{2})$", s)
    if not m:
        try:
            return float(s)
        except ValueError:
            return None
    h, mn = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 24 and 0 <= mn < 60):
        return None
    return (h * 60 + mn) / (24.0 * 60.0)


def _elapsed_hours(start_t: float | None, end_t: float | None) -> float:
    """Return elapsed hours between two Excel day fractions, handling overnight shifts."""
    if start_t is None or end_t is None:
        return 0.0
    diff = (end_t - start_t) * 24.0
    if diff < 0:
        diff += 24.0
    return diff


def _to_number(val: Any) -> float | int | None:
    if val is None or str(val).strip() == "":
        return None
    s = str(val).strip().replace(",", ".")
    try:
        f = float(s)
        return int(f) if f.is_integer() else f
    except ValueError:
        return None


def _load_shared_strings(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    root = etree.fromstring(z.read("xl/sharedStrings.xml"))
    out: list[str] = []
    for si in root.findall(f"{{{MAIN_NS}}}si"):
        out.append("".join(t.text or "" for t in si.iter(f"{{{MAIN_NS}}}t")))
    return out


def _read_cells(xml_bytes: bytes, strings: list[str]) -> dict[str, str]:
    root = etree.fromstring(xml_bytes)
    cells: dict[str, str] = {}
    for c in root.findall(f".//{{{MAIN_NS}}}c"):
        ref = c.attrib.get("r")
        if not ref:
            continue
        t = c.attrib.get("t", "")
        v_el = c.find(f"{{{MAIN_NS}}}v")
        is_el = c.find(f"{{{MAIN_NS}}}is")
        val = ""
        if t == "s" and v_el is not None and v_el.text is not None:
            idx = int(v_el.text)
            val = strings[idx] if 0 <= idx < len(strings) else ""
        elif t == "inlineStr" and is_el is not None:
            val = "".join(x.text or "" for x in is_el.iter(f"{{{MAIN_NS}}}t"))
        elif v_el is not None and v_el.text is not None:
            val = v_el.text
        cells[ref] = val
    return cells


def extract_report_data(xlsm_path: str | Path = DEFAULT_TEMPLATE) -> dict[str, Any]:
    """Extract existing field values from an .xlsm report file."""
    data = empty_report_data(use_slam_defaults=False)
    with zipfile.ZipFile(xlsm_path, "r") as z:
        strings = _load_shared_strings(z)
        c1 = _read_cells(z.read("xl/worksheets/sheet1.xml"), strings)
        c2 = _read_cells(z.read("xl/worksheets/sheet2.xml"), strings)
        c3 = _read_cells(z.read("xl/worksheets/sheet3.xml"), strings)

        # TextBox 3 on REL.
        serv_exec = ""
        if "xl/drawings/drawing2.xml" in z.namelist():
            d2 = etree.fromstring(z.read("xl/drawings/drawing2.xml"))
            for sp in d2.findall(f".//{{{XDR_NS}}}sp"):
                cnv = sp.find(f".//{{{XDR_NS}}}cNvPr")
                if cnv is not None and "CaixaDeTexto" in cnv.attrib.get("name", ""):
                    lines = []
                    for p in sp.findall(f".//{{{A_NS}}}p"):
                        line = "".join(t.text or "" for t in p.findall(f".//{{{A_NS}}}t")).strip("\xa0")
                        lines.append(line)
                    serv_exec = "\n".join(lines).strip()

    data["numero_atividade"] = c2.get("AB3", "").strip()
    data["data"] = _excel_date_to_iso(c2.get("AG8", ""))
    data["numero_visita"] = c2.get("AI9", "").strip()
    data["cliente"] = c2.get("E6", "").strip()
    data["contato"] = c2.get("V6", "").strip()
    data["depto"] = c2.get("AG6", "").strip()
    data["email"] = c2.get("E7", "").strip()
    data["tel_comercial"] = c2.get("W7", "").strip()
    data["tel_celular"] = c2.get("AF7", "").strip()
    data["endereco"] = c2.get("E8", "").strip()
    data["cnpj"] = c2.get("E9", "").strip()

    data["cod_produto"] = c2.get("H11", "").strip()
    data["modelo"] = c2.get("P11", "").strip()
    data["serie"] = c2.get("W11", "").strip()
    data["lubrificante"] = c2.get("H12", "").strip()
    data["vazao_cfm"] = c2.get("P12", "").strip()
    data["pressao"] = c2.get("W12", "").strip()
    data["hrs_totais"] = c2.get("AD12", "").strip()
    data["manutencao_realizada"] = "" if c2.get("H13", "") in ("", "0") else c2.get("H13", "").strip()
    data["hrs_ano"] = "" if c2.get("P13", "") in ("", "0") else c2.get("P13", "").strip()
    data["potencia"] = c2.get("W13", "").strip()
    data["hrs_carga"] = "" if c2.get("AD13", "") in ("", "0") else c2.get("AD13", "").strip()

    data["tipo_servico"] = c2.get("G15", "").strip()
    data["tipo_cobranca"] = c2.get("S15", "").strip()
    data["prioridade"] = c2.get("AD15", "").strip()
    data["horas_estimadas_retorno"] = c2.get("AD18", "").strip()

    for r in range(21, 36):
        cod, desc, qtd = c2.get(f"A{r}", "").strip(), c2.get(f"D{r}", "").strip(), c2.get(f"Q{r}", "").strip()
        if cod or desc or qtd:
            data["pecas_aplicadas"].append({"codigo": cod, "descricao": desc, "qtd": qtd})
        rcod, rdesc, rqtd = c2.get(f"T{r}", "").strip(), c2.get(f"W{r}", "").strip(), c2.get(f"AI{r}", "").strip()
        if rcod or rdesc or rqtd:
            data["pecas_recomendadas"].append({"codigo": rcod, "descricao": rdesc, "qtd": rqtd})

    data["motivo_atendimento"] = c2.get("B39", "").strip()
    data["estado_inicial"] = c2.get("B44", "").strip()
    diag_lines = [c2.get(f"B{r}", "").strip() for r in range(50, 55) if c2.get(f"B{r}", "").strip()]
    data["diagnostico_aplicado"] = "\n".join(diag_lines)
    data["servicos_executados"] = serv_exec

    horarios = []
    for r in range(80, 87):
        row_vals = {
            "data": _excel_date_to_iso(c2.get(f"A{r}", "")),
            "km_ida": c2.get(f"D{r}", "").strip(),
            "km_volta": c2.get(f"F{r}", "").strip(),
            "ida_extra_saida": _excel_time_to_hhmm(c2.get(f"H{r}", "")),
            "ida_extra_chegada": _excel_time_to_hhmm(c2.get(f"J{r}", "")),
            "ida_norm_saida": _excel_time_to_hhmm(c2.get(f"L{r}", "")),
            "ida_norm_chegada": _excel_time_to_hhmm(c2.get(f"N{r}", "")),
            "exec_norm_inicio": _excel_time_to_hhmm(c2.get(f"P{r}", "")),
            "exec_norm_termino": _excel_time_to_hhmm(c2.get(f"R{r}", "")),
            "exec_extra_inicio": _excel_time_to_hhmm(c2.get(f"T{r}", "")),
            "exec_extra_termino": _excel_time_to_hhmm(c2.get(f"V{r}", "")),
            "volta_norm_saida": _excel_time_to_hhmm(c2.get(f"X{r}", "")),
            "volta_norm_chegada": _excel_time_to_hhmm(c2.get(f"Z{r}", "")),
            "volta_extra_saida": _excel_time_to_hhmm(c2.get(f"AB{r}", "")),
            "volta_extra_chegada": _excel_time_to_hhmm(c2.get(f"AD{r}", "")),
            "ad_noturno": c2.get(f"AF{r}", "").strip(),
        }
        if any(row_vals.values()):
            horarios.append(row_vals)
    data["horarios"] = horarios or empty_report_data(False)["horarios"]

    data["despesas"] = {
        "passagem_aerea": c2.get("AI77", "").strip(),
        "hotel": c2.get("AI78", "").strip(),
        "aluguel": c2.get("AI79", "").strip(),
        "taxi": c2.get("AI80", "").strip(),
        "refeicao": c2.get("AI81", "").strip(),
        "pedagio": c2.get("AI82", "").strip(),
        "outros": [
            {"descricao": c2.get(f"AG{r}", str(r - 82)).strip(), "valor": c2.get(f"AI{r}", "").strip()}
            for r in range(83, 87)
        ],
    }

    for r in (92, 93, 94):
        d_txt = c2.get(f"C{r}", "").strip()
        hi = _excel_time_to_hhmm(c2.get(f"G{r}", ""))
        hf = _excel_time_to_hhmm(c2.get(f"I{r}", ""))
        if d_txt or hi or hf:
            data["liberacoes"].append({"descricao": d_txt, "hora_inicio": hi, "hora_termino": hf})

    data["nome_tecnico"] = c1.get("F10", "").strip()
    obs = c1.get("B22", "").strip()
    if obs.lower().startswith("observações:"):
        obs = obs[len("observações:"):].strip()
    data["slam_observacoes"] = obs
    if c1.get("G53", "").strip().upper() == "X":
        data["slam_loto_padrao"] = "ingersoll"
    elif c1.get("K53", "").strip().upper() == "X":
        data["slam_loto_padrao"] = "cliente"

    for q in SLAM_QUESTIONS:
        r = q["row"]
        if c1.get(f"N{r}", "").strip().upper() == "X":
            data["slam_respostas"][q["id"]] = "NA"
        elif c1.get(f"O{r}", "").strip().upper() == "X":
            data["slam_respostas"][q["id"]] = "SIM"
        elif c1.get(f"P{r}", "").strip().upper() == "X":
            data["slam_respostas"][q["id"]] = "NAO"

    data["estado_final"] = c3.get("B17", "").strip()
    data["novo_atendimento"] = c3.get("B23", "").strip()
    data["enviar_oficina"] = c3.get("B29", "").strip()
    for idx, slot in enumerate(PHOTO_SLOTS + EXTRA_PHOTO_SLOTS):
        cap = c3.get(slot["caption_cell"], "").strip()
        if cap:
            data["fotos"][idx]["legenda"] = "" if cap == "IMAGE NOT AVALIABLE" else cap

    return data


def _find_or_create_row(sheet_data: etree._Element, row_num: int) -> etree._Element:
    for row in sheet_data.findall(f"{{{MAIN_NS}}}row"):
        r = int(row.attrib["r"])
        if r == row_num:
            return row
        if r > row_num:
            new_row = etree.Element(f"{{{MAIN_NS}}}row", r=str(row_num))
            row.addprevious(new_row)
            return new_row
    new_row = etree.Element(f"{{{MAIN_NS}}}row", r=str(row_num))
    sheet_data.append(new_row)
    return new_row


def _find_or_create_cell(sheet_data: etree._Element, ref: str) -> etree._Element:
    col_str, row_num = _split_ref(ref)
    target_idx = _col_to_idx(col_str)
    row_el = _find_or_create_row(sheet_data, row_num)
    for c in row_el.findall(f"{{{MAIN_NS}}}c"):
        c_col, _ = _split_ref(c.attrib["r"])
        c_idx = _col_to_idx(c_col)
        if c_idx == target_idx:
            return c
        if c_idx > target_idx:
            new_c = etree.Element(f"{{{MAIN_NS}}}c", r=ref.upper())
            c.addprevious(new_c)
            return new_c
    new_c = etree.Element(f"{{{MAIN_NS}}}c", r=ref.upper())
    row_el.append(new_c)
    return new_c


def _clear_cell_value(cell: etree._Element, keep_formula: bool = False) -> None:
    if not keep_formula:
        for child in list(cell):
            cell.remove(child)
        cell.attrib.pop("t", None)
    else:
        for tag in (f"{{{MAIN_NS}}}v", f"{{{MAIN_NS}}}is"):
            el = cell.find(tag)
            if el is not None:
                cell.remove(el)


def _set_cell_text(sheet_data: etree._Element, ref: str, text: str, keep_formula: bool = False) -> None:
    cell = _find_or_create_cell(sheet_data, ref)
    if text is None or text == "":
        _clear_cell_value(cell, keep_formula=keep_formula)
        if keep_formula:
            cell.attrib.pop("t", None)
        return
    if keep_formula and cell.find(f"{{{MAIN_NS}}}f") is not None:
        _clear_cell_value(cell, keep_formula=True)
        cell.attrib["t"] = "str"
        v = etree.SubElement(cell, f"{{{MAIN_NS}}}v")
        v.text = str(text)
        return
    _clear_cell_value(cell, keep_formula=False)
    cell.attrib["t"] = "inlineStr"
    is_el = etree.SubElement(cell, f"{{{MAIN_NS}}}is")
    t_el = etree.SubElement(is_el, f"{{{MAIN_NS}}}t")
    t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t_el.text = str(text)


def _set_cell_number(sheet_data: etree._Element, ref: str, num: int | float | None, keep_formula: bool = False) -> None:
    cell = _find_or_create_cell(sheet_data, ref)
    if num is None:
        _clear_cell_value(cell, keep_formula=keep_formula)
        if keep_formula:
            v = etree.SubElement(cell, f"{{{MAIN_NS}}}v")
            v.text = "0"
        return
    _clear_cell_value(cell, keep_formula=keep_formula)
    cell.attrib.pop("t", None)
    v = etree.SubElement(cell, f"{{{MAIN_NS}}}v")
    v.text = str(num)


def _update_textbox3(drawing_bytes: bytes, text: str) -> bytes:
    root = etree.fromstring(drawing_bytes)
    lines = (text or "").splitlines() or [""]
    # Estimate wrapped lines at ~95 chars/line and pick font size to fill rows 57..70 cleanly
    est_lines = sum(max(1, (len(ln) + 94) // 95) for ln in lines)
    if est_lines <= 6:
        sz = "1500"
    elif est_lines <= 10:
        sz = "1300"
    elif est_lines <= 14:
        sz = "1100"
    elif est_lines <= 18:
        sz = "950"
    else:
        sz = "850"

    for anchor in root.findall(f"{{{XDR_NS}}}oneCellAnchor"):
        sp = anchor.find(f"{{{XDR_NS}}}sp")
        if sp is None:
            continue
        cnv = sp.find(f".//{{{XDR_NS}}}cNvPr")
        if cnv is not None and "CaixaDeTexto" in cnv.attrib.get("name", ""):
            ext = anchor.find(f"{{{XDR_NS}}}ext")
            if ext is not None:
                ext.set("cy", "3150000")
            xfrm_ext = sp.find(f".//{{{A_NS}}}xfrm/{{{A_NS}}}ext")
            if xfrm_ext is not None:
                xfrm_ext.set("cy", "3150000")
            tx = sp.find(f"{{{XDR_NS}}}txBody")
            if tx is None:
                continue
            for p in tx.findall(f"{{{A_NS}}}p"):
                tx.remove(p)
            for line in lines:
                p = etree.SubElement(tx, f"{{{A_NS}}}p")
                r = etree.SubElement(p, f"{{{A_NS}}}r")
                rpr = etree.SubElement(r, f"{{{A_NS}}}rPr", lang="pt-BR", sz=sz)
                sf = etree.SubElement(rpr, f"{{{A_NS}}}solidFill")
                etree.SubElement(sf, f"{{{A_NS}}}schemeClr", val="tx1")
                etree.SubElement(rpr, f"{{{A_NS}}}latin", typeface="+mn-lt")
                t = etree.SubElement(r, f"{{{A_NS}}}t")
                t.text = line if line else "\u00a0"
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")


def _decode_image_data(data_url: str, max_w: int = 1800, max_h: int = 1800, as_png: bool = False) -> tuple[bytes, str, int, int] | None:
    if not data_url or "base64," not in data_url:
        return None
    try:
        raw = base64.b64decode(data_url.split("base64,", 1)[1])
        img = Image.open(io.BytesIO(raw))
        orig_format = (img.format or "").upper()
        exif_orientation = img.getexif().get(274, 1) if hasattr(img, "getexif") else 1
        img = ImageOps.exif_transpose(img)
        if as_png:
            img = img.convert("RGBA")
            bbox = img.getbbox()
            if bbox:
                img = img.crop(bbox)
            img.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            return buf.getvalue(), "png", img.width, img.height
        # Preserve original JPEG bytes without double compression when already within bounds
        if (
            orig_format == "JPEG"
            and img.mode == "RGB"
            and exif_orientation in (1, None)
            and img.width <= max_w
            and img.height <= max_h
        ):
            return raw, "jpg", img.width, img.height
        img = img.convert("RGB")
        img.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=93, subsampling=0, optimize=True)
        return buf.getvalue(), "jpg", img.width, img.height
    except Exception as exc:
        logger.warning("Falha ao decodificar imagem base64: %s", exc)
        return None


def _split_emu_pos(pos_f: float, unit_pt: float) -> tuple[int, int]:
    idx = int(pos_f)
    off = int(round((pos_f - idx) * unit_pt * 12700.0))
    return idx, max(0, off)


def _add_image_anchor(
    drawing_root: etree._Element,
    rel_id: str,
    pic_id: int,
    name: str,
    from_col: int,
    from_row: int,
    to_col: int,
    to_row: int,
    img_w: int,
    img_h: int,
    box_ratio: float = 1.6,
    box_w_pt: float | None = None,
    box_h_pt: float | None = None,
) -> None:
    """Attach an image inside a cell box keeping exact 1:1 aspect ratio."""
    anchor = etree.SubElement(drawing_root, f"{{{XDR_NS}}}twoCellAnchor", editAs="oneCell")
    img_ratio = img_w / max(img_h, 1)

    if box_w_pt and box_h_pt and to_col > from_col and to_row > from_row:
        col_w_pt = box_w_pt / (to_col - from_col)
        row_h_pt = box_h_pt / (to_row - from_row)
        pad_pt = 4.0
        avail_w = max(box_w_pt - 2.0 * pad_pt, 10.0)
        avail_h = max(box_h_pt - 2.0 * pad_pt, 10.0)
        avail_ratio = avail_w / avail_h

        if img_ratio < avail_ratio:
            target_w = avail_h * img_ratio
            inset_x_pt = pad_pt + (avail_w - target_w) / 2.0
            inset_y_pt = pad_pt
        else:
            target_h = avail_w / img_ratio
            inset_x_pt = pad_pt
            inset_y_pt = pad_pt + (avail_h - target_h) / 2.0

        fc, fc_off = _split_emu_pos(from_col + inset_x_pt / col_w_pt, col_w_pt)
        tc, tc_off = _split_emu_pos(to_col - inset_x_pt / col_w_pt, col_w_pt)
        fr, fr_off = _split_emu_pos(from_row + inset_y_pt / row_h_pt, row_h_pt)
        tr, tr_off = _split_emu_pos(to_row - inset_y_pt / row_h_pt, row_h_pt)
    else:
        margin = 45000
        fc, fr, tc, tr = int(from_col), int(from_row), int(to_col), int(to_row)
        col_span = tc - fc
        row_span = tr - fr
        fc_off, fr_off = margin, margin
        tc_off, tr_off = -margin, -margin
        if img_ratio < box_ratio * 0.75 and col_span >= 4:
            shrink = min(col_span * 0.25, (col_span - row_span * img_ratio * 0.8) / 2)
            if shrink > 0.3:
                fc += int(shrink)
                tc -= int(shrink)
        elif img_ratio > box_ratio * 1.4 and row_span >= 2:
            fr_off = int(margin * 2.5)
            tr_off = -int(margin * 2.5)

    el_from = etree.SubElement(anchor, f"{{{XDR_NS}}}from")
    etree.SubElement(el_from, f"{{{XDR_NS}}}col").text = str(fc)
    etree.SubElement(el_from, f"{{{XDR_NS}}}colOff").text = str(fc_off)
    etree.SubElement(el_from, f"{{{XDR_NS}}}row").text = str(fr)
    etree.SubElement(el_from, f"{{{XDR_NS}}}rowOff").text = str(fr_off)

    el_to = etree.SubElement(anchor, f"{{{XDR_NS}}}to")
    etree.SubElement(el_to, f"{{{XDR_NS}}}col").text = str(tc)
    etree.SubElement(el_to, f"{{{XDR_NS}}}colOff").text = str(tc_off)
    etree.SubElement(el_to, f"{{{XDR_NS}}}row").text = str(tr)
    etree.SubElement(el_to, f"{{{XDR_NS}}}rowOff").text = str(tr_off)

    pic = etree.SubElement(anchor, f"{{{XDR_NS}}}pic")
    nv = etree.SubElement(pic, f"{{{XDR_NS}}}nvPicPr")
    etree.SubElement(nv, f"{{{XDR_NS}}}cNvPr", id=str(pic_id), name=name)
    cnp = etree.SubElement(nv, f"{{{XDR_NS}}}cNvPicPr")
    etree.SubElement(cnp, f"{{{A_NS}}}picLocks", noChangeAspect="1")

    bf = etree.SubElement(pic, f"{{{XDR_NS}}}blipFill")
    etree.SubElement(bf, f"{{{A_NS}}}blip", {f"{{{REL_NS}}}embed": rel_id, "cstate": "print"})
    st = etree.SubElement(bf, f"{{{A_NS}}}stretch")
    etree.SubElement(st, f"{{{A_NS}}}fillRect")

    sppr = etree.SubElement(pic, f"{{{XDR_NS}}}spPr")
    geom = etree.SubElement(sppr, f"{{{A_NS}}}prstGeom", prst="rect")
    etree.SubElement(geom, f"{{{A_NS}}}avLst")

    etree.SubElement(anchor, f"{{{XDR_NS}}}clientData")


def _attach_images_to_drawing(
    drawing_bytes: bytes,
    rels_bytes: bytes,
    images: list[dict[str, Any]],
    new_media_files: dict[str, bytes],
    prefix: str,
) -> tuple[bytes, bytes]:
    d_root = etree.fromstring(drawing_bytes)
    r_root = etree.fromstring(rels_bytes)

    existing_rids = [int(r.attrib["Id"].replace("rId", "")) for r in r_root if r.attrib.get("Id", "").startswith("rId")]
    next_rid = max(existing_rids, default=0) + 1
    existing_ids = [int(el.attrib["id"]) for el in d_root.findall(f".//{{{XDR_NS}}}cNvPr") if el.attrib.get("id", "").isdigit()]
    next_pic_id = max(existing_ids, default=10) + 1

    for idx, item in enumerate(images, start=1):
        rid = f"rId{next_rid}"
        next_rid += 1
        ext = item["ext"]
        media_name = f"{prefix}_{idx}.{ext}"
        new_media_files[f"xl/media/{media_name}"] = item["bytes"]

        etree.SubElement(
            r_root,
            f"{{{PKG_REL_NS}}}Relationship",
            Id=rid,
            Type=f"{REL_NS}/image",
            Target=f"../media/{media_name}",
        )
        _add_image_anchor(
            d_root,
            rel_id=rid,
            pic_id=next_pic_id,
            name=f"{prefix}_{idx}",
            from_col=item["from_col"],
            from_row=item["from_row"],
            to_col=item["to_col"],
            to_row=item["to_row"],
            img_w=item["w"],
            img_h=item["h"],
            box_ratio=item.get("box_ratio", 1.6),
            box_w_pt=item.get("box_w_pt"),
            box_h_pt=item.get("box_h_pt"),
        )
        next_pic_id += 1

    return (
        etree.tostring(d_root, xml_declaration=True, encoding="UTF-8", standalone="yes"),
        etree.tostring(r_root, xml_declaration=True, encoding="UTF-8", standalone="yes"),
    )


def _apply_fit_to_page(sheet_root: etree._Element, width: int = 1, height: int = 1) -> None:
    spr = sheet_root.find(f"{{{MAIN_NS}}}sheetPr")
    if spr is None:
        spr = etree.Element(f"{{{MAIN_NS}}}sheetPr")
        sheet_root.insert(0, spr)
    psup = spr.find(f"{{{MAIN_NS}}}pageSetUpPr")
    if psup is None:
        psup = etree.SubElement(spr, f"{{{MAIN_NS}}}pageSetUpPr")
    psup.set("fitToPage", "1")

    ps = sheet_root.find(f"{{{MAIN_NS}}}pageSetup")
    if ps is None:
        ps = etree.SubElement(sheet_root, f"{{{MAIN_NS}}}pageSetup", paperSize="9", orientation="portrait")
    ps.set("fitToWidth", str(width))
    ps.set("fitToHeight", str(height))
    ps.attrib.pop("scale", None)

    pm = sheet_root.find(f"{{{MAIN_NS}}}pageMargins")
    if pm is not None:
        pm.set("left", "0.25")
        pm.set("right", "0.25")
        pm.set("top", "0.25")
        pm.set("bottom", "0.25")


def _idx_to_col(idx: int) -> str:
    res = []
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        res.append(chr(ord("A") + rem))
    return "".join(reversed(res))


def _style_merged_row(
    sd: etree._Element,
    mcs: etree._Element,
    row_num: int,
    c_start: int,
    c_end: int,
    s_left: str,
    s_mid: str,
    s_right: str,
    text: str = "",
) -> None:
    for ci in range(c_start, c_end + 1):
        ref = f"{_idx_to_col(ci)}{row_num}"
        cell = _find_or_create_cell(sd, ref)
        cell.set("s", s_left if ci == c_start else (s_right if ci == c_end else s_mid))
        if ci > c_start:
            _clear_cell_value(cell)
    start_ref = f"{_idx_to_col(c_start)}{row_num}"
    end_ref = f"{_idx_to_col(c_end)}{row_num}"
    if text:
        _set_cell_text(sd, start_ref, text)
    else:
        _clear_cell_value(_find_or_create_cell(sd, start_ref))
    if c_end > c_start:
        etree.SubElement(mcs, f"{{{MAIN_NS}}}mergeCell", ref=f"{start_ref}:{end_ref}")


def _has_extra_photos(fotos: list[dict[str, Any]]) -> bool:
    for item in fotos[len(PHOTO_SLOTS):TOTAL_PHOTO_SLOTS]:
        if str(item.get("image_data", "") or "").strip() or str(item.get("legenda", "") or "").strip():
            return True
    return False


def _setup_extra_photo_page(
    s3: etree._Element,
    sd3: etree._Element,
    wb_root: etree._Element,
    data: dict[str, Any],
    fotos: list[dict[str, Any]],
    d3_imgs: list[dict[str, Any]],
) -> None:
    """Create Page 2 on COMP. REL. (rows 47..58) with 6 large high-visibility photo slots (Fotos 7..12)."""
    for row in list(sd3.findall(f"{{{MAIN_NS}}}row")):
        if int(row.attrib.get("r", "0")) > 46:
            sd3.remove(row)

    mcs = s3.find(f"{{{MAIN_NS}}}mergeCells")
    if mcs is None:
        mcs = etree.SubElement(s3, f"{{{MAIN_NS}}}mergeCells")
    for mc in list(mcs.findall(f"{{{MAIN_NS}}}mergeCell")):
        ref = mc.attrib.get("ref", "")
        if any(_split_ref(part)[1] > 46 for part in ref.split(":") if part):
            mcs.remove(mc)

    # Row 47: Banner title
    r47 = _find_or_create_row(sd3, 47)
    r47.set("ht", "22")
    r47.set("customHeight", "1")
    _style_merged_row(sd3, mcs, 47, 1, 36, "1348", "1013", "1013", "RELATÓRIO FOTOGRÁFICO — PÁGINA 2 (ANEXO DE IMAGENS)")

    # Row 48: Compact reference bar (Cliente / Atividade / Data)
    r48 = _find_or_create_row(sd3, 48)
    r48.set("ht", "19")
    r48.set("customHeight", "1")
    _style_merged_row(sd3, mcs, 48, 1, 4, "1255", "1255", "1255", "CLIENTE")
    _style_merged_row(sd3, mcs, 48, 5, 22, "1245", "1245", "1245", str(data.get("cliente", "") or "").strip())
    _style_merged_row(sd3, mcs, 48, 23, 27, "1289", "1289", "1289", "ATIVIDADE")
    _style_merged_row(sd3, mcs, 48, 28, 32, "1293", "1293", "1293", str(data.get("numero_atividade", "") or "").strip())
    _style_merged_row(sd3, mcs, 48, 33, 34, "1310", "1310", "1310", "DATA")
    dt_raw = str(data.get("data", "") or "").strip()
    dt_fmt = "/".join(reversed(dt_raw.split("-"))) if re.match(r"^\d{4}-\d{2}-\d{2}$", dt_raw) else dt_raw
    _style_merged_row(sd3, mcs, 48, 35, 36, "1311", "1311", "1311", dt_fmt)

    # Row 49: Spacer
    r49 = _find_or_create_row(sd3, 49)
    r49.set("ht", "8")
    r49.set("customHeight", "1")

    # Rows 50..58: 3 rows x 2 large photo columns (A..R and S..AJ)
    for pair_idx in range(3):
        base_r = 50 + pair_idx * 3
        rw_num = _find_or_create_row(sd3, base_r)
        rw_num.set("ht", "19")
        rw_num.set("customHeight", "1")
        rw_img = _find_or_create_row(sd3, base_r + 1)
        rw_img.set("ht", "355")
        rw_img.set("customHeight", "1")
        rw_cap = _find_or_create_row(sd3, base_r + 2)
        rw_cap.set("ht", "20")
        rw_cap.set("customHeight", "1")

        for col_half, (c_start, c_end) in enumerate([(1, 18), (19, 36)]):
            slot_offset = pair_idx * 2 + col_half
            photo_num = len(PHOTO_SLOTS) + slot_offset + 1
            slot = EXTRA_PHOTO_SLOTS[slot_offset]
            fobj = fotos[photo_num - 1] if photo_num - 1 < len(fotos) else {}
            cap = str(fobj.get("legenda", "") or "").strip()
            dec = _decode_image_data(str(fobj.get("image_data", "") or ""), max_w=1800, max_h=1800, as_png=False)

            _style_merged_row(sd3, mcs, base_r, c_start, c_end, "1335", "1336", "1337", str(photo_num))
            _style_merged_row(sd3, mcs, base_r + 1, c_start, c_end, "1349", "1350", "1351", "")
            if dec:
                b, ext, w, h = dec
                d3_imgs.append({
                    "bytes": b,
                    "ext": ext,
                    "w": w,
                    "h": h,
                    "from_col": slot["from_col"],
                    "from_row": slot["from_row"],
                    "to_col": slot["to_col"],
                    "to_row": slot["to_row"],
                    "box_w_pt": slot["box_w_pt"],
                    "box_h_pt": slot["box_h_pt"],
                })
                cap_text = cap or f"Foto {photo_num}"
            else:
                cap_text = cap if cap else "—"
            _style_merged_row(sd3, mcs, base_r + 2, c_start, c_end, "1338", "1339", "1340", cap_text)

    mcs.set("count", str(len(mcs.findall(f"{{{MAIN_NS}}}mergeCell"))))

    # Ensure manual page break after row 46 and expand Print_Area to A1:AJ58
    rb = s3.find(f"{{{MAIN_NS}}}rowBreaks")
    if rb is None:
        rb = etree.Element(f"{{{MAIN_NS}}}rowBreaks", count="1", manualBreakCount="1")
        drawing_el = s3.find(f"{{{MAIN_NS}}}drawing")
        if drawing_el is not None:
            drawing_el.addprevious(rb)
        else:
            s3.append(rb)
    for b_el in list(rb):
        rb.remove(b_el)
    etree.SubElement(rb, f"{{{MAIN_NS}}}brk", id="46", max="16383", man="1")
    rb.set("count", "1")
    rb.set("manualBreakCount", "1")

    dns_el = wb_root.find(f"{{{MAIN_NS}}}definedNames")
    if dns_el is not None:
        for dn in dns_el.findall(f"{{{MAIN_NS}}}definedName"):
            if dn.attrib.get("name") == "_xlnm.Print_Area" and dn.attrib.get("localSheetId") == "2":
                dn.text = "'COMP. REL.'!$A$1:$AJ$58"
                break


def _fix_parts_table_formatting(s2: etree._Element, styles_root: etree._Element) -> None:
    """Ensure all 15 rows (21..35) of Peças Aplicadas/Recomendadas are merged and shrink-to-fit."""
    mcs = s2.find(f"{{{MAIN_NS}}}mergeCells")
    if mcs is None:
        mcs = etree.SubElement(s2, f"{{{MAIN_NS}}}mergeCells")
    existing = {mc.attrib.get("ref", "") for mc in mcs.findall(f"{{{MAIN_NS}}}mergeCell")}
    for r in range(21, 36):
        for ref in (f"A{r}:C{r}", f"D{r}:P{r}", f"T{r}:V{r}", f"W{r}:AH{r}"):
            if ref not in existing:
                etree.SubElement(mcs, f"{{{MAIN_NS}}}mergeCell", ref=ref)
                existing.add(ref)
    mcs.set("count", str(len(mcs.findall(f"{{{MAIN_NS}}}mergeCell"))))

    xfs = styles_root.find(f"{{{MAIN_NS}}}cellXfs")
    if xfs is None:
        return
    sd2 = s2.find(f"{{{MAIN_NS}}}sheetData")
    if sd2 is None:
        return

    xf_list = xfs.findall(f"{{{MAIN_NS}}}xf")
    cloned_cache: dict[tuple[str, bool], str] = {}

    def _get_shrink_style(style_id: str | None, force_center: bool) -> str:
        key = (style_id or "0", force_center)
        if key in cloned_cache:
            return cloned_cache[key]
        idx = int(style_id) if (style_id and style_id.isdigit()) else 0
        if idx < 0 or idx >= len(xf_list):
            idx = 0
        xf = copy.deepcopy(xf_list[idx])
        al = xf.find(f"{{{MAIN_NS}}}alignment")
        if al is None:
            al = etree.SubElement(xf, f"{{{MAIN_NS}}}alignment")
        al.set("shrinkToFit", "1")
        al.set("vertical", al.attrib.get("vertical", "center"))
        if force_center:
            al.set("horizontal", "center")
        xf.set("applyAlignment", "1")
        xfs.append(xf)
        new_id = str(len(xfs) - 1)
        cloned_cache[key] = new_id
        return new_id

    for r in range(21, 36):
        for col, force_center in [("A", False), ("D", False), ("T", True), ("W", True)]:
            cell = _find_or_create_cell(sd2, f"{col}{r}")
            cell.set("s", _get_shrink_style(cell.attrib.get("s"), force_center))

    xfs.set("count", str(len(xfs)))


def build_filled_xlsm(
    data: dict[str, Any],
    output_xlsm: str | Path,
    template_path: str | Path = DEFAULT_TEMPLATE,
    pdf_three_tabs_only: bool = False,
) -> Path:
    """Inject all report data, photos, and signatures into a copy of the original .xlsm."""
    output_xlsm = Path(output_xlsm)
    output_xlsm.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(template_path, "r") as zin:
        files = {name: zin.read(name) for name in zin.namelist()}

    s1 = etree.fromstring(files["xl/worksheets/sheet1.xml"])
    s2 = etree.fromstring(files["xl/worksheets/sheet2.xml"])
    s3 = etree.fromstring(files["xl/worksheets/sheet3.xml"])
    styles_root = etree.fromstring(files["xl/styles.xml"])
    _fix_parts_table_formatting(s2, styles_root)
    sd1 = s1.find(f"{{{MAIN_NS}}}sheetData")
    sd2 = s2.find(f"{{{MAIN_NS}}}sheetData")
    sd3 = s3.find(f"{{{MAIN_NS}}}sheetData")

    # 1. REL. - Header, Cliente, Equipamento, Atividade
    date_serial = _iso_to_excel_date(data.get("data", ""))
    num_atv = str(data.get("numero_atividade", "") or "").strip()
    cliente = str(data.get("cliente", "") or "").strip()
    contato = str(data.get("contato", "") or "").strip()
    depto = str(data.get("depto", "") or "").strip()
    email = str(data.get("email", "") or "").strip()
    tel_com = str(data.get("tel_comercial", "") or "").strip()
    tel_cel = str(data.get("tel_celular", "") or "").strip()
    endereco = str(data.get("endereco", "") or "").strip()
    cnpj = str(data.get("cnpj", "") or "").strip()
    num_visita = str(data.get("numero_visita", "") or "").strip()

    _set_cell_text(sd2, "AB3", num_atv)
    _set_cell_number(sd2, "AG8", date_serial)
    _set_cell_text(sd2, "AI9", num_visita)
    _set_cell_text(sd2, "E6", cliente)
    _set_cell_text(sd2, "V6", contato)
    _set_cell_text(sd2, "AG6", depto)
    _set_cell_text(sd2, "E7", email)
    _set_cell_text(sd2, "W7", tel_com)
    _set_cell_text(sd2, "AF7", tel_cel)
    _set_cell_text(sd2, "E8", endereco)
    _set_cell_text(sd2, "E9", cnpj)

    cod_prod = str(data.get("cod_produto", "") or "").strip()
    modelo = str(data.get("modelo", "") or "").strip()
    serie = str(data.get("serie", "") or "").strip()
    lub = str(data.get("lubrificante", "") or "").strip()
    vazao = str(data.get("vazao_cfm", "") or "").strip()
    pressao = str(data.get("pressao", "") or "").strip()
    hrs_tot = _to_number(data.get("hrs_totais"))
    manut = str(data.get("manutencao_realizada", "") or "").strip()
    hrs_ano = str(data.get("hrs_ano", "") or "").strip()
    potencia = str(data.get("potencia", "") or "").strip()
    hrs_carga = _to_number(data.get("hrs_carga"))

    _set_cell_text(sd2, "H11", cod_prod)
    _set_cell_text(sd2, "P11", modelo)
    _set_cell_text(sd2, "W11", serie)
    _set_cell_text(sd2, "H12", lub)
    _set_cell_text(sd2, "P12", vazao)
    press_num = _to_number(pressao)
    if press_num is not None and pressao.replace(",", ".").replace(".", "", 1).isdigit():
        _set_cell_number(sd2, "W12", press_num)
    else:
        _set_cell_text(sd2, "W12", pressao)
    if hrs_tot is not None:
        _set_cell_number(sd2, "AD12", hrs_tot)
    else:
        _set_cell_text(sd2, "AD12", str(data.get("hrs_totais", "") or "").strip())

    m_num = _to_number(manut)
    if m_num is not None:
        _set_cell_number(sd2, "H13", m_num)
    else:
        _set_cell_text(sd2, "H13", manut)

    ha_num = _to_number(hrs_ano)
    if ha_num is not None:
        _set_cell_number(sd2, "P13", ha_num)
    else:
        _set_cell_text(sd2, "P13", hrs_ano)

    _set_cell_text(sd2, "W13", potencia)
    if hrs_carga is not None:
        _set_cell_number(sd2, "AD13", hrs_carga)
    else:
        _set_cell_text(sd2, "AD13", str(data.get("hrs_carga", "") or "").strip())

    _set_cell_text(sd2, "G15", str(data.get("tipo_servico", "") or "").strip())
    _set_cell_text(sd2, "S15", str(data.get("tipo_cobranca", "") or "").strip())
    _set_cell_text(sd2, "AD15", str(data.get("prioridade", "") or "").strip())

    hr_ret = _to_number(data.get("horas_estimadas_retorno"))
    if hr_ret is not None:
        _set_cell_number(sd2, "AD18", hr_ret)
    else:
        _set_cell_text(sd2, "AD18", str(data.get("horas_estimadas_retorno", "") or "").strip())

    # 2. Peças Aplicadas e Recomendadas (rows 21..35)
    pecas_apl = data.get("pecas_aplicadas") or []
    pecas_rec = data.get("pecas_recomendadas") or []
    for idx in range(15):
        r = 21 + idx
        if idx < len(pecas_apl):
            p = pecas_apl[idx]
            _set_cell_text(sd2, f"A{r}", str(p.get("codigo", "") or "").strip())
            _set_cell_text(sd2, f"D{r}", str(p.get("descricao", "") or "").strip())
            q = _to_number(p.get("qtd"))
            _set_cell_number(sd2, f"Q{r}", q) if q is not None else _set_cell_text(sd2, f"Q{r}", str(p.get("qtd", "") or "").strip())
        else:
            _set_cell_text(sd2, f"A{r}", "")
            _set_cell_text(sd2, f"D{r}", "")
            _set_cell_text(sd2, f"Q{r}", "")

        if idx < len(pecas_rec):
            p = pecas_rec[idx]
            _set_cell_text(sd2, f"T{r}", str(p.get("codigo", "") or "").strip())
            _set_cell_text(sd2, f"W{r}", str(p.get("descricao", "") or "").strip())
            q = _to_number(p.get("qtd"))
            _set_cell_number(sd2, f"AI{r}", q) if q is not None else _set_cell_text(sd2, f"AI{r}", str(p.get("qtd", "") or "").strip())
        else:
            _set_cell_text(sd2, f"T{r}", "")
            _set_cell_text(sd2, f"W{r}", "")
            _set_cell_text(sd2, f"AI{r}", "")

    # 3. Diagnóstico Técnico
    _set_cell_text(sd2, "B39", str(data.get("motivo_atendimento", "") or "").strip())
    _set_cell_text(sd2, "B44", str(data.get("estado_inicial", "") or "").strip())

    # Expand B50:AH50 merge to B50:AH54 so multi-line diagnosis fills the whole box instead of clipping in col B
    for mc in s2.findall(f".//{{{MAIN_NS}}}mergeCell"):
        if mc.attrib.get("ref") == "B50:AH50":
            mc.attrib["ref"] = "B50:AH54"
            break
    _set_cell_text(sd2, "B50", str(data.get("diagnostico_aplicado", "") or "").strip())
    for idx in range(1, 5):
        _set_cell_text(sd2, f"B{50 + idx}", "")

    files["xl/drawings/drawing2.xml"] = _update_textbox3(
        files["xl/drawings/drawing2.xml"],
        str(data.get("servicos_executados", "") or "").strip(),
    )

    # 4. Horários, KM & Despesas (rows 80..86)
    horarios = data.get("horarios") or []
    sum_km = 0.0
    sum_d_extra = 0.0
    sum_d_norm = 0.0
    sum_e_extra = 0.0
    sum_e_norm = 0.0
    sum_ad = 0.0

    for idx in range(7):
        r = 80 + idx
        h = horarios[idx] if idx < len(horarios) else {}
        ds = _iso_to_excel_date(h.get("data", ""))
        _set_cell_number(sd2, f"A{r}", ds)

        km_i = _to_number(h.get("km_ida"))
        km_v = _to_number(h.get("km_volta"))
        _set_cell_number(sd2, f"D{r}", km_i)
        _set_cell_number(sd2, f"F{r}", km_v)

        ies = _hhmm_to_excel_time(h.get("ida_extra_saida"))
        iec = _hhmm_to_excel_time(h.get("ida_extra_chegada"))
        ins = _hhmm_to_excel_time(h.get("ida_norm_saida"))
        inc = _hhmm_to_excel_time(h.get("ida_norm_chegada"))
        eni = _hhmm_to_excel_time(h.get("exec_norm_inicio"))
        ent = _hhmm_to_excel_time(h.get("exec_norm_termino"))
        eei = _hhmm_to_excel_time(h.get("exec_extra_inicio"))
        eet = _hhmm_to_excel_time(h.get("exec_extra_termino"))
        vns = _hhmm_to_excel_time(h.get("volta_norm_saida"))
        vnc = _hhmm_to_excel_time(h.get("volta_norm_chegada"))
        ves = _hhmm_to_excel_time(h.get("volta_extra_saida"))
        vec = _hhmm_to_excel_time(h.get("volta_extra_chegada"))
        adn = _to_number(h.get("ad_noturno"))

        for col, val in [
            ("H", ies), ("J", iec), ("L", ins), ("N", inc),
            ("P", eni), ("R", ent), ("T", eei), ("V", eet),
            ("X", vns), ("Z", vnc), ("AB", ves), ("AD", vec),
            ("AF", adn),
        ]:
            _set_cell_number(sd2, f"{col}{r}", val)

        day_km = (km_i or 0) + (km_v or 0)
        day_d_extra = _elapsed_hours(ies, iec) + _elapsed_hours(ves, vec)
        day_d_norm = _elapsed_hours(ins, inc) + _elapsed_hours(vns, vnc)
        day_e_extra = _elapsed_hours(eei, eet)
        day_e_norm = _elapsed_hours(eni, ent)

        sum_km += day_km
        sum_d_extra += day_d_extra
        sum_d_norm += day_d_norm
        sum_e_extra += day_e_extra
        sum_e_norm += day_e_norm
        sum_ad += adn or 0

        _set_cell_number(sd2, f"C{107 + idx}", round(day_km, 2), keep_formula=(idx <= 1))
        _set_cell_number(sd2, f"D{107 + idx}", round(max(0.0, day_d_extra), 2), keep_formula=(idx == 0))
        _set_cell_number(sd2, f"E{107 + idx}", round(max(0.0, day_d_norm), 2), keep_formula=(idx == 0))
        _set_cell_number(sd2, f"F{107 + idx}", round(max(0.0, day_e_extra), 2), keep_formula=(idx <= 1))
        _set_cell_number(sd2, f"G{107 + idx}", round(max(0.0, day_e_norm), 2), keep_formula=(idx <= 1))

    desp = data.get("despesas") or {}
    d_pa = _to_number(desp.get("passagem_aerea"))
    d_ho = _to_number(desp.get("hotel"))
    d_al = _to_number(desp.get("aluguel"))
    d_tx = _to_number(desp.get("taxi"))
    d_rf = _to_number(desp.get("refeicao"))
    d_pd = _to_number(desp.get("pedagio"))

    for r, val in [(77, d_pa), (78, d_ho), (79, d_al), (80, d_tx), (81, d_rf), (82, d_pd)]:
        _set_cell_number(sd2, f"AI{r}", val)

    outros = desp.get("outros") or []
    sum_outros = 0.0
    for idx in range(4):
        r = 83 + idx
        item = outros[idx] if idx < len(outros) else {}
        desc = str(item.get("descricao", str(idx + 1)) or str(idx + 1))
        val = _to_number(item.get("valor"))
        _set_cell_text(sd2, f"AG{r}", desc)
        _set_cell_number(sd2, f"AI{r}", val)
        sum_outros += val or 0

    _set_cell_number(sd2, "H107", d_pa or 0, keep_formula=True)
    _set_cell_number(sd2, "I107", d_ho or 0, keep_formula=True)
    _set_cell_number(sd2, "J107", d_al or 0, keep_formula=True)
    _set_cell_number(sd2, "K107", d_tx or 0, keep_formula=True)
    _set_cell_number(sd2, "L107", d_rf or 0, keep_formula=True)
    _set_cell_number(sd2, "M107", d_pd or 0, keep_formula=True)
    _set_cell_number(sd2, "N107", round(sum_outros, 2), keep_formula=True)

    _set_cell_number(sd2, "L96", round(sum_km, 2), keep_formula=True)
    _set_cell_number(sd2, "M96", round(sum_d_extra, 2))
    _set_cell_number(sd2, "N96", round(sum_d_norm, 2))
    _set_cell_number(sd2, "O96", round(sum_e_extra, 2))
    _set_cell_number(sd2, "P96", round(sum_e_norm, 2))
    _set_cell_number(sd2, "Q96", round(d_pa or 0, 2))
    _set_cell_number(sd2, "R96", round(d_ho or 0, 2))
    _set_cell_number(sd2, "S96", round(d_al or 0, 2))
    _set_cell_number(sd2, "T96", round(d_tx or 0, 2))
    _set_cell_number(sd2, "U96", round(d_rf or 0, 2))
    _set_cell_number(sd2, "V96", round(d_pd or 0, 2))
    _set_cell_number(sd2, "W96", round(sum_outros, 2))
    _set_cell_number(sd2, "X96", round(sum_ad, 2), keep_formula=True)

    # 5. Liberações (REL. rows 92..94 and COMP. REL. rows 43..45)
    libs = data.get("liberacoes") or []
    for idx in range(3):
        item = libs[idx] if idx < len(libs) else {}
        desc = str(item.get("descricao", "") or "").strip()
        hi = _hhmm_to_excel_time(item.get("hora_inicio"))
        hf = _hhmm_to_excel_time(item.get("hora_termino"))
        for sd, r in [(sd2, 92 + idx), (sd3, 43 + idx)]:
            _set_cell_text(sd, f"C{r}", desc)
            _set_cell_number(sd, f"G{r}", hi)
            _set_cell_number(sd, f"I{r}", hf)

    # 6. Assinaturas texto (caso não haja assinatura desenhada, ou nome junto)
    nome_cli = str(data.get("nome_cliente", "") or "").strip()
    nome_tec = str(data.get("nome_tecnico", "") or "").strip()
    _set_cell_text(sd2, "M91", "" if data.get("assinatura_cliente") else nome_cli)
    _set_cell_text(sd2, "Z91", "" if data.get("assinatura_tecnico") else nome_tec)
    _set_cell_text(sd3, "M42", "" if data.get("assinatura_cliente") else nome_cli)
    _set_cell_text(sd3, "Z42", "" if data.get("assinatura_tecnico") else nome_tec)
    if nome_cli:
        _set_cell_text(sd2, "L89", f"NOME / ASSINATURA DO CLIENTE: {nome_cli}")
        _set_cell_text(sd3, "L45", f"NOME / ASSINATURA DO CLIENTE: {nome_cli}")
    if nome_tec:
        _set_cell_text(sd2, "Y89", f"NOME / ASSINATURA DO TÉCNICO: {nome_tec}")
        _set_cell_text(sd3, "Y45", f"NOME / ASSINATURA DO TÉCNICO: {nome_tec}")

    # 7. SLAM TOOL
    _set_cell_text(sd1, "F9", cliente, keep_formula=True)
    _set_cell_number(sd1, "N9", date_serial, keep_formula=True)
    _set_cell_text(sd1, "F10", nome_tec)
    _set_cell_text(sd1, "N10", num_atv, keep_formula=True)
    _set_cell_text(sd1, "AG3", num_atv, keep_formula=True)

    obs = str(data.get("slam_observacoes", "") or "").strip()
    _set_cell_text(sd1, "B22", f"Observações: {obs}" if obs else "Observações: ")

    loto = str(data.get("slam_loto_padrao", "") or "").strip().lower()
    _set_cell_text(sd1, "G53", "X" if loto == "ingersoll" else "")
    _set_cell_text(sd1, "K53", "X" if loto == "cliente" else "")

    respostas = data.get("slam_respostas") or {}
    for q in SLAM_QUESTIONS:
        r = q["row"]
        ans = str(respostas.get(q["id"], "") or "").strip().upper()
        _set_cell_text(sd1, f"N{r}", "x" if ans == "NA" else "")
        _set_cell_text(sd1, f"O{r}", "x" if ans == "SIM" else "")
        _set_cell_text(sd1, f"P{r}", "x" if ans in ("NAO", "NÃO") else "")

    # 8. COMP. REL. - Cached formula mirrors + Conclusão + Fotos
    _set_cell_text(sd3, "AG3", num_atv, keep_formula=True)
    _set_cell_number(sd3, "X4", date_serial, keep_formula=True)
    _set_cell_number(sd3, "AG7", date_serial, keep_formula=True)
    _set_cell_text(sd3, "E5", cliente, keep_formula=True)
    _set_cell_text(sd3, "V5", contato, keep_formula=True)
    _set_cell_text(sd3, "AG5", depto, keep_formula=True)
    _set_cell_text(sd3, "E6", email, keep_formula=True)
    _set_cell_text(sd3, "X6", tel_com, keep_formula=True)
    _set_cell_text(sd3, "AG6", tel_cel, keep_formula=True)
    _set_cell_text(sd3, "E7", endereco, keep_formula=True)
    _set_cell_text(sd3, "E8", cnpj, keep_formula=True)
    _set_cell_text(sd3, "AI8", num_visita, keep_formula=True)
    _set_cell_text(sd3, "H10", cod_prod, keep_formula=True)
    _set_cell_text(sd3, "P10", modelo, keep_formula=True)
    _set_cell_text(sd3, "W10", serie, keep_formula=True)
    _set_cell_text(sd3, "H11", lub, keep_formula=True)
    _set_cell_text(sd3, "P11", vazao, keep_formula=True)
    if press_num is not None:
        _set_cell_number(sd3, "W11", press_num, keep_formula=True)
    else:
        _set_cell_text(sd3, "W11", pressao, keep_formula=True)
    if hrs_tot is not None:
        _set_cell_number(sd3, "AD11", hrs_tot, keep_formula=True)
    else:
        _set_cell_text(sd3, "AD11", str(data.get("hrs_totais", "") or "").strip(), keep_formula=True)
    if m_num is not None:
        _set_cell_number(sd3, "H12", m_num, keep_formula=True)
    else:
        _set_cell_text(sd3, "H12", manut, keep_formula=True)
    if ha_num is not None:
        _set_cell_number(sd3, "P12", ha_num, keep_formula=True)
    else:
        _set_cell_text(sd3, "P12", hrs_ano, keep_formula=True)
    _set_cell_text(sd3, "W12", potencia, keep_formula=True)
    if hrs_carga is not None:
        _set_cell_number(sd3, "AD12", hrs_carga, keep_formula=True)
    else:
        _set_cell_text(sd3, "AD12", str(data.get("hrs_carga", "") or "").strip(), keep_formula=True)

    _set_cell_text(sd3, "B17", str(data.get("estado_final", "") or "").strip())
    _set_cell_text(sd3, "B23", str(data.get("novo_atendimento", "") or "").strip())
    _set_cell_text(sd3, "B29", str(data.get("enviar_oficina", "") or "").strip())

    # 9. Photos & Signatures as embedded drawing images
    new_media: dict[str, bytes] = {}
    d1_imgs: list[dict[str, Any]] = []
    d2_imgs: list[dict[str, Any]] = []
    d3_imgs: list[dict[str, Any]] = []

    sig_cli = _decode_image_data(str(data.get("assinatura_cliente", "") or ""), max_w=600, max_h=220, as_png=True)
    sig_tec = _decode_image_data(str(data.get("assinatura_tecnico", "") or ""), max_w=600, max_h=220, as_png=True)

    if sig_cli:
        b, ext, w, h = sig_cli
        d2_imgs.append({"bytes": b, "ext": ext, "w": w, "h": h, "from_col": 12, "from_row": 90, "to_col": 21, "to_row": 93, "box_ratio": 2.8})
        d3_imgs.append({"bytes": b, "ext": ext, "w": w, "h": h, "from_col": 12, "from_row": 41, "to_col": 21, "to_row": 44, "box_ratio": 2.8})
    if sig_tec:
        b, ext, w, h = sig_tec
        d1_imgs.append({"bytes": b, "ext": ext, "w": w, "h": h, "from_col": 1, "from_row": 71, "to_col": 6, "to_row": 73, "box_ratio": 3.0})
        d2_imgs.append({"bytes": b, "ext": ext, "w": w, "h": h, "from_col": 25, "from_row": 90, "to_col": 34, "to_row": 93, "box_ratio": 2.8})
        d3_imgs.append({"bytes": b, "ext": ext, "w": w, "h": h, "from_col": 25, "from_row": 41, "to_col": 34, "to_row": 44, "box_ratio": 2.8})

    wb_root = etree.fromstring(files["xl/workbook.xml"])
    fotos = data.get("fotos") or []
    for idx, slot in enumerate(PHOTO_SLOTS):
        fobj = fotos[idx] if idx < len(fotos) else {}
        cap = str(fobj.get("legenda", "") or "").strip()
        dec = _decode_image_data(str(fobj.get("image_data", "") or ""), max_w=1800, max_h=1800, as_png=False)
        if dec:
            b, ext, w, h = dec
            d3_imgs.append({
                "bytes": b,
                "ext": ext,
                "w": w,
                "h": h,
                "from_col": slot["from_col"],
                "from_row": slot["from_row"],
                "to_col": slot["to_col"],
                "to_row": slot["to_row"],
                "box_w_pt": slot["box_w_pt"],
                "box_h_pt": slot["box_h_pt"],
            })
            _set_cell_text(sd3, slot["caption_cell"], cap or f"Foto {idx + 1}")
        else:
            _set_cell_text(sd3, slot["caption_cell"], cap if cap else "IMAGE NOT AVALIABLE")

    has_extra_page = _has_extra_photos(fotos)
    if has_extra_page:
        _setup_extra_photo_page(s3, sd3, wb_root, data, fotos, d3_imgs)

    if d1_imgs:
        files["xl/drawings/drawing1.xml"], files["xl/drawings/_rels/drawing1.xml.rels"] = _attach_images_to_drawing(
            files["xl/drawings/drawing1.xml"], files["xl/drawings/_rels/drawing1.xml.rels"], d1_imgs, new_media, "slam_sig"
        )
    if d2_imgs:
        files["xl/drawings/drawing2.xml"], files["xl/drawings/_rels/drawing2.xml.rels"] = _attach_images_to_drawing(
            files["xl/drawings/drawing2.xml"], files["xl/drawings/_rels/drawing2.xml.rels"], d2_imgs, new_media, "rel_sig"
        )
    if d3_imgs:
        files["xl/drawings/drawing3.xml"], files["xl/drawings/_rels/drawing3.xml.rels"] = _attach_images_to_drawing(
            files["xl/drawings/drawing3.xml"], files["xl/drawings/_rels/drawing3.xml.rels"], d3_imgs, new_media, "comp_img"
        )

    files.update(new_media)

    # Ensure jpg/png content types exist
    ct_root = etree.fromstring(files["[Content_Types].xml"])
    existing_exts = {el.attrib.get("Extension", "").lower() for el in ct_root.findall(f"{{{CT_NS}}}Default")}
    for ext, mime in [("jpg", "image/jpeg"), ("jpeg", "image/jpeg"), ("png", "image/png")]:
        if ext not in existing_exts:
            etree.SubElement(ct_root, f"{{{CT_NS}}}Default", Extension=ext, ContentType=mime)
    files["[Content_Types].xml"] = etree.tostring(ct_root, xml_declaration=True, encoding="UTF-8", standalone="yes")

    # Apply fit-to-page on SLAM TOOL and COMP. REL. so PDF never clips
    _apply_fit_to_page(s1, width=1, height=1)
    _apply_fit_to_page(s3, width=1, height=0 if has_extra_page else 1)

    if pdf_three_tabs_only:
        sheets_el = wb_root.find(f"{{{MAIN_NS}}}sheets")
        if sheets_el is not None:
            for i, sh in enumerate(list(sheets_el.findall(f"{{{MAIN_NS}}}sheet"))):
                if i >= 3:
                    sheets_el.remove(sh)
        dns_el = wb_root.find(f"{{{MAIN_NS}}}definedNames")
        if dns_el is not None:
            for dn in list(dns_el.findall(f"{{{MAIN_NS}}}definedName")):
                lid = dn.attrib.get("localSheetId")
                if lid is not None and int(lid) >= 3:
                    dns_el.remove(dn)
        # Give extra vertical space for SLAM TOOL signature row 72
        for r_num, h_val in [(67, "18"), (68, "18"), (69, "14"), (70, "14"), (72, "30")]:
            rw = _find_or_create_row(sd1, r_num)
            rw.set("ht", h_val)
            rw.set("customHeight", "1")
        # Prevent LibreOffice Calc crash on empty-cell `cellIs == 0` conditional formatting in REL./COMP. REL.
        for s_root in (s2, s3):
            for cf in list(s_root.findall(f"{{{MAIN_NS}}}conditionalFormatting")):
                s_root.remove(cf)

    files["xl/workbook.xml"] = etree.tostring(wb_root, xml_declaration=True, encoding="UTF-8", standalone="yes")
    files["xl/worksheets/sheet1.xml"] = etree.tostring(s1, xml_declaration=True, encoding="UTF-8", standalone="yes")
    files["xl/worksheets/sheet2.xml"] = etree.tostring(s2, xml_declaration=True, encoding="UTF-8", standalone="yes")
    files["xl/worksheets/sheet3.xml"] = etree.tostring(s3, xml_declaration=True, encoding="UTF-8", standalone="yes")
    files["xl/styles.xml"] = etree.tostring(styles_root, xml_declaration=True, encoding="UTF-8", standalone="yes")

    with zipfile.ZipFile(output_xlsm, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, content in files.items():
            zout.writestr(name, content)

    return output_xlsm


def generate_pdf(
    data: dict[str, Any],
    output_pdf: str | Path,
    template_path: str | Path = DEFAULT_TEMPLATE,
) -> Path:
    """Render a 3-page (or 4-page with extra photos) high-quality PDF preserving original layout."""
    output_pdf = Path(output_pdf)
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        temp_xlsm = tmp / "report_3tabs.xlsm"
        lo_profile = tmp / "lo_profile"
        lo_profile.mkdir(exist_ok=True)

        build_filled_xlsm(data, temp_xlsm, template_path=template_path, pdf_three_tabs_only=True)

        env = os.environ.copy()
        env["HOME"] = str(tmp)
        hq_filter = (
            'pdf:calc_pdf_Export:{"ReduceImageResolution":{"type":"boolean","value":"false"},'
            '"Quality":{"type":"long","value":"95"}}'
        )
        rendered = tmp / "report_3tabs.pdf"
        last_err = ""
        for convert_arg in (hq_filter, "pdf"):
            if rendered.exists():
                rendered.unlink()
            cmd = [
                "libreoffice",
                f"-env:UserInstallation=file://{lo_profile}",
                "--headless",
                "--norestore",
                "--convert-to",
                convert_arg,
                "--outdir",
                str(tmp),
                str(temp_xlsm),
            ]
            res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
            if res.returncode == 0 and rendered.exists():
                break
            last_err = res.stderr or res.stdout
        if not rendered.exists():
            raise RuntimeError(f"Erro ao gerar PDF via LibreOffice: {last_err}")
        shutil.copy2(rendered, output_pdf)

    return output_pdf

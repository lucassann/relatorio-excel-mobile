"""Testes automatizados para extração, preenchimento, Gemini e geração de PDF."""

from __future__ import annotations

import base64
import io
import json
import subprocess
import time
from pathlib import Path

from PIL import Image, ImageDraw

from excel_engine import (
    DEFAULT_TEMPLATE,
    TOTAL_PHOTO_SLOTS,
    build_filled_xlsm,
    empty_report_data,
    extract_report_data,
    generate_pdf,
)
from gemini_helper import (
    build_gemini_prompt,
    build_report_text_prompt,
    find_missing_fields,
    format_report_texts_for_copy,
    parse_gemini_response,
    parse_report_text_topics,
)


def make_test_photo_data_url(color: tuple[int, int, int], label: str) -> str:
    img = Image.new("RGB", (640, 480), color=color)
    d = ImageDraw.Draw(img)
    d.rectangle([20, 20, 620, 460], outline=(255, 255, 255), width=6)
    d.text((60, 210), label, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def make_test_sig_data_url(label: str) -> str:
    img = Image.new("RGBA", (420, 140), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.line([(20, 100), (90, 35), (150, 95), (240, 40), (350, 85)], fill=(15, 23, 42, 255), width=5)
    d.text((25, 110), label, fill=(15, 23, 42, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def main() -> None:
    extracted = extract_report_data(DEFAULT_TEMPLATE)
    assert extracted["numero_atividade"] == "SA 50421", extracted
    assert "F.T.M" in extracted["cliente"], extracted
    assert "termostática" in extracted["servicos_executados"], extracted

    data = empty_report_data(use_slam_defaults=True)
    data.update({
        "numero_atividade": "SA 99887",
        "data": "2026-11-27",
        "numero_visita": "1",
        "cliente": "Indústria Metalúrgica Exemplo LTDA",
        "contato": "Carlos Silva",
        "depto": "Manutenção",
        "email": "carlos@exemplo.com.br",
        "tel_comercial": "(11) 3333-4444",
        "tel_celular": "(11) 98888-7777",
        "endereco": "Av. Industrial, 1200 - Barueri/SP",
        "cnpj": "12.345.678/0001-90",
        "cod_produto": "46601234",
        "modelo": "UP6-15C-125",
        "serie": "CBV998811",
        "lubrificante": "Ultra Coolant",
        "vazao_cfm": "58 CFM",
        "pressao": "8.0",
        "hrs_totais": "12450",
        "manutencao_realizada": "4000",
        "hrs_ano": "4000",
        "potencia": "15 HP",
        "hrs_carga": "9800",
        "tipo_servico": "Manutenção Preventiva",
        "tipo_cobranca": "Contrato",
        "prioridade": "Normal",
        "horas_estimadas_retorno": "4",
        "pecas_aplicadas": [
            {"codigo": "88171913", "descricao": "Filtro de ar", "qtd": "1"},
            {"codigo": "54672654", "descricao": "Elemento separador", "qtd": "1"},
        ],
        "pecas_recomendadas": [
            {"codigo": "22305965", "descricao": "Conexão reta 1/2", "qtd": "2"},
        ],
        "motivo_atendimento": "Manutenção preventiva de 4.000 horas e verificação de vazamento na linha de óleo do compressor.",
        "estado_inicial": "Equipamento operando com pequeno gotejamento na válvula termostática, sem alarmes ativos no controlador.",
        "diagnostico_aplicado": (
            "Executar manutenção preventiva de 4.000 horas conforme manual Ingersoll Rand.\n"
            "Substituir elemento filtrante de ar, filtro de óleo e elemento separador ar/óleo.\n"
            "Inspecionar mangueiras e conexões da válvula termostática, realizando reaperto provisório e programando troca das conexões."
        ),
        "servicos_executados": (
            "1. Executado bloqueio LOTO, despressurização total e conferência de energia zero.\n"
            "2. Substituídos filtro de ar, filtro de óleo, elemento separador e completado nível de Ultra Coolant.\n"
            "3. Realizado reapertamento provisório nas conexões da válvula termostática com fita veda-rosca de alta temperatura.\n"
            "4. Limpeza interna da cabine, verificação de amperagem do motor principal e testes em carga/alívio por 30 minutos.\n"
            "5. Equipamento entregue operando dentro dos parâmetros normais de pressão e temperatura."
        ),
        "horarios": [
            {
                "data": "2026-11-27",
                "km_ida": "35",
                "km_volta": "35",
                "ida_norm_saida": "07:00",
                "ida_norm_chegada": "08:00",
                "exec_norm_inicio": "08:00",
                "exec_norm_termino": "12:00",
                "volta_norm_saida": "12:00",
                "volta_norm_chegada": "13:00",
            }
        ],
        "despesas": {
            "passagem_aerea": "",
            "hotel": "",
            "aluguel": "",
            "taxi": "",
            "refeicao": "45.00",
            "pedagio": "18.50",
            "outros": [{"descricao": "Estacionamento", "valor": "20.00"}],
        },
        "liberacoes": [
            {"descricao": "Integração e PT", "hora_inicio": "08:00", "hora_termino": "08:30"}
        ],
        "nome_cliente": "Carlos Silva",
        "nome_tecnico": "Lucas Técnico",
        "assinatura_cliente": make_test_sig_data_url("Carlos Silva"),
        "assinatura_tecnico": make_test_sig_data_url("Lucas Tecnico"),
        "slam_observacoes": "Área isolada com cones durante o atendimento.",
        "estado_final": "Equipamento liberado em operação normal, sem alarmes.",
        "novo_atendimento": "",
        "enviar_oficina": "",
    })
    data["fotos"][0] = {"image_data": make_test_photo_data_url((30, 80, 140), "Compressor UP6"), "legenda": "Compressor antes da revisão"}
    data["fotos"][1] = {"image_data": make_test_photo_data_url((25, 110, 60), "Filtros novos"), "legenda": "Filtros instalados"}

    # Test Gemini prompt + parse for missing fields
    missing = find_missing_fields(data)
    assert any(m["field"] == "novo_atendimento" for m in missing)
    assert any(m["field"] == "enviar_oficina" for m in missing)
    prompt = build_gemini_prompt(data, user_notes="Não precisa enviar para oficina, mas voltar semana que vem para trocar 2 conexões.")
    assert "novo_atendimento" in prompt

    fake_gemini_reply = """Claro! Aqui está o JSON completando os campos faltantes:
```json
{
  "novo_atendimento": "Sim, retornar na próxima semana para substituir as 2 conexões da válvula termostática.",
  "enviar_oficina": "Não há necessidade de enviar a máquina para a oficina."
}
```"""
    data, changed = parse_gemini_response(fake_gemini_reply, data)
    assert "novo_atendimento" in changed and "enviar_oficina" in changed
    assert len(find_missing_fields(data)) == 0

    # Test smart topic-based paste parser (markdown/plain Gemini chat output)
    gemini_prose = """Claro! Aqui está o relatório técnico revisado:

### 1. Motivo do atendimento solicitado pelo cliente
Manutenção preventiva programada de 4.000 horas e inspeção de vazamento.

**Estado inicial da máquina:**
Equipamento operando com gotejamento leve na válvula termostática, sem alarmes.

**Diagnóstico a ser aplicado:**
Substituir elementos filtrantes e programar troca das conexões hidráulicas.

### 4. Descrição dos serviços executados
1. Realizado bloqueio **LOTO** e despressurização.
2. Substituídos filtro de ar, filtro de óleo e separador.
3. Teste operacional de 30 minutos sem vazamentos.

**Conclusão:**
- **Estado final da máquina:** Compressor operando normalmente dentro dos parâmetros.
- **Haverá novo atendimento:** Sim, retornar na próxima semana para troca das 2 conexões.
- **Necessidade de enviar para oficina:** Não há necessidade de enviar a máquina para a oficina.

**Peças aplicadas:**
- 88171913 Filtro de ar (1x)
---
Se quiser alterar algo, me avise!"""

    topic_fields, info = parse_report_text_topics(gemini_prose)
    assert info["method"] == "topics", info
    assert len(topic_fields) == 7, topic_fields
    assert topic_fields["motivo_atendimento"].startswith("Manutenção preventiva"), topic_fields
    assert "LOTO" in topic_fields["servicos_executados"] and "**" not in topic_fields["servicos_executados"], topic_fields
    assert topic_fields["estado_final"] == "Compressor operando normalmente dentro dos parâmetros.", topic_fields
    assert "próxima semana" in topic_fields["novo_atendimento"], topic_fields
    assert topic_fields["enviar_oficina"] == "Não há necessidade de enviar a máquina para a oficina.", topic_fields
    assert "88171913" not in topic_fields["enviar_oficina"], topic_fields

    # Test parse_gemini_response fallback to topic text + overwrite_existing
    base = empty_report_data(use_slam_defaults=True)
    base["cliente"] = "Cliente Fixo LTDA"
    base["motivo_atendimento"] = "rascunho antigo"
    updated_from_topics, changed_topics = parse_gemini_response(gemini_prose, base, overwrite_existing=True)
    assert updated_from_topics["cliente"] == "Cliente Fixo LTDA"
    assert updated_from_topics["motivo_atendimento"] != "rascunho antigo"
    assert len(changed_topics) == 7, changed_topics

    # Test copy/prompt helpers + JSON compatibility in parse_report_text_topics
    exported = format_report_texts_for_copy(updated_from_topics)
    assert "Motivo do atendimento" in exported and "Descrição dos serviços executados" in exported
    text_prompt = build_report_text_prompt(updated_from_topics)
    assert "7 tópicos" in text_prompt
    json_fields, json_info = parse_report_text_topics('```json\n{"estado_final": "OK", "enviar_oficina": "Não"}\n```')
    assert json_info["method"] == "json" and json_fields["estado_final"] == "OK"

    # Test cleanup of markdown blockquotes (>), HTML tags, and angle-bracket wrappers (<...>)
    messy_angles = """**Motivo do atendimento:**
> <Verificar vazamento de óleo>
**Diagnóstico:**
> Trocar mangueira com pressão > 50V e carga < 18 kg.<br>Revisar conexões.
**Enviar para oficina:**
> Não há necessidade <"""
    cleaned_fields, _ = parse_report_text_topics(messy_angles)
    assert cleaned_fields["motivo_atendimento"] == "Verificar vazamento de óleo", cleaned_fields
    assert "> 50V" in cleaned_fields["diagnostico_aplicado"] and "< 18 kg" in cleaned_fields["diagnostico_aplicado"], cleaned_fields
    assert "<br>" not in cleaned_fields["diagnostico_aplicado"], cleaned_fields
    assert cleaned_fields["enviar_oficina"] == "Não há necessidade", cleaned_fields

    out_dir = Path("/tmp/test_rel_out")
    out_dir.mkdir(parents=True, exist_ok=True)
    xlsm_out = out_dir / "teste.xlsm"
    pdf_out = out_dir / "teste.pdf"

    build_filled_xlsm(data, xlsm_out)
    t0 = time.time()
    generate_pdf(data, pdf_out)
    dt = time.time() - t0
    print(f"PDF gerado em {dt:.2f}s -> {pdf_out} ({pdf_out.stat().st_size} bytes)")
    assert pdf_out.exists() and pdf_out.stat().st_size > 20000

    # Verify 6-photo (or fewer) report has 3 pages
    info_3p = subprocess.check_output(["pdfinfo", str(pdf_out)], text=True)
    assert "Pages:           3" in info_3p or "Pages:          3" in info_3p or any(
        line.strip().startswith("Pages:") and line.split(":")[1].strip() == "3"
        for line in info_3p.splitlines()
    ), info_3p

    # Verify 12-photo report (with HD photos 7..12) adds Page 2 of COMP. REL. (4 pages total)
    assert TOTAL_PHOTO_SLOTS == 12
    data_12 = empty_report_data()
    assert len(data_12["fotos"]) == 12
    for k, v in data.items():
        if k != "fotos":
            data_12[k] = v
    for i in range(12):
        im = Image.new("RGB", (1600, 1200) if i % 2 == 0 else (1200, 1600), (40 + i * 15, 90, 180))
        draw = ImageDraw.Draw(im)
        draw.rectangle([20, 20, im.width - 20, im.height - 20], outline=(255, 255, 255), width=8)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=88)
        data_12["fotos"][i] = {
            "image_data": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"),
            "legenda": f"Foto HD {i + 1}",
        }
    pdf_12_out = out_dir / "teste_12fotos.pdf"
    t1 = time.time()
    generate_pdf(data_12, pdf_12_out)
    dt12 = time.time() - t1
    print(f"PDF 12 fotos gerado em {dt12:.2f}s -> {pdf_12_out} ({pdf_12_out.stat().st_size} bytes)")
    assert pdf_12_out.exists() and pdf_12_out.stat().st_size > 50000
    info_4p = subprocess.check_output(["pdfinfo", str(pdf_12_out)], text=True)
    assert any(
        line.strip().startswith("Pages:") and line.split(":")[1].strip() == "4"
        for line in info_4p.splitlines()
    ), info_4p


if __name__ == "__main__":
    main()

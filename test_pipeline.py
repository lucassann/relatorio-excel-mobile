"""Testes automatizados para extração, preenchimento, Gemini e geração de PDF."""

from __future__ import annotations

import base64
import io
import json
import time
from pathlib import Path

from PIL import Image, ImageDraw

from excel_engine import (
    DEFAULT_TEMPLATE,
    build_filled_xlsm,
    empty_report_data,
    extract_report_data,
    generate_pdf,
)
from gemini_helper import build_gemini_prompt, find_missing_fields, parse_gemini_response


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


if __name__ == "__main__":
    main()

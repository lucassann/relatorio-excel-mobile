# Relatório Técnico IR — Preenchimento Mobile + PDF Original

Aplicação web mobile-first (PWA) para preencher de forma simples pelo celular as 3 abas do relatório técnico (`SLAM TOOL`, `REL.` e `COMP. REL.`) e gerar o PDF preservando o layout original do Excel (`.xlsm`), com suporte ao Gemini para completar campos faltantes.

## Como executar

```bash
python3 server.py
```

Ao iniciar, o terminal exibe um **QR Code** e a URL local (`http://<IP-DA-REDE>:8765/`) para abrir no navegador do celular na mesma rede Wi-Fi.

## Requisitos

- Python 3.10+ (`Pillow`, `lxml`, `requests`, `qrcode`)
- LibreOffice (`libreoffice --headless`) para geração do PDF com layout original
- Arquivo base `Relatorio Excel.xlsm` na raiz do projeto

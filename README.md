# Relatório Técnico IR — Preenchimento Mobile + PDF Original

Aplicação web mobile-first (PWA) para preencher de forma simples pelo celular as 3 abas do relatório técnico (`SLAM TOOL`, `REL.` e `COMP. REL.`) e gerar o PDF preservando o layout original do Excel (`.xlsm`), com suporte ao Gemini para completar campos faltantes.

## Por que precisa de um servidor?

Para gerar o PDF **idêntico ao original do Excel** (com logos, fórmulas, caixas de texto e formatação condicional), o backend usa **LibreOffice** em Python.

Você pode rodar de **2 formas**:

### 1. Servidor na nuvem (grátis no Render — funciona no celular em qualquer lugar 4G/5G)
1. Acesse [render.com](https://render.com) e faça login com sua conta do GitHub.
2. Clique em **New → Blueprint** (ou **Web Service**) e selecione o repositório `lucassann/relatorio-excel-mobile`.
3. O Render detecta automaticamente o `Dockerfile` e o `render.yaml`.
4. Adicione a variável de ambiente **`GEMINI_API_KEY`** com a sua chave do Gemini.
5. Após o deploy (~3 min), abra a URL gerada (`https://....onrender.com`) no navegador do celular e toque em **"Adicionar à tela inicial"**.

### 2. Servidor local no PC (mesmo Wi-Fi)
1. Crie um arquivo `.env` (opcional) com:
   ```env
   GEMINI_API_KEY=sua_chave_aqui
   ```
2. Execute:
   ```bash
   python3 server.py
   ```
3. Escaneie o **QR Code** que aparece no terminal com a câmera do celular.

## Requisitos (execução local)

- Python 3.10+ (`pip install -r requirements.txt`)
- LibreOffice (`libreoffice --headless`)
- Arquivo base `Relatorio Excel.xlsm` na raiz do projeto

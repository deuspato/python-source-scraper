# Android & Linux Kernel Low-Level Docs Scraper

Crawler e exportador automatizado desenvolvido em Python para coletar, limpar e estruturar documentação técnica de baixo nível do **Android Open Source Project (AOSP)** e do **Linux Kernel** em arquivos **Markdown (`.md`)** e **PDF (`.pdf`)** prontos para leitura offline ou indexação por Modelos de Linguagem (LLMs).

## O que este projeto faz?

Desenvolver e portar kernels Android/Linux (bring-up de dispositivos, migração de regras Kleaf/Bazel, validação de Device Trees e portabilidade de drivers) exige cruzar informações espalhadas entre diferentes portais oficiais. Este script automatiza a coleta focada apenas no que importa para engenharia low-level:

1. **Rastreamento Inteligente por Domínio (`DOMAIN_RULES`):**
   * **`source.android.com`:** Arquitetura GKI (Generic Kernel Image), KMI, HALs (AIDL/HIDL), Device Tree Overlays (DTO/DTBO), SEPolicy, VINTF, AVB, Fastboot e ferramentas de controle de versão (`repo` e fluxo de patches).
   * **`docs.kernel.org`:** Driver Implementer's API, Kbuild/Kconfig, Devicetree Bindings (YAML/Schemas), USB Gadget API/ConfigFS e Gerenciamento de Memória (MM/CMA/DMA).
   * **`android.googlesource.com`:** Documentação oficial do **Kleaf** e DDK (Driver Development Kit) para build de kernels Android com Bazel.

2. **Filtragem de Ruído:**
   * Ignora automaticamente páginas irrelevantes para dispositivos móveis/embarcados ARM64 (como arquiteturas `x86`, `s390`, `sparc`, `riscv`, `powerpc` e subsistemas de servidor como `cxl`, `rapidio`, `acpi`, `infiniband`), além de traduções duplicadas e exports brutos do Gitiles.
   * Remove menus de navegação, barras laterais do Sphinx/Devsite, scripts, botões de interface e metadados visuais do HTML antes de extrair o conteúdo.

3. **Exportação em Lotes (`Batching`) e Resiliência:**
   * Utiliza sessão HTTP com *retries* automáticos e *backoff* exponencial para lidar com timeouts pontuais ou limites de requisição (`HTTP 429`).
   * Converte o HTML limpo preservando blocos de código, tabelas e hierarquia de títulos em **Markdown** e gera **PDFs** estilizados via WeasyPrint.
   * Salva os arquivos em lotes configuráveis (`PAGES_PER_BATCH`) e conta com tratamento seguro de interrupção (`Ctrl+C`), garantindo que nenhum dado coletado seja perdido caso a execução seja pausada.

## Por que usar este scraper como base de dados para IA?

Modelos de IA generativa frequentemente sofrem com **alucinações ou informações desatualizadas** em tópicos de nicho do ecossistema Android/Linux — por exemplo, misturando sintaxes antigas de `Android.mk` com `Kleaf/Bazel`, confundindo APIs de kernels 4.x/5.x com mudanças recentes do kernel 6.x, ou inventando propriedades de Device Tree bindings.

Ao gerar uma base local limpa e estruturada diretamente das fontes oficiais, este projeto resolve esse problema de três formas:

* **Grounding para RAG (Retrieval-Augmented Generation):** Os arquivos `.md` e `.pdf` gerados em lotes têm tamanho ideal para serem ingeridos em ferramentas como **NotebookLM**, **AnythingLLM**, **Open WebUI**, **Cursor** ou pipelines customizados com LangChain/LlamaIndex.
* **Preservação de Contexto Técnico:** Diferente de web scrapers genéricos que quebram indentação de código ou tabelas de registradores/bindings, o parser mantém blocos `pre`/`code` e tabelas Markdown intactos, permitindo que a IA leia exemplos reais de `BUILD.bazel`, `Kconfig`, `DTS` e chamadas de API do kernel.
* **Rastreabilidade de Fonte:** Cada seção exportada inclui explicitamente a URL de origem (`Fonte: https://...`), permitindo que a IA cite exatamente qual documento oficial embasou a resposta durante sessões de debugging ou code review.

## Escopo de Documentação Coberta

| Documentação / Portal | Finalidade Técnica |
| :--- | :--- |
| **Linux Kernel 6.x (`docs.kernel.org`)** | APIs internas e mudanças entre versões (`process/changes`) |
| **Kleaf / Bazel (`android.googlesource.com`)** | Migração e escrita de regras de build (`BUILD.bazel`) e DDK |
| **Linux Driver API** | Portabilidade de drivers (MediaTek, Qualcomm, etc.) |
| **Kbuild e Kconfig** | Dependências, Makefiles e configurações do kernel |
| **Device Tree Bindings YAML & DTO** | Validação de DTS/DTSI e Device Tree Overlays |
| **Linux USB Gadget API** | Lifecycle, ConfigFS e funções USB |
| **Linux Memory Management** | Gerenciamento de memória, DMA e portabilidade em MM/CMA |
| **Git e Repo (AOSP)** | Gerenciamento de patch stack e manifestos |

## Como usar

### 1. Pré-requisitos e Instalação

Recomenda-se o uso de um ambiente virtual (`venv`). Além das bibliotecas Python, o **WeasyPrint** exige as dependências gráficas do GTK/Pango instaladas no sistema operacional caso você utilize a exportação em PDF.

```bash
# Crie e ative o ambiente virtual
python -m venv .venv

# No Linux/macOS:
source .venv/bin/activate
# No Windows (PowerShell):
.\.venv\Scripts\Activate.ps1

# Instale as dependências
pip install requests beautifulsoup4 weasyprint
```

### 2. Configuração

No início do arquivo `scraper.py`, ajuste as constantes conforme a sua necessidade:

```python
EXPORT_MODE = "both"      # Opções: "md" (apenas Markdown), "pdf" (apenas PDF) ou "both"
MAX_PAGES = 450           # Limite máximo de páginas rastreadas por execução
PAGES_PER_BATCH = 25      # Quantidade de páginas agrupadas por arquivo gerado
OUTPUT_DIR = "android_lowlevel_docs"
DELAY_SECONDS = 0.5       # Intervalo base entre requisições
```

> **Dica:** Caso queira apenas gerar a base de conhecimento para IA, definir `EXPORT_MODE = "md"` torna a execução consideravelmente mais rápida e dispensa a renderização de PDFs.

### 3. Execução

```bash
python scraper.py
```

Os arquivos serão salvos automaticamente na estrutura:

```text
android_lowlevel_docs/
├── markdown/
│   ├── lowlevel_parte_01.md
│   └── ...
└── pdf/
    ├── lowlevel_parte_01.pdf
    └── ...
```

## Estrutura do Código

* `START_URLS`: Lista de pontos de entrada validados para iniciar a busca em largura (BFS).
* `DOMAIN_RULES`: Dicionário de regras contendo prefixos de URL e palavras-chave permitidas por host.
* `create_http_session()`: Configura `requests.Session` com `HTTPAdapter` e `Retry` para mitigar timeouts e `HTTP 429`.
* `clean_soup()`: Sanitiza o DOM HTML removendo elementos de UI e extraindo o conteúdo principal.
* `node_to_markdown()`: Conversor recursivo de tags HTML (`h1`-`h5`, `pre`, `code`, `table`, `ul`, `ol`, `blockquote`) para Markdown limpo.
* `flush_batch()`: Grava os lotes acumulados em disco no formato escolhido.

```
from collections import deque
import os
import re
import time
from urllib.parse import urldefrag, urljoin, urlparse
from bs4 import BeautifulSoup
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import weasyprint

START_URLS = [
    # Android Kernel, GKI, HAL, Device Tree & Architecture
    "https://source.android.com/docs/core/architecture/kernel",
    "https://source.android.com/docs/core/architecture/kernel/generic-kernel-image",
    "https://source.android.com/docs/setup/reference/bazel-support",
    "https://source.android.com/docs/core/architecture/dto",
    "https://source.android.com/docs/core/architecture/hal",
    "https://source.android.com/docs/core/architecture",
    # Kleaf / Bazel (Documentação oficial direto do repositório kernel/build)
    "https://android.googlesource.com/kernel/build/+/refs/heads/main/kleaf/docs/kleaf.md",
    # Git e Repo (Gerenciamento de patch stack e manifestos)
    "https://source.android.com/docs/setup/reference/repo",
    "https://source.android.com/docs/setup/create/coding-tasks",
    "https://source.android.com/docs/setup/download",
    # Linux Kernel Docs (Driver API, Kbuild, DT, USB, MM)
    "https://docs.kernel.org/driver-api/index.html",
    "https://docs.kernel.org/kbuild/index.html",
    "https://docs.kernel.org/devicetree/bindings/index.html",
    "https://docs.kernel.org/devicetree/usage-model.html",
    "https://docs.kernel.org/driver-api/usb/gadget.html",
    "https://docs.kernel.org/usb/gadget_configfs.html",
    "https://docs.kernel.org/admin-guide/mm/index.html",
    "https://docs.kernel.org/core-api/mm-api.html",
    "https://docs.kernel.org/process/changes.html",
]

DOMAIN_RULES = {
    "source.android.com": {
        "prefixes": (
            "/docs/core/architecture",
            "/docs/core/interaction",
            "/docs/core/peripherals",
            "/docs/core/display",
            "/docs/core/graphics",
            "/docs/core/power",
            "/docs/setup/reference",
            "/docs/setup/create",
            "/docs/setup/download",
        ),
        "keywords": (
            "kernel",
            "gki",
            "kmi",
            "kleaf",
            "bazel",
            "device-tree",
            "devicetree",
            "dto",
            "dtbo",
            "dts",
            "vendor",
            "vndk",
            "treble",
            "hal",
            "aidl",
            "hidl",
            "bootloader",
            "boot",
            "ramdisk",
            "initramfs",
            "sepolicy",
            "selinux",
            "vintf",
            "avb",
            "fastboot",
            "repo",
            "git",
            "manifest",
            "patch",
        ),
    },
    "docs.kernel.org": {
        "prefixes": (
            "/driver-api",
            "/kbuild",
            "/devicetree",
            "/usb",
            "/admin-guide/mm",
            "/core-api",
            "/mm",
            "/process",
        ),
        "keywords": (
            "driver",
            "platform",
            "kbuild",
            "kconfig",
            "makefile",
            "devicetree",
            "bindings",
            "yaml",
            "schema",
            "dt-",
            "usb",
            "gadget",
            "configfs",
            "function",
            "mm",
            "cma",
            "memory",
            "dma",
            "alloc",
            "page",
            "slab",
            "vmalloc",
            "changes",
            "api",
            "gpio",
            "pinctrl",
            "regulator",
            "clk",
            "clock",
            "i2c",
            "spi",
            "drm",
            "media",
            "mmc",
            "phy",
            "thermal",
            "mailbox",
            "interconnect",
        ),
    },
    "android.googlesource.com": {
        "prefixes": ("/kernel/build/+/refs/heads/main/kleaf",),
        "keywords": ("kleaf", "bazel", "build", "kernel", "abi", "gki", "ddk"),
    },
}

# Bloqueia traduções, arquiteturas não-ARM e subsistemas de servidor/legados
BLOCKED_PATH_PATTERNS = re.compile(
    r"(/translations/|/zh_CN/|/it_IT/|/ja_JP/|/ko_KR/|/sparc/|/s390/|/x86/|/riscv/|/powerpc/|/mips/|/loongarch/"
    r"|/cxl/|/rapidio/|/acpi/|/infiniband/|/isdn/|/zorro/|/eisa/|/isa/|/firewire/|/parport/|/vme/|/w1/|/xillybus/)",
    re.I,
)

EXPORT_MODE = "both"  # "md", "pdf" ou "both"
MAX_PAGES = 450
PAGES_PER_BATCH = 25
OUTPUT_DIR = "android_lowlevel_docs"
DELAY_SECONDS = 0.5

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; AndroidLowLevelExporter/2.2; +local-study)"
    )
}


def create_http_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    retry_strategy = Retry(
        total=3,
        backoff_factor=1.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def is_lowlevel_relevant(parsed_url) -> bool:
    host = parsed_url.netloc.lower()
    path = parsed_url.path.lower()

    if host not in DOMAIN_RULES:
        return False

    # Evita exports brutos do Gitiles (?format=TEXT, ?format=JSON) e parâmetros de busca
    if parsed_url.query:
        return False

    # No googlesource, foca apenas em arquivos .md para evitar páginas de listagem de diretório
    if host == "android.googlesource.com" and not path.endswith(".md"):
        return False

    if BLOCKED_PATH_PATTERNS.search(path):
        return False

    rules = DOMAIN_RULES[host]
    if not any(path.startswith(prefix) for prefix in rules["prefixes"]):
        return False

    if path.endswith(("index.html", "/repo", "/hal")):
        return True

    return any(kw in path for kw in rules["keywords"])


def normalize_url(base_url: str, href: str) -> str | None:
    if not href:
        return None
    full_url = urljoin(base_url, href)
    clean_url, _ = urldefrag(full_url)
    parsed = urlparse(clean_url)

    if parsed.scheme not in ("http", "https"):
        return None
    if parsed.netloc not in DOMAIN_RULES:
        return None
    if re.search(
        r"\.(zip|apk|tar|gz|xz|bz2|pdf|png|jpg|jpeg|svg|webp|mp4|dtb|dtbo|img|patch|diff)$",
        parsed.path,
        re.I,
    ):
        return None
    if not is_lowlevel_relevant(parsed):
        return None

    return clean_url


def clean_soup(html: str) -> tuple[str, BeautifulSoup]:
    soup = BeautifulSoup(html, "html.parser")

    for selector in [
        "header",
        "footer",
        "nav",
        "aside",
        "script",
        "style",
        "noscript",
        "button",
        "form",
        "svg",
        ".sphinxsidebar",
        ".related",
        ".headerlink",
        "devsite-book-nav",
        "devsite-page-nav",
        "devsite-actions",
        "devsite-feature-tooltip",
        ".devsite-collection-button",
    ]:
        for tag in soup.select(selector):
            tag.decompose()

    title_tag = soup.find("h1") or soup.find("title")
    if title_tag:
        raw_title = title_tag.get_text(" ", strip=True).replace("¶", "")
        title = re.sub(
            r"\s*Stay organized with collections.*$", "", raw_title, flags=re.I
        ).strip()
        if not title or title.startswith("<no title>"):
            title_fallback = soup.find("title")
            title = (
                title_fallback.get_text(" ", strip=True)
                if title_fallback
                else "Sem título"
            )
    else:
        title = "Sem título"

    main_content = (
        soup.find("div", role="main")
        or soup.find("article")
        or soup.find("main")
        or soup.body
        or soup
    )
    return title, main_content


def node_to_markdown(el) -> str:
    if el.name is None:
        return re.sub(r"\s+", " ", str(el))

    name = el.name.lower()
    if name in ("h1", "h2", "h3", "h4", "h5"):
        level = int(name[1])
        txt = el.get_text(" ", strip=True).replace("¶", "")
        return f"\n\n{'#' * level} {txt}\n\n" if txt else ""

    if name == "pre":
        code_el = el.find("code")
        code_txt = (code_el or el).get_text()
        lang = ""
        if code_el and code_el.get("class"):
            for cls in code_el.get("class"):
                if cls.startswith("language-"):
                    lang = cls.replace("language-", "")
                    break
        return f"\n\n```{lang}\n{code_txt.strip()}\n```\n\n"

    if name == "code":
        txt = el.get_text()
        return f"`{txt}`" if txt else ""

    if name == "li":
        inner = "".join(node_to_markdown(c) for c in el.children).strip()
        return f"- {inner}\n" if inner else ""

    if name in ("ul", "ol"):
        items = "".join(node_to_markdown(c) for c in el.children)
        return f"\n{items}\n"

    if name == "p":
        txt = "".join(node_to_markdown(c) for c in el.children).strip()
        return f"\n\n{txt}\n\n" if txt else ""

    if name == "blockquote":
        txt = "".join(node_to_markdown(c) for c in el.children).strip()
        quoted = "\n".join(f"> {line}" for line in txt.splitlines())
        return f"\n\n{quoted}\n\n" if quoted else ""

    if name == "table":
        rows = []
        for tr in el.find_all("tr"):
            cells = [
                td.get_text(" ", strip=True).replace("|", "\\|")
                for td in tr.find_all(["th", "td"])
            ]
            if cells:
                rows.append("| " + " | ".join(cells) + " |")
        if len(rows) >= 1:
            col_count = rows[0].count("|") - 1
            sep = "| " + " | ".join(["---"] * max(1, col_count)) + " |"
            rows.insert(1, sep)
            return "\n\n" + "\n".join(rows) + "\n\n"
        return ""

    if name == "a":
        txt = el.get_text(" ", strip=True)
        href = el.get("href", "")
        if txt and href.startswith("http"):
            return f"[{txt}]({href})"
        return txt

    return "".join(node_to_markdown(c) for c in el.children)


def build_markdown_doc(entries: list[tuple[str, str, BeautifulSoup]]) -> str:
    parts = [
        "# Documentação Android & Linux Kernel Low-Level (GKI, Kleaf, Drivers, DT, USB, MM)\n"
    ]
    for title, url, content_node in entries:
        raw_md = node_to_markdown(content_node)
        normalized_md = re.sub(r"\n{3,}", "\n\n", raw_md).strip()
        parts.append(f"## {title}\n\nFonte: {url}\n\n{normalized_md}\n\n---\n")
    return "\n".join(parts)


def build_pdf_doc(
    entries: list[tuple[str, str, BeautifulSoup]], output_path: str
) -> None:
    sections = []
    for _, url, content_node in entries:
        sections.append(
            f"""
            <section class="doc-page">
                <div class="doc-meta">Fonte: {url}</div>
                {str(content_node)}
            </section>
            <hr class="page-break" />
            """
        )

    full_html = f"""
    <!DOCTYPE html>
    <html lang="pt-BR">
    <head>
        <meta charset="utf-8" />
        <style>
            body {{
                font-family: Arial, sans-serif;
                font-size: 10.5pt;
                line-height: 1.45;
                color: #1f1f1f;
                margin: 22px;
            }}
            h1, h2, h3 {{
                color: #0b57d0;
                page-break-after: avoid;
            }}
            pre, code {{
                background: #f4f6f8;
                padding: 4px 6px;
                border-radius: 4px;
                font-family: monospace;
                font-size: 9pt;
                white-space: pre-wrap;
                word-break: break-word;
            }}
            table {{
                border-collapse: collapse;
                width: 100%;
                margin: 12px 0;
                font-size: 9.5pt;
            }}
            th, td {{
                border: 1px solid #ccc;
                padding: 6px;
                text-align: left;
            }}
            .doc-meta {{
                font-size: 8.5pt;
                color: #555;
                margin-bottom: 12px;
            }}
            .page-break {{
                page-break-after: always;
                border: 0;
            }}
        </style>
    </head>
    <body>
        {"".join(sections)}
    </body>
    </html>
    """
    weasyprint.HTML(string=full_html).write_pdf(output_path)


def flush_batch(
    batch: list[tuple[str, str, BeautifulSoup]],
    batch_idx: int,
    md_dir: str,
    pdf_dir: str,
) -> None:
    if not batch:
        return
    if EXPORT_MODE in ("md", "both"):
        md_path = os.path.join(md_dir, f"lowlevel_parte_{batch_idx:02d}.md")
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(build_markdown_doc(batch))
        print(f"[MD GERADO] {md_path}")

    if EXPORT_MODE in ("pdf", "both"):
        pdf_path = os.path.join(pdf_dir, f"lowlevel_parte_{batch_idx:02d}.pdf")
        build_pdf_doc(batch, pdf_path)
        print(f"[PDF GERADO] {pdf_path}")


def crawl_and_export() -> None:
    md_dir = os.path.join(OUTPUT_DIR, "markdown")
    pdf_dir = os.path.join(OUTPUT_DIR, "pdf")
    if EXPORT_MODE in ("md", "both"):
        os.makedirs(md_dir, exist_ok=True)
    if EXPORT_MODE in ("pdf", "both"):
        os.makedirs(pdf_dir, exist_ok=True)

    session = create_http_session()
    visited: set[str] = set()
    queue: deque[str] = deque(START_URLS)
    batch: list[tuple[str, str, BeautifulSoup]] = []
    batch_idx = 1

    try:
        while queue and len(visited) < MAX_PAGES:
            url = queue.popleft()
            if url in visited:
                continue

            visited.add(url)
            try:
                resp = session.get(url, timeout=20)
                resp.raise_for_status()
            except requests.RequestException as exc:
                print(f"[AVISO] Falha ao baixar {url}: {exc}")
                continue

            title, content_node = clean_soup(resp.text)
            batch.append((title, url, content_node))
            print(f"[{len(visited)}/{MAX_PAGES}] Coletado: {title} ({url})")

            soup = BeautifulSoup(resp.text, "html.parser")
            for link in soup.find_all("a", href=True):
                next_url = normalize_url(url, link["href"])
                if next_url and next_url not in visited:
                    queue.append(next_url)

            if len(batch) >= PAGES_PER_BATCH:
                flush_batch(batch, batch_idx, md_dir, pdf_dir)
                batch.clear()
                batch_idx += 1

            # Aplica delay maior no googlesource para evitar rate-limit (HTTP 429)
            delay = 1.2 if "googlesource.com" in url else DELAY_SECONDS
            time.sleep(delay)
    except KeyboardInterrupt:
        print("\n[INTERROMPIDO] Salvando o lote parcial coletado até agora...")

    if batch:
        flush_batch(batch, batch_idx, md_dir, pdf_dir)


if __name__ == "__main__":
    crawl_and_export()
"""Leitura do conteúdo dos arquivos baixados e comparação de nomes."""
import os
import re
import unicodedata
from datetime import datetime


def normalize(text: str) -> str:
    """Remove acentos, deixa maiúsculo e troca tudo que não é letra/número por espaço."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^A-Za-z0-9]+", " ", text).upper()
    return re.sub(r"\s+", " ", text).strip()


CELL_MARK = "\x01"   # marca de início de célula (planilhas)


def contains_name(normalized_text: str, name: str) -> bool:
    """Planilhas: a célula deve ser o nome ou começar com ele (evita 'ANA MARIA SOUZA' ~ 'MARIA SOUZA').
    PDF/CSV/TXT: o nome completo deve aparecer com limites de palavra na linha."""
    n = normalize(name)
    if not n or not normalized_text:
        return False
    for line in normalized_text.split("\n"):
        if line.startswith(CELL_MARK):
            cell = line[1:]
            if cell == n or cell.startswith(n + " "):
                return True
        elif f" {n} " in f" {line} ":
            return True
    return False


def _read_xlsx(path: str) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    parts = []
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                for v in row:
                    if v is not None and v != "":
                        parts.append(str(v))
    finally:
        wb.close()
    return "\n".join(parts)


def _read_xls(path: str) -> str:
    import xlrd
    book = xlrd.open_workbook(path)
    parts = []
    for sh in book.sheets():
        for r in range(sh.nrows):
            for v in sh.row_values(r):
                if v not in (None, ""):
                    parts.append(str(v))
    return "\n".join(parts)


def _read_pdf(path: str) -> str:
    from pypdf import PdfReader
    reader = PdfReader(path)
    return "\n".join((p.extract_text() or "") for p in reader.pages)


def _read_text(path: str) -> str:
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="ignore")


def extract_text(path: str) -> str:
    """Texto NORMALIZADO, uma linha por célula/linha (vazio se não for possível ler).
    Linhas que vêm de células de planilha começam com CELL_MARK."""
    ext = os.path.splitext(path)[1].lower()
    structured = False
    try:
        if ext in (".xlsx", ".xlsm"):
            raw, structured = _read_xlsx(path), True
        elif ext == ".xls":
            try:
                raw, structured = _read_xls(path), True
            except Exception:
                raw = _read_text(path)   # alguns .xls são HTML/CSV disfarçados
        elif ext == ".pdf":
            raw = _read_pdf(path)
        else:
            raw = _read_text(path)
    except Exception:
        return ""
    lines = [normalize(l) for l in raw.splitlines()]
    pre = CELL_MARK if structured else ""
    return "\n".join(pre + l for l in lines if l)


# ------------------------- Prioridade e datas -------------------------
def priority_regex(prefix: str):
    """'unimed_129_movimentacao_' -> regex tolerante a acentos/separadores + data AAAAMMDD."""
    tokens = [t for t in re.split(r"[^a-z0-9]+", normalize(prefix).lower()) if t]
    sep = r"[\s_\-.]*"
    body = sep.join(re.escape(t) for t in tokens)
    return re.compile(r"^\s*" + body + sep + r"(\d{8})?", re.IGNORECASE)


def ascii_lower(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def parse_priority(filename: str, prefix: str):
    """Retorna (é_prioritário, data|None)."""
    m = priority_regex(prefix).match(ascii_lower(filename))
    if not m:
        return False, None
    date = None
    if m.group(1):
        try:
            date = datetime.strptime(m.group(1), "%Y%m%d")
        except ValueError:
            date = None
    return True, date

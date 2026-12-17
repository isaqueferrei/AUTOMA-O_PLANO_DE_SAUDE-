"""Motor Selenium do PS_AUTOMAÇÃO: login, pesquisa, escolha e download dos arquivos."""
import base64
import glob
import hashlib
import json
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Dict, List, Optional
from urllib.parse import urlparse, parse_qs, unquote

from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains

from .config import Settings, chrome_profile_dir
from .file_reader import extract_text, contains_name, normalize, parse_priority

# ----------------------------- Seletores -----------------------------
SEARCH_INPUT = [
    (By.XPATH, '//*[@id="sbcId"]/form/input'),
    (By.CSS_SELECTOR, '#sbcId input'),
    (By.CSS_SELECTOR, 'input[type="search"]'),
    (By.CSS_SELECTOR, 'input[aria-label*="esquis"]'),
    (By.CSS_SELECTOR, 'input[aria-label*="Search"]'),
]
SEARCH_BUTTON = [
    (By.XPATH, '//*[@id="sbcId"]/form/span[6]/button'),
    (By.CSS_SELECTOR, '#sbcId form button[type="submit"]'),
    (By.CSS_SELECTOR, '#sbcId form button[aria-label*="esquis"]'),
    (By.CSS_SELECTOR, '#sbcId form button[aria-label*="Search"]'),
]
NO_RESULTS_PHRASES = [
    "nenhum resultado", "não encontramos", "nao encontramos", "não há resultados",
    "nenhum item", "we couldn't find", "no results", "nothing here", "não foi possível encontrar",
]
FILE_RX = re.compile(r'([^\n\\/:*?"<>|]+?\.(?:xlsx|xlsm|xls|csv|pdf|txt|zip|docx?|ods))\b', re.I)

# Lê as linhas da lista de resultados (container html-list_* / virtualized-list_*)
JS_READ_ROWS = r"""
const pref = arguments[0];
let root = document.getElementById(pref) ||
           document.querySelector('[id^="html-list"]') ||
           document.querySelector('[id^="virtualized-list"]')?.parentElement ||
           document.querySelector('[role="grid"]') || document.body;
const sel = '[role="row"], [data-automationid="DetailsRow"], [id^="virtualized-list"][id*="_page-"] > div';
let cands = Array.from(root.querySelectorAll(sel));
cands = cands.filter(r => !cands.some(o => o !== r && r.contains(o)));
const out = [];
cands.forEach((r, i) => {
  if (r.querySelector('[role="columnheader"]')) return;
  const txt = (r.innerText || '').trim();
  if (!txt) return;
  r.setAttribute('data-ps-idx', String(i));
  const hero = r.querySelector('[data-id="heroField"], [data-automationid="field-LinkFilename"], ' +
                              '[data-automationid="FieldRenderer-name"], [data-automationid="name"]');
  const a = r.querySelector('a[href]');
  out.push({idx: i, text: txt,
            hero: hero ? ((hero.innerText || hero.getAttribute('title') || '').trim()) : '',
            title: (hero && hero.getAttribute('title')) || '',
            href: a ? a.href : ''});
});
return out;
"""

JS_FETCH_FILE = r"""
const site = arguments[0], path = arguments[1], done = arguments[arguments.length - 1];
const p = path.replace(/'/g, "''");
const url = site + "/_api/web/GetFileByServerRelativePath(decodedurl='" + encodeURIComponent(p) + "')/$value";
fetch(url, {credentials: 'include'}).then(async r => {
  if (!r.ok) { done({ok: false, status: r.status}); return; }
  const bytes = new Uint8Array(await r.arrayBuffer());
  let bin = ''; const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  done({ok: true, b64: btoa(bin), size: bytes.length});
}).catch(e => done({ok: false, status: String(e)}));
"""

JS_FIND_IN_LIST = r"""
const site = arguments[0], list = arguments[1], name = arguments[2], done = arguments[arguments.length - 1];
const f = "FileLeafRef eq '" + name.replace(/'/g, "''") + "'";
const url = site + "/_api/web/GetList(@l)/items?@l='" + encodeURIComponent(list.replace(/'/g, "''")) +
            "'&$select=FileRef,FileLeafRef,Modified&$orderby=Modified desc&$top=5&$filter=" + encodeURIComponent(f);
fetch(url, {credentials: 'include', headers: {'Accept': 'application/json;odata=nometadata'}})
  .then(r => r.ok ? r.json() : {value: []})
  .then(j => done((j.value || []).map(x => x.FileRef)))
  .catch(() => done([]));
"""


class StopRequested(Exception):
    pass


@dataclass
class ResultItem:
    idx: int
    filename: str
    href: str
    priority: bool
    date: Optional[datetime]


@dataclass
class CachedFile:
    path: str
    text: str
    source: str = ""


@dataclass
class DownloadRecord:
    """Um arquivo obtido nesta execução (gravado agora ou já presente na pasta
    com conteúdo idêntico)."""
    filename: str          # nome com que ficou salvo na pasta de destino
    source: str = ""       # nome original do arquivo no SharePoint
    reused: bool = False   # já existia na pasta, com o mesmo conteúdo


@dataclass
class Stats:
    total: int = 0
    processed: int = 0
    found: int = 0
    downloaded: int = 0
    not_found: int = 0


class Automation:
    def __init__(self, settings: Settings, password: str, names: List[str],
                 log: Callable[[str, str], None],
                 on_progress: Callable[[Stats], None],
                 stop_event):
        self.s = settings
        self.password = password
        self.log = log
        self.on_progress = on_progress
        self.stop_event = stop_event
        self.driver: Optional[webdriver.Chrome] = None
        self.stats = Stats()

        # nomes únicos preservando ordem
        seen, self.names = set(), []
        for n in names:
            n = " ".join(n.split())
            if n and normalize(n) not in seen:
                seen.add(normalize(n))
                self.names.append(n)
        self.stats.total = len(self.names)
        self.status: Dict[str, str] = {n: "pendente" for n in self.names}
        # nome do candidato -> arquivo (basename) em que ele foi localizado
        self.name_file: Dict[str, str] = {}
        # arquivos obtidos nesta execução, na ordem
        self.downloads: List[DownloadRecord] = []
        # arquivo de origem (SharePoint) -> basename salvo, apenas desta execução.
        # Impede baixar o mesmo arquivo duas vezes no mesmo processamento mesmo
        # quando o histórico de execuções anteriores está sendo ignorado.
        self.session_sources: Dict[str, str] = {}
        self.ignore_previous = bool(getattr(self.s, "ignore_previous_downloads", False))

        self.cache: List[CachedFile] = []
        self.dest = self.s.download_dir
        self.tmp = os.path.join(self.dest, ".ps_tmp")
        self.index_path = os.path.join(self.dest, ".ps_index.json")
        self.index: Dict[str, str] = {}   # arquivo de origem -> arquivo salvo

        u = urlparse(self.s.sharepoint_url)
        self.host = f"{u.scheme}://{u.netloc}"
        m = re.match(r"(/sites/[^/]+)", u.path) or re.match(r"(/teams/[^/]+)", u.path)
        self.site = self.host + (m.group(1) if m else "")
        q = parse_qs(u.query)
        self.folder = unquote(q.get("id", [""])[0]) or ""
        self.list_path = unquote(u.path.split("/Forms/")[0]) if "/Forms/" in u.path else ""

    # ----------------------------------------------------------- utilitários
    def _check_stop(self):
        if self.stop_event.is_set():
            raise StopRequested()

    def _sleep(self, sec: float):
        end = time.time() + sec
        while time.time() < end:
            self._check_stop()
            time.sleep(0.2)

    def snapshot(self) -> dict:
        """Retrato do andamento, usado pela interface para os contadores e para as
        listas clicáveis (localizados / baixados / não encontrados)."""
        loc, nf, pend = [], [], []
        for n in self.names:
            st = self.status.get(n, "pendente")
            if st == "localizado":
                loc.append({"name": n, "file": self.name_file.get(n, "")})
            elif st == "nao_encontrado":
                nf.append(n)
            else:
                pend.append(n)
        baixados = []
        for d in self.downloads:
            baixados.append({
                "file": d.filename,
                "source": d.source,
                "reused": d.reused,
                "names": [n for n in self.names if self.name_file.get(n) == d.filename],
            })
        return {
            "total": self.stats.total,
            "processed": self.stats.processed,
            "found": self.stats.found,
            "downloaded": self.stats.downloaded,
            "not_found": self.stats.not_found,
            "localizados": loc,
            "nao_encontrados": nf,
            "pendentes": pend,
            "baixados": baixados,
            "dest": self.dest,
        }

    def _emit(self):
        try:
            self.on_progress(self.snapshot())
        except Exception:
            pass

    def _find(self, locators, timeout: float = 0.0, visible: bool = True):
        end = time.time() + timeout
        while True:
            for by, sel in locators:
                try:
                    for el in self.driver.find_elements(by, sel):
                        if not visible or el.is_displayed():
                            return el
                except WebDriverException:
                    pass
            if time.time() >= end:
                return None
            self._check_stop()
            time.sleep(0.3)

    # ----------------------------------------------------------- navegador
    def _start_driver(self):
        os.makedirs(self.tmp, exist_ok=True)
        opts = webdriver.ChromeOptions()
        if self.s.show_browser:
            opts.add_argument("--start-maximized")
        else:
            opts.add_argument("--headless=new")
            opts.add_argument("--window-size=1600,1000")
        if self.s.persistent_profile:
            opts.add_argument(f"--user-data-dir={chrome_profile_dir()}")
        opts.add_argument("--disable-notifications")
        opts.add_argument("--no-first-run")
        opts.add_argument("--no-default-browser-check")
        opts.add_experimental_option("excludeSwitches", ["enable-logging", "enable-automation"])
        opts.add_experimental_option("prefs", {
            "download.default_directory": self.tmp,
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
            "safebrowsing.enabled": True,
            "profile.default_content_setting_values.automatic_downloads": 1,
            "credentials_enable_service": False,
            "profile.password_manager_enabled": False,
        })
        kw = {}
        if sys.platform == "win32":
            kw["popen_kw"] = {"creation_flags": 0x08000000}  # CREATE_NO_WINDOW
        self.log("Iniciando o Google Chrome" + ("" if self.s.show_browser else " (oculto)") + "...", "info")
        self.driver = webdriver.Chrome(options=opts, service=Service(**kw))
        self.driver.set_script_timeout(180)
        try:
            self.driver.execute_cdp_cmd("Browser.setDownloadBehavior",
                                        {"behavior": "allow", "downloadPath": self.tmp})
        except Exception:
            pass

    def _login(self):
        self.log("Abrindo a pasta do SharePoint...", "info")
        self.driver.get(self.s.sharepoint_url)
        end = time.time() + self.s.login_timeout
        did_email = did_pwd = warned = False
        skip = getattr(self.s, "skip_login", False)
        while time.time() < end:
            self._check_stop()
            if self._find(SEARCH_INPUT):
                self.log("Acesso ao SharePoint confirmado.", "ok")
                return
            url = (self.driver.current_url or "").lower()
            if any(h in url for h in ("login.microsoftonline", "login.live", "adfs", "/sso", "login.windows")):
                if skip:
                    # 'Já estou conectado': nunca digita credenciais; a sessão do perfil
                    # do Chrome deve bastar. Se não bastar, o login é manual.
                    if not warned:
                        warned = True
                        if self.s.show_browser:
                            self.log("A sessão salva expirou: conclua o login na janela do Chrome.", "warn")
                        else:
                            self.log("Sessão expirada e navegador oculto. Ligue 'Mostrar navegador' "
                                     "ou desligue 'Já estou conectado'.", "warn")
                    self._sleep(1)
                    continue
                if not did_email and self.s.email:
                    el = self._find([(By.NAME, "loginfmt"), (By.ID, "i0116")])
                    if el:
                        el.clear(); el.send_keys(self.s.email)
                        btn = self._find([(By.ID, "idSIButton9")])
                        btn.click() if btn else el.send_keys(Keys.ENTER)
                        did_email = True
                        self.log("E-mail informado.", "info")
                        self._sleep(2)
                        continue
                    tile = self._find([(By.CSS_SELECTOR, f'[data-test-id="{self.s.email}"]')])
                    if tile:
                        tile.click(); did_email = True; self._sleep(2); continue
                if not did_pwd and self.password:
                    el = self._find([(By.NAME, "passwd"), (By.ID, "i0118"), (By.ID, "passwordInput")])
                    if el:
                        el.clear(); el.send_keys(self.password)
                        btn = self._find([(By.ID, "idSIButton9"), (By.ID, "submitButton")])
                        btn.click() if btn else el.send_keys(Keys.ENTER)
                        did_pwd = True
                        self.log("Senha informada.", "info")
                        self._sleep(3)
                        continue
                # "Continuar conectado?"
                if self._find([(By.ID, "KmsiCheckboxField"), (By.ID, "KmsiDescription")]):
                    btn = self._find([(By.ID, "idSIButton9")])
                    if btn:
                        btn.click(); self._sleep(2); continue
                if not warned:
                    warned = True
                    if self.s.show_browser:
                        self.log("Aguardando conclusão do login/MFA no navegador...", "warn")
                    else:
                        self.log("Login pede interação (MFA?). Ative 'Mostrar navegador' na 1ª execução.", "warn")
            self._sleep(1)
        raise RuntimeError("Tempo de login esgotado. Verifique credenciais/MFA.")

    # ----------------------------------------------------------- pesquisa
    def _read_rows(self) -> List[dict]:
        try:
            return self.driver.execute_script(JS_READ_ROWS, "html-list_3") or []
        except WebDriverException:
            return []

    def _no_results_visible(self) -> bool:
        try:
            body = (self.driver.execute_script("return document.body.innerText") or "").lower()
        except WebDriverException:
            return False
        return any(p in body for p in NO_RESULTS_PHRASES)

    def _search(self, name: str) -> List[ResultItem]:
        box = self._find(SEARCH_INPUT, timeout=15)
        if not box:
            self.log("Barra de pesquisa não encontrada; recarregando a pasta...", "warn")
            self.driver.get(self.s.sharepoint_url)
            box = self._find(SEARCH_INPUT, timeout=30)
            if not box:
                raise RuntimeError("Barra de pesquisa indisponível.")
        before = "|".join(r["text"] for r in self._read_rows()[:5])
        box.click()
        box.send_keys(Keys.CONTROL, "a"); box.send_keys(Keys.DELETE)
        box.send_keys(name)
        btn = self._find(SEARCH_BUTTON, timeout=2)
        try:
            btn.click() if btn else box.send_keys(Keys.ENTER)
        except WebDriverException:
            box.send_keys(Keys.ENTER)

        end = time.time() + self.s.results_timeout
        last_sig, stable = None, 0
        changed = False
        while time.time() < end:
            self._sleep(0.8)
            rows = self._read_rows()
            sig = "|".join(r["text"] for r in rows[:5])
            if sig != before:
                changed = True
            if changed and not rows and self._no_results_visible():
                return []
            if changed and rows:
                stable = stable + 1 if sig == last_sig else 0
                if stable >= 2:
                    break
            last_sig = sig
        else:
            if not changed:
                rows = self._read_rows()
                if self._no_results_visible() and not rows:
                    return []
                self.log("Resultados não mudaram após a pesquisa; usando o que está na tela.", "warn")

        items = []
        for r in rows:
            fname = self._filename_from_row(r)
            if not fname:
                continue
            pr, dt = parse_priority(fname, self.s.priority_prefix)
            items.append(ResultItem(r["idx"], fname, r.get("href", ""), pr, dt))
        return items

    @staticmethod
    def _filename_from_row(r: dict) -> str:
        for src in (r.get("title"), r.get("hero"), r.get("text")):
            if src:
                m = FILE_RX.search(src)
                if m:
                    return m.group(1).strip()
        first = (r.get("hero") or r.get("text") or "").strip().splitlines()
        return first[0].strip() if first else ""

    def _choose(self, items: List[ResultItem]) -> Optional[ResultItem]:
        pri = [i for i in items if i.priority]
        if pri:
            pri.sort(key=lambda i: i.date or datetime.min, reverse=True)
            return pri[0]
        if self.s.fallback_first_result and items:
            return items[0]
        return None

    # ----------------------------------------------------------- download
    def _candidate_paths(self, item: ResultItem) -> List[str]:
        paths = []
        if item.href:
            p = unquote(urlparse(item.href).path)
            if p.lower().endswith(item.filename.lower()):
                paths.append(p)
        if self.folder:
            paths.append(self.folder.rstrip("/") + "/" + item.filename)
        return paths

    def _fetch(self, server_path: str) -> Optional[bytes]:
        try:
            res = self.driver.execute_async_script(JS_FETCH_FILE, self.site, server_path)
        except WebDriverException:
            return None
        if res and res.get("ok"):
            return base64.b64decode(res["b64"])
        return None

    def _download_bytes(self, item: ResultItem) -> Optional[bytes]:
        for p in self._candidate_paths(item):
            data = self._fetch(p)
            if data:
                return data
        if self.list_path:
            try:
                refs = self.driver.execute_async_script(JS_FIND_IN_LIST, self.site, self.list_path, item.filename) or []
            except WebDriverException:
                refs = []
            for ref in refs:
                data = self._fetch(ref)
                if data:
                    return data
        return self._download_via_ui(item)

    def _download_via_ui(self, item: ResultItem) -> Optional[bytes]:
        """Plano B: seleciona a linha e usa o botão 'Baixar' do SharePoint."""
        self.log("Baixando pela interface do SharePoint...", "info")
        for f in glob.glob(os.path.join(self.tmp, "*")):
            try: os.remove(f)
            except OSError: pass
        try:
            row = self.driver.find_element(By.CSS_SELECTOR, f'[data-ps-idx="{item.idx}"]')
        except WebDriverException:
            return None
        clicked = False
        try:
            ActionChains(self.driver).context_click(row).perform()
            self._sleep(1)
            mi = self._find([
                (By.XPATH, '//button[@role="menuitem"][.//*[normalize-space()="Baixar"] or normalize-space()="Baixar"]'),
                (By.XPATH, '//button[@role="menuitem"][.//*[normalize-space()="Download"] or normalize-space()="Download"]'),
                (By.CSS_SELECTOR, 'button[name="Baixar"], button[name="Download"]'),
            ], timeout=4)
            if mi:
                mi.click(); clicked = True
        except WebDriverException:
            pass
        if not clicked:
            try:
                chk = row.find_elements(By.CSS_SELECTOR, '[role="checkbox"], [data-automationid="DetailsRowCheck"]')
                (chk[0] if chk else row).click()
                self._sleep(1)
                btn = self._find([
                    (By.CSS_SELECTOR, 'button[data-automationid="downloadCommand"]'),
                    (By.CSS_SELECTOR, 'button[name="Baixar"], button[name="Download"]'),
                    (By.XPATH, '//button[.//span[normalize-space()="Baixar" or normalize-space()="Download"]]'),
                ], timeout=4)
                if btn:
                    btn.click(); clicked = True
            except WebDriverException:
                pass
        if not clicked:
            return None
        end = time.time() + 120
        while time.time() < end:
            self._sleep(1)
            files = [f for f in glob.glob(os.path.join(self.tmp, "*"))
                     if not f.endswith((".crdownload", ".tmp"))]
            if files:
                self._sleep(1)
                with open(files[0], "rb") as fh:
                    data = fh.read()
                os.remove(files[0])
                return data
        return None

    # ----------------------------------------------------------- arquivos locais
    def _load_index(self):
        try:
            with open(self.index_path, "r", encoding="utf-8") as f:
                self.index = json.load(f)
        except Exception:
            self.index = {}

    def _save_index(self):
        try:
            with open(self.index_path, "w", encoding="utf-8") as f:
                json.dump(self.index, f, ensure_ascii=False, indent=2)
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.kernel32.SetFileAttributesW(self.index_path, 0x02)  # oculto
        except Exception:
            pass

    def _preload_existing(self):
        files = sorted(glob.glob(os.path.join(self.dest, "PLANO_DE_SAUDE_*")))
        if not files:
            return
        self.log(f"Lendo {len(files)} arquivo(s) já existentes na pasta de destino...", "info")
        rev = {v: k for k, v in self.index.items()}
        for f in files:
            self._check_stop()
            self.cache.append(CachedFile(f, extract_text(f), rev.get(os.path.basename(f), "")))

    def _target_name(self, item: ResultItem, data: bytes) -> str:
        ext = os.path.splitext(item.filename)[1] or ".xlsx"
        d = item.date or datetime.now()
        sep = self.s.date_separator or "-"
        base = f"PLANO_DE_SAUDE_{d:%d}{sep}{d:%m}{sep}{d:%Y}"
        new_hash = hashlib.md5(data).hexdigest()
        n = 1
        while True:
            name = base + (f" ({n})" if n > 1 else "") + ext
            path = os.path.join(self.dest, name)
            if not os.path.exists(path):
                return path
            with open(path, "rb") as fh:
                if hashlib.md5(fh.read()).hexdigest() == new_hash:
                    return path   # mesmo conteúdo: reaproveita
            n += 1

    def _register_download(self, saved_path: str, source: str, reused: bool) -> None:
        """Guarda o arquivo na lista desta execução (sem repetir o mesmo arquivo)."""
        base = os.path.basename(saved_path)
        self.session_sources[source] = base
        if any(d.filename == base for d in self.downloads):
            return
        self.downloads.append(DownloadRecord(filename=base, source=source, reused=reused))
        self.stats.downloaded = len(self.downloads)

    def _find_in_cache(self, name: str) -> Optional[CachedFile]:
        for c in self.cache:
            if c.text and contains_name(c.text, name):
                return c
        return None

    def _mark(self, name: str, status: str, file: str = ""):
        if self.status.get(name) != "pendente":
            return
        self.status[name] = status
        if file:
            self.name_file[name] = file
        self.stats.processed += 1
        if status == "nao_encontrado":
            self.stats.not_found += 1
        else:
            self.stats.found += 1
        self._emit()

    def _mark_others(self, cf: CachedFile, current: str):
        for other in self.names:
            if other != current and self.status[other] == "pendente" and contains_name(cf.text, other):
                self._mark(other, "localizado", os.path.basename(cf.path))
                self.log(f"   ↳ {other} também está em {os.path.basename(cf.path)}", "ok")

    # ----------------------------------------------------------- fluxo principal
    def run(self) -> Dict[str, str]:
        started = time.time()
        os.makedirs(self.dest, exist_ok=True)
        self._load_index()
        self._emit()
        try:
            if self.ignore_previous:
                self.log("Modo 'ignorar já baixados': o histórico e os arquivos já existentes "
                         "na pasta serão desconsiderados; cada arquivo ainda é baixado uma única "
                         "vez nesta execução.", "warn")
            elif self.s.use_existing_files:
                self._preload_existing()
            self._start_driver()
            self._login()

            for i, name in enumerate(self.names, 1):
                self._check_stop()
                if self.status[name] != "pendente":
                    continue
                self.log(f"[{i}/{len(self.names)}] {name}", "title")

                hit = self._find_in_cache(name)
                if hit:
                    self.log(f"   Já consta em {os.path.basename(hit.path)} — não é preciso pesquisar.", "ok")
                    self._mark(name, "localizado", os.path.basename(hit.path))
                    continue

                items = self._search(name)
                if not items:
                    self.log("   Nenhum documento encontrado.", "err")
                    self._mark(name, "nao_encontrado")
                    continue

                chosen = self._choose(items)
                if not chosen:
                    self.log(f"   {len(items)} resultado(s), mas nenhum começa com "
                             f"'{self.s.priority_prefix}'.", "err")
                    self._mark(name, "nao_encontrado")
                    continue
                extra = len([x for x in items if x.priority]) - 1
                self.log(f"   Arquivo escolhido: {chosen.filename}"
                         + (f"  (+{extra} prioritário(s) ignorado(s))" if extra > 0 else ""), "info")

                same_run = self.session_sources.get(chosen.filename)
                if same_run and os.path.exists(os.path.join(self.dest, same_run)):
                    self.log(f"   Arquivo já baixado nesta execução como {same_run}.", "ok")
                    self._mark(name, "localizado", same_run)
                    continue

                saved = self.index.get(chosen.filename)
                if saved and not self.ignore_previous and os.path.exists(os.path.join(self.dest, saved)):
                    self.log(f"   Arquivo já baixado anteriormente como {saved}.", "warn")
                    self._mark(name, "localizado", saved)
                    continue

                data = self._download_bytes(chosen)
                if not data:
                    self.log("   Falha ao baixar o arquivo.", "err")
                    self._mark(name, "nao_encontrado")
                    continue

                target = self._target_name(chosen, data)
                reused = os.path.exists(target)
                if not reused:
                    with open(target, "wb") as fh:
                        fh.write(data)
                    self.log(f"   ✔ Salvo: {os.path.basename(target)}", "ok")
                else:
                    self.log(f"   Conteúdo idêntico a {os.path.basename(target)} (não duplicado).", "warn")
                self._register_download(target, chosen.filename, reused)
                self.index[chosen.filename] = os.path.basename(target)
                self._save_index()

                cf = CachedFile(target, extract_text(target), chosen.filename)
                self.cache.append(cf)
                if cf.text and not contains_name(cf.text, name):
                    self.log("   Atenção: o nome não foi localizado no conteúdo do arquivo — confira.", "warn")
                self._mark(name, "localizado", os.path.basename(target))
                self._mark_others(cf, name)
                self._emit()

        except StopRequested:
            self.log("Execução interrompida pelo usuário.", "warn")
        except Exception as e:
            self.log(f"Erro: {e}", "err")
        finally:
            try:
                if self.driver:
                    self.driver.quit()
            except Exception:
                pass
            shutil.rmtree(self.tmp, ignore_errors=True)

        nf = [n for n, s in self.status.items() if s == "nao_encontrado"]
        pend = [n for n, s in self.status.items() if s == "pendente"]
        self.log("─" * 60, "dim")
        self.log(f"Resumo: {self.stats.found} localizado(s) · {self.stats.downloaded} arquivo(s) baixado(s) · "
                 f"{len(nf)} não encontrado(s) · {int(time.time() - started)}s", "title")
        for n in nf:
            self.log(f"   ✖ Não encontrado: {n}", "err")
        for n in pend:
            self.log(f"   • Não processado: {n}", "dim")
        self._emit()
        snap = self.snapshot()
        snap["elapsed"] = int(time.time() - started)
        return snap

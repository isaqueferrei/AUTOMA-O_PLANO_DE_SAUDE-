"""Configurações e credenciais do PS_AUTOMAÇÃO."""
import json
import os
import sys
from dataclasses import dataclass, asdict, fields

APP_NAME = "PS_AUTOMAÇÃO"
APP_ID = "PS_AUTOMACAO"
APP_VERSION = "1.1.0"
KEYRING_SERVICE = "PS_AUTOMACAO_SHAREPOINT"

DEFAULT_URL = (
    "https://enesaengenharia.sharepoint.com/sites/Corporativo/Documentos%20Compartilhados/"
    "Forms/AllItems.aspx?id=%2Fsites%2FCorporativo%2FDocumentos%20Compartilhados%2FEnesa%2F"
    "129%20%2D%20ARACRUZ%2FDP%2F13%2EBENEF%C3%8DCIOS%2F02%2ESAUDE%2FRelat%C3%B3rios%20Unimed"
    "&viewid=d73a88d8%2D313c%2D413e%2Db77b%2D9aa51bf9262b"
)

# C:\Users\<usuario>\Downloads\PLANOS DE SAUDE
DEFAULT_DOWNLOAD_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "PLANOS DE SAUDE")


def resource_path(rel: str) -> str:
    """Caminho de recurso funcionando tanto no .py quanto no .exe (PyInstaller)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, rel)


def app_data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    path = os.path.join(base, APP_ID)
    os.makedirs(path, exist_ok=True)
    return path


def local_data_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    path = os.path.join(base, APP_ID)
    os.makedirs(path, exist_ok=True)
    return path


def chrome_profile_dir() -> str:
    path = os.path.join(local_data_dir(), "chrome_profile")
    os.makedirs(path, exist_ok=True)
    return path


def logs_dir() -> str:
    path = os.path.join(local_data_dir(), "logs")
    os.makedirs(path, exist_ok=True)
    return path


CONFIG_FILE = os.path.join(app_data_dir(), "config.json")


@dataclass
class Settings:
    sharepoint_url: str = DEFAULT_URL
    download_dir: str = DEFAULT_DOWNLOAD_DIR
    show_browser: bool = True
    email: str = ""
    remember_password: bool = True
    priority_prefix: str = "unimed_129_movimentacao_"
    fallback_first_result: bool = False      # baixar 1º resultado se não houver prioritário
    use_existing_files: bool = True          # considerar arquivos já salvos na pasta
    persistent_profile: bool = True          # manter login do Chrome entre execuções
    skip_login: bool = False                 # já conectado: não preencher e-mail/senha
    ignore_previous_downloads: bool = False  # rebaixar arquivos de execuções anteriores
    results_timeout: int = 20                # segundos aguardando resultados da pesquisa
    login_timeout: int = 240                 # segundos para concluir login/MFA
    date_separator: str = "-"                # Windows não aceita "/" em nome de arquivo

    @classmethod
    def load(cls) -> "Settings":
        s = cls()
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            valid = {f.name for f in fields(cls)}
            for k, v in data.items():
                if k in valid:
                    setattr(s, k, v)
        except FileNotFoundError:
            pass
        except Exception:
            pass
        if s.date_separator in ("/", "\\", ":", "*", "?", '"', "<", ">", "|"):
            s.date_separator = "-"
        return s

    def save(self) -> None:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)


# ---------------- Credenciais (Gerenciador de Credenciais do Windows) ----------------
def get_password(email: str) -> str:
    if not email:
        return ""
    try:
        import keyring
        return keyring.get_password(KEYRING_SERVICE, email) or ""
    except Exception:
        return ""


def set_password(email: str, password: str) -> bool:
    if not email:
        return False
    try:
        import keyring
        if password:
            keyring.set_password(KEYRING_SERVICE, email, password)
        else:
            try:
                keyring.delete_password(KEYRING_SERVICE, email)
            except Exception:
                pass
        return True
    except Exception:
        return False

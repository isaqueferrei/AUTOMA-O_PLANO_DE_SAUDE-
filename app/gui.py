"""Interface gráfica do PS_AUTOMAÇÃO (modo escuro, laranja + azul)."""
import os
import queue
import sys
import threading
from datetime import datetime
from tkinter import filedialog

import customtkinter as ctk

from .config import (APP_NAME, APP_VERSION, Settings, get_password, set_password,
                     resource_path, logs_dir)

# ------------------------------ Paleta ------------------------------
BG = "#0A0F1C"
CARD = "#111A2E"
CARD_2 = "#16223B"
BORDER = "#1F2E4D"
ORANGE = "#FF7A1A"
ORANGE_H = "#FF9442"
BLUE = "#2D8CFF"
BLUE_H = "#5AA6FF"
TEXT = "#E8EEF9"
MUTED = "#8A9BBD"
RED = "#FF5C6C"
GREEN = "#3DDC97"
YELLOW = "#FFC857"

# Telas baixas (ex.: 1366x768, com ~720px de área útil) usam espaçamentos menores,
# senão o card "Execução" — e com ele os botões Iniciar/Parar — não cabe na janela.
COMPACT = False

ctk.set_appearance_mode("dark")


def F(size=13, weight="normal"):
    return ctk.CTkFont(family="Segoe UI", size=size, weight=weight)


class Card(ctk.CTkFrame):
    def __init__(self, master, title=None, accent=BLUE, **kw):
        super().__init__(master, fg_color=CARD, corner_radius=16, border_width=1, border_color=BORDER, **kw)
        self.title_label = self.accent_bar = None
        if title:
            head = ctk.CTkFrame(self, fg_color="transparent")
            head.pack(fill="x", padx=18, pady=(9, 4) if COMPACT else (14, 6))
            self.accent_bar = ctk.CTkFrame(head, width=4, height=18, fg_color=accent, corner_radius=2)
            self.accent_bar.pack(side="left", padx=(0, 10))
            self.title_label = ctk.CTkLabel(head, text=title, font=F(14, "bold"), text_color=TEXT)
            self.title_label.pack(side="left")

    def set_title(self, text, accent=None):
        if self.title_label:
            self.title_label.configure(text=text)
        if accent and self.accent_bar:
            self.accent_bar.configure(fg_color=accent)


class StatTile(ctk.CTkFrame):
    """Pílula de contagem. Largura fixa: o número reserva espaço para 4 dígitos,
    então o rótulo nunca é empurrado para fora da pílula quando o contador cresce."""

    def __init__(self, master, label, color, width, command=None):
        super().__init__(master, fg_color=CARD, corner_radius=10, border_width=1,
                         border_color=BORDER, height=38, width=width)
        self.pack_propagate(False)      # não deixa os filhos redimensionarem a pílula
        self.accent = color
        self.command = command
        self.value = ctk.CTkLabel(self, text="0", font=F(17, "bold"), text_color=color,
                                  width=44, anchor="e")
        self.value.pack(side="left", padx=(10, 6), pady=4)
        self.caption = ctk.CTkLabel(self, text=label, font=F(11), text_color=MUTED, anchor="w")
        self.caption.pack(side="left", fill="x", expand=True, padx=(0, 10))
        if command:
            # A pílula vira botão: abre a lista correspondente no painel de nomes.
            for w in (self, self.value, self.caption):
                try:
                    w.configure(cursor="hand2")
                except Exception:
                    pass
                w.bind("<Button-1>", self._click)
                w.bind("<Enter>", self._hover_on)
                w.bind("<Leave>", self._hover_off)

    def _click(self, _e=None):
        if self.command:
            self.command()

    def _hover_on(self, _e=None):
        self.configure(fg_color=CARD_2, border_color=self.accent)

    def _hover_off(self, _e=None):
        self.configure(fg_color=CARD, border_color=BORDER)

    def set(self, v):
        self.value.configure(text=str(v))



# ======================= Listas de resultado (texto puro) =======================
NAMES_TITLE = "Candidatos  ·  um nome completo por linha"

VIEW_TITLE = {
    "localizados":     ("Localizados  ·  {nome} - {plano}", GREEN),
    "baixados":        ("Baixados  ·  {arquivo} - {nomes}", ORANGE),
    "nao_encontrados": ("Não encontrados  ·  um nome por linha, pronto para rodar de novo", RED),
    "pendentes":       ("Não processados  ·  um nome por linha", MUTED),
}
VIEW_LABEL = {"localizados": "Localizados", "baixados": "Baixados",
              "nao_encontrados": "Não encontrados", "pendentes": "Não processados"}


def report_lines(report: dict, mode: str):
    """Converte o resultado da automação na lista de texto exibida ao usuário."""
    if not report:
        return []
    if mode == "localizados":
        return [f"{it['name']} - {it.get('file') or 'arquivo não identificado'}"
                for it in report.get("localizados", [])]
    if mode == "baixados":
        out = []
        for it in report.get("baixados", []):
            nomes = it.get("names") or []
            line = it.get("file", "")
            if nomes:
                line += " - " + ", ".join(nomes)
            if it.get("reused"):
                line += "   [já existia na pasta]"
            out.append(line)
        return out
    if mode == "nao_encontrados":
        return list(report.get("nao_encontrados", []))
    if mode == "pendentes":
        return list(report.get("pendentes", []))
    return []


# ============================ Tela final de resumo ============================
class SummaryWindow(ctk.CTkToplevel):
    """Mostrada ao fim da execução: quem foi baixado e quem não foi."""

    def __init__(self, master, report: dict, on_use_names, on_open_folder):
        super().__init__(master)
        self.report = report
        self.on_use_names = on_use_names
        self.title(f"{APP_NAME} · Resumo da execução")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(880, max(640, sw - 80)), min(620, max(460, sh - 140))
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        self.minsize(640, 430)
        self.configure(fg_color=BG)
        self.transient(master)
        self.after(150, self.grab_set)
        _set_icon(self)

        loc = report.get("localizados", [])
        bx = report.get("baixados", [])
        nf = report.get("nao_encontrados", [])
        pend = report.get("pendentes", [])

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 6))
        ttl = ctk.CTkFrame(head, fg_color="transparent")
        ttl.pack(side="left")
        ctk.CTkLabel(ttl, text="Resumo da execução", font=F(19, "bold"),
                     text_color=TEXT).pack(anchor="w")
        sub = f"{report.get('processed', 0)} de {report.get('total', 0)} nome(s) processado(s)"
        if report.get("elapsed") is not None:
            sub += f"  ·  {report['elapsed']}s"
        ctk.CTkLabel(ttl, text=sub, font=F(12), text_color=MUTED).pack(anchor="w")

        for label, color, width, val in (("Não encontrados", RED, 168, len(nf)),
                                         ("Baixados", ORANGE, 126, len(bx)),
                                         ("Localizados", GREEN, 142, len(loc))):
            t = StatTile(head, label, color, width)
            t.set(val)
            t.pack(side="right", padx=4)

        tabs = ctk.CTkTabview(self, fg_color=CARD, border_width=1, border_color=BORDER,
                              corner_radius=16, segmented_button_fg_color=CARD_2,
                              segmented_button_selected_color=BLUE,
                              segmented_button_selected_hover_color=BLUE_H,
                              segmented_button_unselected_color=CARD_2,
                              segmented_button_unselected_hover_color=BORDER,
                              text_color=TEXT, anchor="w")
        tabs.pack(fill="both", expand=True, padx=20, pady=(8, 8))

        self._tab(tabs, f"Baixados ({len(bx)})", report_lines(report, "baixados"),
                  "Nenhum arquivo foi baixado nesta execução.", ORANGE)
        self._tab(tabs, f"Localizados ({len(loc)})", report_lines(report, "localizados"),
                  "Nenhum nome foi localizado.", GREEN)
        self._tab(tabs, f"Não encontrados ({len(nf)})", report_lines(report, "nao_encontrados"),
                  "Nenhum nome ficou sem resultado.", RED)
        if pend:
            self._tab(tabs, f"Não processados ({len(pend)})", report_lines(report, "pendentes"),
                      "", MUTED)

        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(fill="x", padx=20, pady=(0, 16))
        if report.get("dest"):
            ctk.CTkLabel(foot, text=report["dest"], font=F(11), text_color=MUTED,
                         anchor="w").pack(side="left", fill="x", expand=True, padx=(0, 10))
        ctk.CTkButton(foot, text="Fechar", width=110, height=38, fg_color="transparent",
                      border_width=1, border_color=BORDER, hover_color=CARD_2,
                      command=self.destroy).pack(side="right")
        ctk.CTkButton(foot, text="📁  Abrir pasta", width=140, height=38, fg_color=CARD,
                      hover_color=CARD_2, border_width=1, border_color=BORDER,
                      command=on_open_folder).pack(side="right", padx=8)
        faltaram = nf + pend
        if faltaram:
            ctk.CTkButton(foot, text=f"↻  Rodar de novo os {len(faltaram)} que faltaram", height=38,
                          fg_color=ORANGE, hover_color=ORANGE_H, text_color="#1A0D00",
                          font=F(13, "bold"),
                          command=lambda: self._use(faltaram)).pack(side="right", padx=8)

    def _tab(self, tabs, name, lines, empty, color):
        fr = tabs.add(name)
        box = ctk.CTkTextbox(fr, fg_color="#070B15", border_width=1, border_color=BORDER,
                             corner_radius=10, font=ctk.CTkFont(family="Consolas", size=12),
                             text_color=color if lines else MUTED, wrap="none")
        box.pack(fill="both", expand=True, pady=(2, 6))
        box.insert("1.0", "\n".join(lines) if lines else empty)
        bar = ctk.CTkFrame(fr, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 2))
        ctk.CTkLabel(bar, text=f"{len(lines)} linha(s)", font=F(11),
                     text_color=MUTED).pack(side="left")
        ctk.CTkButton(bar, text="Copiar", width=90, height=30, fg_color=CARD_2, hover_color=BORDER,
                      border_width=1, border_color=BORDER, font=F(12),
                      command=lambda: self._copy(lines)).pack(side="right")

    def _copy(self, lines):
        try:
            self.clipboard_clear()
            self.clipboard_append("\n".join(lines))
        except Exception:
            pass

    def _use(self, names):
        self.on_use_names(names)
        self.destroy()


# =========================== Janela de configurações ===========================
class SettingsWindow(ctk.CTkToplevel):
    def __init__(self, master, settings: Settings, on_save):
        super().__init__(master)
        self.s, self.on_save = settings, on_save
        self.title(f"{APP_NAME} · Configurações")
        self.geometry("680x640")
        self.configure(fg_color=BG)
        self.resizable(False, True)
        self.transient(master)
        self.after(150, self.grab_set)
        _set_icon(self)

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(16, 0))

        c1 = Card(body, "SharePoint", ORANGE); c1.pack(fill="x", pady=(0, 12))
        self.url = self._entry(c1, "URL da pasta", settings.sharepoint_url)
        self.prefix = self._entry(c1, "Prefixo prioritário do arquivo", settings.priority_prefix)

        c2 = Card(body, "Downloads", BLUE); c2.pack(fill="x", pady=(0, 12))
        row = ctk.CTkFrame(c2, fg_color="transparent"); row.pack(fill="x", padx=18, pady=(0, 6))
        ctk.CTkLabel(row, text="Pasta de destino", font=F(12), text_color=MUTED).pack(anchor="w")
        inner = ctk.CTkFrame(row, fg_color="transparent"); inner.pack(fill="x")
        self.dest = ctk.CTkEntry(inner, height=36, fg_color=CARD_2, border_color=BORDER, font=F(12))
        self.dest.insert(0, settings.download_dir); self.dest.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(inner, text="Procurar", width=90, height=36, fg_color=BLUE, hover_color=BLUE_H,
                      command=self._browse).pack(side="left", padx=(8, 0))
        self.sep = self._entry(c2, "Separador da data no nome  (PLANO_DE_SAUDE_DD-MM-AAAA)", settings.date_separator)

        c3 = Card(body, "Comportamento", ORANGE); c3.pack(fill="x", pady=(0, 12))
        self.sw_existing = self._switch(c3, "Considerar arquivos já existentes na pasta (evita duplicados)",
                                        settings.use_existing_files)
        self.sw_fallback = self._switch(c3, "Se não houver arquivo prioritário, baixar o 1º resultado",
                                        settings.fallback_first_result)
        self.sw_profile = self._switch(c3, "Manter login do Chrome entre execuções (perfil próprio)",
                                       settings.persistent_profile)
        self.res_to = self._entry(c3, "Tempo máx. aguardando resultados (s)", str(settings.results_timeout))
        self.login_to = self._entry(c3, "Tempo máx. para login / MFA (s)", str(settings.login_timeout))

        foot = ctk.CTkFrame(self, fg_color="transparent"); foot.pack(fill="x", padx=16, pady=14)
        ctk.CTkButton(foot, text="Cancelar", width=110, height=38, fg_color="transparent", border_width=1,
                      border_color=BORDER, hover_color=CARD_2, command=self.destroy).pack(side="right")
        ctk.CTkButton(foot, text="Salvar", width=130, height=38, fg_color=ORANGE, hover_color=ORANGE_H,
                      text_color="#1A0D00", font=F(13, "bold"), command=self._save).pack(side="right", padx=8)

    def _entry(self, parent, label, value):
        f = ctk.CTkFrame(parent, fg_color="transparent"); f.pack(fill="x", padx=18, pady=(0, 10))
        ctk.CTkLabel(f, text=label, font=F(12), text_color=MUTED).pack(anchor="w")
        e = ctk.CTkEntry(f, height=36, fg_color=CARD_2, border_color=BORDER, font=F(12))
        e.insert(0, value); e.pack(fill="x")
        return e

    def _switch(self, parent, label, value):
        sw = ctk.CTkSwitch(parent, text=label, font=F(12), text_color=TEXT, progress_color=ORANGE,
                           button_color=TEXT, button_hover_color="#FFFFFF")
        sw.pack(anchor="w", padx=18, pady=6)
        sw.select() if value else sw.deselect()
        return sw

    def _browse(self):
        d = filedialog.askdirectory(initialdir=self.dest.get() or os.path.expanduser("~"))
        if d:
            self.dest.delete(0, "end"); self.dest.insert(0, os.path.normpath(d))

    def _save(self):
        s = self.s
        s.sharepoint_url = self.url.get().strip() or s.sharepoint_url
        s.priority_prefix = self.prefix.get().strip() or s.priority_prefix
        s.download_dir = self.dest.get().strip() or s.download_dir
        sep = self.sep.get().strip() or "-"
        s.date_separator = "-" if any(c in sep for c in '/\\:*?"<>|') else sep
        s.use_existing_files = bool(self.sw_existing.get())
        s.fallback_first_result = bool(self.sw_fallback.get())
        s.persistent_profile = bool(self.sw_profile.get())
        for attr, ent in (("results_timeout", self.res_to), ("login_timeout", self.login_to)):
            try:
                setattr(s, attr, max(5, int(ent.get())))
            except ValueError:
                pass
        s.save()
        self.on_save()
        self.destroy()


# ================================ Janela principal ================================
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.settings = Settings.load()
        self.q = queue.Queue()
        self.stop_event = threading.Event()
        self.worker = None
        # Último retrato da execução (contadores + listas), usado pelas pílulas clicáveis.
        self.report = None
        self.final_report = None
        # Painel de nomes: None = edição normal; senão, o modo de lista em exibição.
        self.view_mode = None
        self._names_backup = None
        self._view_text = None
        self.log_file = os.path.join(logs_dir(), f"log_{datetime.now():%Y%m%d}.txt")

        self.title(APP_NAME)
        # A janela precisa caber na tela: em 1366x768 a área útil tem ~720px de altura,
        # e um geometry fixo de 800px jogava o rodapé (botões Iniciar/Parar) para fora.
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        avail_w, avail_h = max(800, sw - 40), max(540, sh - 90)
        w, h = min(1240, avail_w), min(800, avail_h)
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        self.minsize(min(1160, avail_w), min(560, avail_h))
        self.compact = h < 760          # telas baixas: layout mais enxuto
        global COMPACT
        COMPACT = self.compact
        self.configure(fg_color=BG)
        _set_icon(self)

        self._build_header()
        self._build_log()      # empacotado antes (side=bottom) para manter altura fixa
        self._build_body()
        self._load_credentials()
        self._apply_skip_login_state()
        self.after(100, self._poll_queue)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.log(f"{APP_NAME} v{APP_VERSION} pronto. Cole os nomes (um por linha) e clique em Iniciar.", "dim")

    # ------------------------------------------------------------- layout
    def _build_header(self):
        h = ctk.CTkFrame(self, fg_color="transparent")
        h.pack(fill="x", padx=24, pady=(9, 6) if self.compact else (18, 10))
        logo = ctk.CTkFrame(h, width=44, height=44, corner_radius=12, fg_color=ORANGE)
        logo.pack(side="left"); logo.pack_propagate(False)
        ctk.CTkLabel(logo, text="PS", font=F(17, "bold"), text_color="#1A0D00").pack(expand=True)
        t = ctk.CTkFrame(h, fg_color="transparent"); t.pack(side="left", padx=12)
        title = ctk.CTkFrame(t, fg_color="transparent"); title.pack(anchor="w")
        ctk.CTkLabel(title, text="PS_", font=F(22, "bold"), text_color=ORANGE).pack(side="left")
        ctk.CTkLabel(title, text="AUTOMAÇÃO", font=F(22, "bold"), text_color=BLUE).pack(side="left")
        ctk.CTkLabel(t, text="Download de relatórios de plano de saúde · SharePoint", font=F(12),
                     text_color=MUTED).pack(anchor="w")

        ctk.CTkButton(h, text="⚙  Configurações", width=150, height=38, corner_radius=10,
                      fg_color=CARD, hover_color=CARD_2, border_width=1, border_color=BORDER,
                      font=F(13), command=self._open_settings).pack(side="right")
        # 140px: "●  Executando" mede 108px e a pílula não recorta o texto que a excede,
        # então a folga evita letras aparecendo fora do fundo arredondado.
        self.status_pill = ctk.CTkLabel(h, text="●  Parado", font=F(12, "bold"), text_color=MUTED,
                                        fg_color=CARD, corner_radius=10, width=140, height=34)
        self.status_pill.pack(side="right", padx=10)
        # As três pílulas são clicáveis: abrem a lista correspondente no painel de nomes.
        self.t_nf = StatTile(h, "Não encontrados", RED, 168,
                             command=lambda: self._show_list("nao_encontrados"))
        self.t_nf.pack(side="right", padx=4)
        self.t_down = StatTile(h, "Baixados", ORANGE, 126,
                               command=lambda: self._show_list("baixados"))
        self.t_down.pack(side="right", padx=4)
        self.t_found = StatTile(h, "Localizados", GREEN, 142,
                                command=lambda: self._show_list("localizados"))
        self.t_found.pack(side="right", padx=4)

    def _build_body(self):
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(side="top", fill="both", expand=True, padx=24)
        body.grid_columnconfigure(0, weight=0, minsize=382)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        # Rolável: em telas baixas o conteúdo continua alcançável em vez de ser cortado.
        left = ctk.CTkScrollableFrame(body, fg_color="transparent", width=360)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))

        # --- Credenciais
        cred = Card(left, "Credenciais Microsoft 365", ORANGE); cred.pack(fill="x")
        ctk.CTkLabel(cred, text="E-mail", font=F(12), text_color=MUTED).pack(anchor="w", padx=18)
        self.email = ctk.CTkEntry(cred, height=38, fg_color=CARD_2, border_color=BORDER, font=F(13),
                                  placeholder_text="nome.sobrenome@enesa.com.br")
        self.email.pack(fill="x", padx=18, pady=(2, 6) if self.compact else (2, 10))
        ctk.CTkLabel(cred, text="Senha", font=F(12), text_color=MUTED).pack(anchor="w", padx=18)
        pw_row = ctk.CTkFrame(cred, fg_color="transparent")
        pw_row.pack(fill="x", padx=18, pady=(2, 6) if self.compact else (2, 8))
        self.password = ctk.CTkEntry(pw_row, height=38, fg_color=CARD_2, border_color=BORDER, font=F(13), show="•")
        self.password.pack(side="left", fill="x", expand=True)
        self.eye = ctk.CTkButton(pw_row, text="👁", width=40, height=38, fg_color=CARD_2, hover_color=BORDER,
                                 command=self._toggle_pw)
        self.eye.pack(side="left", padx=(6, 0))
        self.remember = ctk.CTkCheckBox(cred, text="Lembrar senha (Gerenciador de Credenciais do Windows)",
                                        font=F(11), text_color=MUTED, fg_color=ORANGE, hover_color=ORANGE_H,
                                        border_color=BORDER, checkbox_width=18, checkbox_height=18)
        self.remember.pack(anchor="w", padx=18, pady=(0, 8) if self.compact else (0, 16))

        # --- Execução
        run = Card(left, "Execução", BLUE); run.pack(fill="x", pady=8 if self.compact else 14)
        # Linha do switch + contador. Antes o "0 / 0" era posicionado com place() em
        # coordenada fixa, o que o jogava para fora do card quando a altura mudava.
        run_row = ctk.CTkFrame(run, fg_color="transparent")
        run_row.pack(fill="x", padx=18, pady=(2, 6))
        self.sw_browser = ctk.CTkSwitch(run_row, text="Mostrar navegador", font=F(13), text_color=TEXT,
                                        progress_color=BLUE, command=self._toggle_browser)
        self.sw_browser.pack(side="left")
        self.progress_lbl = ctk.CTkLabel(run_row, text="0 / 0", font=F(12, "bold"), text_color=MUTED)
        self.progress_lbl.pack(side="right")
        self.sw_browser.select() if self.settings.show_browser else self.sw_browser.deselect()

        # A barra fica logo abaixo do contador "0 / 0", e não no fim do card: assim
        # Iniciar/Parar continuam sendo o último elemento e nunca saem da área visível.
        self.progress = ctk.CTkProgressBar(run, height=8, corner_radius=4, progress_color=ORANGE,
                                           fg_color=CARD_2)
        self.progress.pack(fill="x", padx=18, pady=(2, 10))
        self.progress.set(0)

        self.sw_skip_login = ctk.CTkSwitch(run, text="Já estou conectado (não pedir credenciais)",
                                           font=F(12), text_color=TEXT, progress_color=GREEN,
                                           command=self._toggle_skip_login)
        self.sw_skip_login.pack(anchor="w", padx=18, pady=(0, 4))
        self.sw_skip_login.select() if self.settings.skip_login else self.sw_skip_login.deselect()

        self.sw_ignore_downloaded = ctk.CTkSwitch(run, text="Ignorar já baixados", font=F(12),
                                                  text_color=TEXT, progress_color=YELLOW,
                                                  command=self._toggle_ignore_downloaded)
        self.sw_ignore_downloaded.pack(anchor="w", padx=18,
                                       pady=(0, 10) if self.compact else (0, 0))
        (self.sw_ignore_downloaded.select() if self.settings.ignore_previous_downloads
         else self.sw_ignore_downloaded.deselect())
        if not self.compact:
            ctk.CTkLabel(run, text="Rebaixa o que veio em outros processamentos · "
                                   "nunca duplica aqui",
                         font=F(10), text_color=MUTED,
                         justify="left").pack(anchor="w", padx=(46, 18), pady=(0, 6))

        btns = ctk.CTkFrame(run, fg_color="transparent")
        btns.pack(fill="x", padx=18, pady=(0, 10) if self.compact else (0, 16))
        btns.grid_columnconfigure((0, 1), weight=1)
        _bh = 40 if self.compact else 46
        self.btn_start = ctk.CTkButton(btns, text="▶  Iniciar", height=_bh, corner_radius=12, font=F(15, "bold"),
                                       fg_color=ORANGE, hover_color=ORANGE_H, text_color="#1A0D00",
                                       text_color_disabled="#7A4A22", command=self._start)
        self.btn_start.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.btn_stop = ctk.CTkButton(btns, text="■  Parar", height=_bh, corner_radius=12, font=F(15, "bold"),
                                      fg_color=BLUE, hover_color=BLUE_H, state="disabled",
                                      text_color_disabled="#BFD8FF", command=self._stop)
        self.btn_stop.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        # --- Nomes (também é onde as listas de resultado são exibidas)
        self.names_card = Card(body, NAMES_TITLE, ORANGE)
        self.names_card.grid(row=0, column=1, sticky="nsew")
        self.names = ctk.CTkTextbox(self.names_card, fg_color=CARD_2, border_width=1,
                                    border_color=BORDER, corner_radius=12, font=F(13), wrap="none")
        self.names.pack(fill="both", expand=True, padx=18, pady=(4, 8))
        self.names.bind("<KeyRelease>", lambda e: self._count_names())
        nb = ctk.CTkFrame(self.names_card, fg_color="transparent")
        nb.pack(fill="x", padx=18, pady=(0, 14))
        self.count_lbl = ctk.CTkLabel(nb, text="0 nomes", font=F(12), text_color=MUTED)
        self.count_lbl.pack(side="left")
        for txt, cmd in (("Limpar", self._clear_names), ("Colar", self._paste_names)):
            ctk.CTkButton(nb, text=txt, width=86, height=32, fg_color=CARD_2, hover_color=BORDER,
                          border_width=1, border_color=BORDER, command=cmd).pack(side="right", padx=(6, 0))
        # Só aparece enquanto uma lista de resultado está sendo exibida.
        self.btn_back = ctk.CTkButton(nb, text="↩  Voltar aos nomes", width=160, height=32,
                                      fg_color=CARD_2, hover_color=BORDER, border_width=1,
                                      border_color=ORANGE, font=F(12), command=self._restore_names)

    def _build_log(self):
        wrap = Card(self, "Log de execução", BLUE)
        wrap.pack(side="bottom", fill="x", padx=24, pady=(8, 10) if self.compact else (14, 20))
        bar = ctk.CTkFrame(wrap, fg_color="transparent"); bar.place(relx=1.0, x=-18, y=12, anchor="ne")
        ctk.CTkButton(bar, text="📁  Abrir pasta", width=120, height=28, fg_color=CARD_2, hover_color=BORDER,
                      font=F(12), command=self._open_folder).pack(side="left", padx=4)
        ctk.CTkButton(bar, text="Limpar log", width=100, height=28, fg_color=CARD_2, hover_color=BORDER,
                      font=F(12), command=self._clear_log).pack(side="left", padx=4)
        self.logbox = ctk.CTkTextbox(wrap, height=72 if self.compact else 170,
                                     fg_color="#070B15", border_width=1, border_color=BORDER,
                                     corner_radius=12, font=ctk.CTkFont(family="Consolas", size=12),
                                     text_color=TEXT, wrap="word")
        self.logbox.pack(fill="both", expand=True, padx=18, pady=(4, 10) if self.compact else (4, 16))
        for tag, color in (("info", TEXT), ("ok", GREEN), ("warn", YELLOW), ("err", RED),
                           ("title", ORANGE), ("dim", MUTED), ("time", "#4F6290")):
            self.logbox.tag_config(tag, foreground=color)
        self.logbox.configure(state="disabled")

    # ------------------------------------------------------------- ações
    def _toggle_pw(self):
        self.password.configure(show="" if self.password.cget("show") else "•")

    def _toggle_browser(self):
        self.settings.show_browser = bool(self.sw_browser.get())
        self.settings.save()
        self.log(f"Navegador {'visível' if self.settings.show_browser else 'oculto (headless)'}.", "dim")

    def _toggle_skip_login(self):
        self.settings.skip_login = bool(self.sw_skip_login.get())
        self.settings.save()
        self._apply_skip_login_state()
        if self.settings.skip_login:
            self.log("Modo 'já conectado': usa a sessão salva do Chrome, sem e-mail/senha.", "dim")
        else:
            self.log("Credenciais reativadas.", "dim")

    def _toggle_ignore_downloaded(self):
        self.settings.ignore_previous_downloads = bool(self.sw_ignore_downloaded.get())
        self.settings.save()
        if self.settings.ignore_previous_downloads:
            self.log("'Ignorar já baixados' ligado: o histórico e os arquivos já presentes na pasta "
                     "serão desconsiderados, então relatórios de outras execuções são baixados de "
                     "novo. Nesta execução, cada arquivo continua sendo baixado uma única vez.", "warn")
        else:
            self.log("'Ignorar já baixados' desligado: arquivos do histórico são reaproveitados.", "dim")

    def _apply_skip_login_state(self):
        """Com 'já conectado' ligado, os campos de credencial ficam desabilitados."""
        state = "disabled" if self.settings.skip_login else "normal"
        for w in (self.email, self.password, self.eye, self.remember):
            try:
                w.configure(state=state)
            except Exception:
                pass

    def _load_credentials(self):
        if self.settings.email:
            self.email.insert(0, self.settings.email)
            pw = get_password(self.settings.email) if self.settings.remember_password else ""
            if pw:
                self.password.insert(0, pw)
        self.remember.select() if self.settings.remember_password else self.remember.deselect()

    def _save_credentials(self):
        email = self.email.get().strip()
        self.settings.email = email
        self.settings.remember_password = bool(self.remember.get())
        self.settings.save()
        set_password(email, self.password.get() if self.settings.remember_password else "")

    def _get_names(self):
        """Nomes digitados. As listas de resultado usam "{nome} - {arquivo}", então o
        que vem depois de " - " é descartado: dá para rodar de novo sem limpar nada."""
        out = []
        for line in self.names.get("1.0", "end").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name = line.split(" - ", 1)[0].strip()
            if name:
                out.append(name)
        return out

    def _count_names(self):
        if self.view_mode:
            n = len([l for l in self.names.get("1.0", "end").splitlines() if l.strip()])
            self.count_lbl.configure(text=f"{n} linha{'s' if n != 1 else ''}")
            return
        n = len(self._get_names())
        self.count_lbl.configure(text=f"{n} nome{'s' if n != 1 else ''}")

    # --------------------------------------------- listas de resultado no painel
    def _show_list(self, mode):
        """Clique em uma pílula: mostra a lista correspondente no painel de nomes."""
        if not self.report:
            self.log("Ainda não há resultados — rode uma execução primeiro.", "warn")
            return
        lines = report_lines(self.report, mode)
        if not lines:
            self.log(f"Nenhum item em '{VIEW_LABEL[mode]}'.", "dim")
            return
        if self.view_mode is None:
            self._names_backup = self.names.get("1.0", "end-1c")
        self.view_mode = mode
        self._render_view(lines)
        self.btn_back.pack(side="right", padx=(6, 0))
        title, accent = VIEW_TITLE[mode]
        self.names_card.set_title(f"{title}   ({len(lines)})", accent)

    def _render_view(self, lines):
        self.names.delete("1.0", "end")
        self.names.insert("1.0", "\n".join(lines))
        self._view_text = self.names.get("1.0", "end-1c")
        self._count_names()

    def _restore_names(self):
        """Volta ao texto que o usuário tinha digitado antes de abrir uma lista."""
        backup = self._names_backup
        self._leave_view()
        self.names.delete("1.0", "end")
        if backup:
            self.names.insert("1.0", backup)
        self._count_names()

    def _leave_view(self, keep_text=False):
        """Sai do modo lista. Com keep_text, o que está na tela vira a entrada real."""
        self.view_mode = None
        self._view_text = None
        self._names_backup = None
        self.btn_back.pack_forget()
        self.names_card.set_title(NAMES_TITLE, ORANGE)
        if keep_text:
            self._count_names()

    def _use_names(self, names):
        """Carrega uma lista de nomes no painel (botão da tela de resumo)."""
        self._leave_view()
        self.names.delete("1.0", "end")
        self.names.insert("1.0", "\n".join(names))
        self._count_names()
        self.log(f"{len(names)} nome(s) carregado(s) no painel para uma nova execução.", "ok")

    def _paste_names(self):
        if self.view_mode:
            self._leave_view(keep_text=True)
        try:
            self.names.insert("end", self.clipboard_get())
        except Exception:
            pass
        self._count_names()

    def _clear_names(self):
        if self.view_mode:
            self._leave_view()
        self.names.delete("1.0", "end"); self._count_names()

    def _clear_log(self):
        self.logbox.configure(state="normal"); self.logbox.delete("1.0", "end"); self.logbox.configure(state="disabled")

    def _open_folder(self):
        d = self.settings.download_dir
        os.makedirs(d, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(d)

    def _open_settings(self):
        if self.worker and self.worker.is_alive():
            self.log("Pare a execução antes de alterar as configurações.", "warn"); return
        SettingsWindow(self, self.settings, lambda: self.log("Configurações salvas.", "ok"))

    def _set_running(self, running: bool):
        self.btn_start.configure(state="disabled" if running else "normal")
        self.btn_stop.configure(state="normal" if running else "disabled")
        self.sw_browser.configure(state="disabled" if running else "normal")
        self.sw_skip_login.configure(state="disabled" if running else "normal")
        self.sw_ignore_downloaded.configure(state="disabled" if running else "normal")
        if not running:
            self._apply_skip_login_state()
        self.status_pill.configure(text="●  Executando" if running else "●  Parado",
                                   text_color=ORANGE if running else MUTED)

    def _start(self):
        if self.view_mode == "baixados":
            self.log("O painel está mostrando a lista de arquivos baixados. Clique em "
                     "'↩ Voltar aos nomes' antes de iniciar.", "warn")
            return
        names = self._get_names()
        if not names:
            self.log("Informe ao menos um nome.", "warn"); return
        # O que está na tela (inclusive uma lista de não encontrados) vira a entrada real.
        if self.view_mode:
            self._leave_view(keep_text=True)
        self.final_report = None
        skip = bool(self.sw_skip_login.get())
        if skip:
            self.log("Usando a sessão já conectada do Chrome (sem e-mail/senha).", "dim")
            self.settings.save()
        else:
            if not self.email.get().strip():
                self.log("Informe o e-mail nas credenciais, ou ligue 'Já estou conectado'.", "warn")
            self._save_credentials()
        self.stop_event.clear()
        self._on_progress_ui({"total": len(names), "processed": 0, "found": 0, "downloaded": 0,
                              "not_found": 0, "localizados": [], "baixados": [],
                              "nao_encontrados": [], "pendentes": list(names),
                              "dest": self.settings.download_dir})
        self._set_running(True)
        self.log("═" * 60, "dim")
        self.log(f"Iniciando com {len(names)} nome(s). Destino: {self.settings.download_dir}", "title")

        from .automation import Automation
        auto = Automation(self.settings, "" if skip else self.password.get(), names,
                          log=lambda m, l="info": self.q.put(("log", m, l)),
                          on_progress=lambda st: self.q.put(("progress", st)),
                          stop_event=self.stop_event)

        def job():
            try:
                self.q.put(("result", auto.run()))
            except Exception as e:
                self.q.put(("log", f"Erro inesperado: {e}", "err"))
                try:
                    self.q.put(("result", auto.snapshot()))
                except Exception:
                    pass
            finally:
                self.q.put(("done",))

        self.worker = threading.Thread(target=job, daemon=True)
        self.worker.start()

    def _stop(self):
        self.stop_event.set()
        self.btn_stop.configure(state="disabled")
        self.status_pill.configure(text="●  Parando...", text_color=YELLOW)
        self.log("Solicitando parada...", "warn")

    # ------------------------------------------------------------- fila / log
    def log(self, msg, level="info"):
        ts = datetime.now().strftime("%H:%M:%S")
        self.logbox.configure(state="normal")
        self.logbox.insert("end", f"{ts}  ", "time")
        self.logbox.insert("end", msg + "\n", level)
        self.logbox.see("end")
        self.logbox.configure(state="disabled")
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} [{level}] {msg}\n")
        except Exception:
            pass

    def _on_progress_ui(self, snap: dict):
        self.report = snap
        self.t_found.set(snap["found"]); self.t_down.set(snap["downloaded"])
        self.t_nf.set(snap["not_found"])
        total = max(snap["total"], 1)
        self.progress.set(snap["processed"] / total)
        self.progress_lbl.configure(text=f"{snap['processed']} / {snap['total']}")
        # Lista aberta e não editada: acompanha a execução ao vivo.
        if self.view_mode and self._view_text is not None \
                and self.names.get("1.0", "end-1c") == self._view_text:
            lines = report_lines(snap, self.view_mode)
            if lines and "\n".join(lines) != self._view_text:
                self._render_view(lines)
                title, accent = VIEW_TITLE[self.view_mode]
                self.names_card.set_title(f"{title}   ({len(lines)})", accent)

    def _poll_queue(self):
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == "log":
                    self.log(item[1], item[2])
                elif item[0] == "progress":
                    self._on_progress_ui(item[1])
                elif item[0] == "result":
                    self.final_report = item[1]
                    self._on_progress_ui(item[1])
                elif item[0] == "done":
                    self._set_running(False)
                    if self.final_report:
                        self._show_summary(self.final_report)
                        self.final_report = None
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def _show_summary(self, report: dict):
        try:
            SummaryWindow(self, report, self._use_names, self._open_folder)
        except Exception as e:
            self.log(f"Não foi possível abrir a tela de resumo: {e}", "warn")

    def _on_close(self):
        if self.worker and self.worker.is_alive():
            self.stop_event.set()
        self.destroy()


def _set_icon(win):
    ico = resource_path(os.path.join("assets", "ps_automacao.ico"))
    if sys.platform == "win32" and os.path.exists(ico):
        try:
            win.after(200, lambda: win.iconbitmap(ico))
        except Exception:
            pass


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Enesa.PS_AUTOMACAO")
        except Exception:
            pass
    App().mainloop()

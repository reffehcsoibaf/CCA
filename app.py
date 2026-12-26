"""CCA (Claude Code Acessível): janela leve, só com controles padrão do Windows, para
conversar com o Claude Code pelo Claude Agent SDK.

Atalhos: Alt+1 sessões por pasta, Alt+2 conversa, Alt+3 mensagem, Alt+P reabre
a pergunta do Claude, Alt+T pasta de trabalho, Alt+S liga e desliga a fala automática,
Alt+L limite de uso, Alt+R andamento das sessões, Alt+F fila de mensagens agendadas, Ctrl+vírgula
configurações, Ctrl+N nova sessão, F2 renomear, Ctrl+M mover sessão para
outra pasta, Ctrl+Q sair, Escape interrompe a resposta."""

import concurrent.futures
import datetime
import json
import os
import shutil
import subprocess
import tempfile
import threading
import webbrowser
import zipfile

import wx

import feedback
import formatting
import limits
import list_edge
import links
import markup
import navegador
import scheduled
import session_state
import sessions
import subjects
import transfer
import updater
from session_state import NEW_SESSION_TITLE, READY_STATES, Session
from worker import OTHER, AgentWorker, Answer, fetch_models

NL = chr(10)
DEFAULTS = {
    "permission_mode": "default",
    "model": "",
    "effort": "",
    "chrome": False,
    "navegador": True,
    "sound_attention": True,
    "sound_done": True,
    "sound_list_edge": True,
    "speak_steps": True,
    "speak_answer": False,
    "compact_mode": "remind",
    "compact_reminder": 200_000,
}


def find_cli():
    try:
        import claude_agent_sdk
        bundled = os.path.join(os.path.dirname(claude_agent_sdk.__file__), "_bundled", "claude.exe")
        if os.path.exists(bundled):
            return bundled
    except ImportError:
        pass
    return shutil.which("claude")


def sdk_version():
    try:
        from importlib.metadata import version
        return version("claude-agent-sdk")
    except Exception:
        return ""


def log_path():
    return os.path.join(os.path.dirname(sessions.config_path()), "registro.txt")


class MessageDialog(wx.Dialog):
    def __init__(self, parent, title, text, found=(), label="Texto da mensagem"):
        super().__init__(parent, title=title, size=(700, 500),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        sizer = wx.BoxSizer(wx.VERTICAL)
        label = wx.StaticText(self, label=label)
        self.text = wx.TextCtrl(self, value=text, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        row = wx.BoxSizer(wx.HORIZONTAL)
        if found:
            button = wx.Button(self, label=f"&Links e arquivos: {links.summary(found)}…")
            button.Bind(wx.EVT_BUTTON, lambda e: LinksDialog.show(self, found))
            row.Add(button, 0, wx.RIGHT, 5)
        row.Add(wx.Button(self, wx.ID_CANCEL, "Fechar"), 0)
        sizer.Add(label, 0, wx.ALL, 5)
        sizer.Add(self.text, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)
        sizer.Add(row, 0, wx.ALL | wx.ALIGN_RIGHT, 5)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CANCEL)
        self.text.SetFocus()
        self.text.SetInsertionPoint(0)


class UpdateDialog(wx.Dialog):
    """Versão nova: o foco fica no texto somente leitura com as novidades; o Tab
    leva aos botões. `choice` fica "install", "page" ou "no"."""

    def __init__(self, parent, release, can_install):
        super().__init__(parent, title=f"Versão nova do {formatting.APP_NAME}", size=(640, 520),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.choice = "no"
        label = f"Versão {release.version} disponível e novidades"
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label=label), 0, wx.ALL, 8)
        self.text = wx.TextCtrl(self, value=update_text(release, can_install), name=label,
                                style=wx.TE_MULTILINE | wx.TE_READONLY)
        sizer.Add(self.text, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        if can_install:
            yes, no = wx.Button(self, wx.ID_YES, "&Sim"), wx.Button(self, wx.ID_NO, "&Não")
            yes.Bind(wx.EVT_BUTTON, lambda e: self._end("install"))
        else:
            yes, no = wx.Button(self, wx.ID_YES, "Abrir a página de &download"), wx.Button(self, wx.ID_NO, "&Fechar")
            yes.Bind(wx.EVT_BUTTON, lambda e: self._end("page"))
        no.Bind(wx.EVT_BUTTON, lambda e: self._end("no"))
        row.Add(yes, 0, wx.RIGHT, 8)
        row.Add(no)
        sizer.Add(row, 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_NO)
        self.text.SetInsertionPoint(0)
        self.text.SetFocus()
        self.CentreOnParent()

    def _end(self, choice):
        self.choice = choice
        self.EndModal(wx.ID_OK)


def update_text(release, can_install):
    lines = [f"Versão {release.version} do {formatting.APP_NAME} disponível. Você usa a versão {formatting.VERSION}."]
    if release.size:
        lines.append(f"Tamanho do download: {release.size / 1048576:.1f} MB.")
    lines += ["", "Novidades desde a sua versão:"]
    for version, notes in release.history or [(release.version, release.notes)]:
        lines += ["", f"Versão {version}", notes or "(sem texto de novidades)"]
    lines.append("")
    if can_install:
        lines.append("Se você instalar, o app baixa o arquivo, confere o SHA-256, troca os arquivos do programa, "
                     "fecha e abre de novo já atualizado. Suas sessões, preferências e fila não são afetadas.")
        lines.append("Deseja baixar e instalar agora? Use Tab para chegar aos botões Sim e Não.")
    elif not release.asset_url:
        lines.append("Esta versão foi publicada sem o arquivo de atualização, por isso não dá para instalar daqui. "
                     "Tente de novo mais tarde em Ajuda, Verificar atualizações, ou abra a página de download.")
    else:
        lines.append("Esta cópia é de desenvolvimento (tem pasta .git) e não se atualiza sozinha. Abra a página de "
                     "download ou use o git.")
    return NL.join(lines)


class LinksDialog(wx.Dialog):
    """Links e arquivos de uma mensagem. Enter abre; os botões leem o arquivo
    aqui mesmo, abrem a pasta dele ou copiam o endereço."""

    def __init__(self, parent, found):
        super().__init__(parent, title="Links e arquivos da mensagem", size=(700, 420),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.found = list(found)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Links e arquivos"), 0, wx.LEFT | wx.TOP, 5)
        self.list = wx.ListBox(self, choices=[link.describe() for link in self.found], style=wx.LB_SINGLE)
        sizer.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)
        row = wx.BoxSizer(wx.HORIZONTAL)
        for label, handler in (("&Abrir", self.on_open), ("Ler &aqui", self.on_read),
                               ("Abrir &pasta", self.on_folder), ("&Copiar endereço", self.on_copy)):
            button = wx.Button(self, label=label)
            button.Bind(wx.EVT_BUTTON, lambda e, h=handler: h())
            row.Add(button, 0, wx.RIGHT, 5)
        row.Add(wx.Button(self, wx.ID_CANCEL, "&Fechar"), 0)
        sizer.Add(row, 0, wx.ALL | wx.ALIGN_RIGHT, 5)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CANCEL)
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self.on_open())
        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)
        if self.found:
            self.list.SetSelection(0)
        self.list.SetFocus()

    @classmethod
    def show(cls, parent, found):
        with cls(parent, found) as dialog:
            dialog.ShowModal()

    def _on_key(self, event):
        if (wx.Window.FindFocus() is self.list and not event.HasAnyModifiers()
                and event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER)):
            self.on_open()
            return
        event.Skip()

    def _selected(self):
        index = self.list.GetSelection()
        return self.found[index] if index != wx.NOT_FOUND else None

    def _status(self, text):
        parent = self.GetParent()
        while parent is not None and not isinstance(parent, MainFrame):
            parent = parent.GetParent()
        if parent:
            parent.announce(text)

    def on_open(self):
        link = self._selected()
        if not link:
            return
        try:
            if link.kind == "url":
                webbrowser.open(link.target)
                self._status("Abrindo no navegador.")
            elif link.runnable:
                # Abrir direto executaria o programa ou script.
                subprocess.Popen(["notepad.exe", link.target])
                self._status("Este tipo de arquivo seria executado; abri no Bloco de Notas.")
            else:
                os.startfile(link.target)
                self._status("Abrindo " + os.path.basename(link.target))
        except OSError as exc:
            self._status(f"Não consegui abrir: {exc}")

    def on_read(self):
        link = self._selected()
        if not link:
            return
        if link.kind != "file":
            self._status("Ler aqui só vale para arquivos.")
            return
        text = links.read_text(link.target)
        if text is None:
            self._status("Não é um arquivo de texto, ou é grande demais para ler aqui. Use Abrir.")
            return
        with MessageDialog(self, os.path.basename(link.target), text,
                           links.find_links(text, os.path.dirname(link.target)),
                           label="Conteúdo do arquivo") as dialog:
            dialog.ShowModal()

    def on_folder(self):
        link = self._selected()
        if not link:
            return
        if link.kind != "file":
            self._status("Abrir pasta só vale para arquivos.")
            return
        if os.path.isdir(link.target):
            os.startfile(link.target)
        else:
            subprocess.Popen(["explorer.exe", "/select,", link.target])

    def on_copy(self):
        link = self._selected()
        if link and wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(link.target))
            wx.TheClipboard.Close()
            self._status("Endereço copiado.")


class RequestDialog(wx.Dialog):
    """Pergunta ou pedido de permissão do Claude, como a janela de versão nova
    do TeleZapp: o texto, somente leitura, recebe o foco; o Tab leva aos
    botões. Escape fecha sem responder; Alt+P na janela principal reabre.
    Não é modal: se o Claude cancelar a pergunta, a janela principal a fecha."""

    def __init__(self, parent, request, on_choice, on_dismiss):
        title = "Pedido de permissão" if request.kind == "permission" else "Pergunta do Claude"
        super().__init__(parent, title=title, size=(640, 460),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.on_dismiss = on_dismiss
        self.answered = False
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label=title), 0, wx.ALL, 8)
        self.text = wx.TextCtrl(
            self, value=formatting.request_dialog_text(request.text, request.options, OTHER),
            name=title, style=wx.TE_MULTILINE | wx.TE_READONLY)
        sizer.Add(self.text, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        row = wx.WrapSizer(wx.HORIZONTAL)
        for i, label in enumerate(request.options):
            # & no rótulo viraria atalho de tecla; && mostra o caractere.
            button = wx.Button(self, label=label.replace("&", "&&"))
            button.Bind(wx.EVT_BUTTON, lambda e, i=i, label=label: self._choose(on_choice, i, label))
            row.Add(button, 0, wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(row, 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizer(sizer)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.text.SetInsertionPoint(0)
        self.text.SetFocus()
        self.CentreOnParent()

    def _choose(self, on_choice, index, label):
        self.answered = True
        on_choice(index, label)

    def _on_key(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE and not event.HasAnyModifiers():
            self.Close()
            return
        event.Skip()

    def _on_close(self, event):
        dismissed = not self.answered
        self.Destroy()
        if dismissed:
            self.on_dismiss(self)


class QueueDialog(wx.Dialog):
    """Mensagens que esperam o limite renovar. Enter na lista edita, Delete
    remove, Alt+Seta para cima e para baixo mudam a ordem (os botões também).
    As mudanças valem na hora."""

    SEND_NOW = wx.ID_OK  # Fechar devolve wx.ID_CANCEL

    def __init__(self, parent, queue, when, speaker=None):
        super().__init__(parent, title="Fila de mensagens agendadas", size=(700, 450),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.queue = queue
        self.speaker = speaker
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="Envio previsto: " + when
                                + ". Alt+Seta para cima ou para baixo muda a ordem."), 0, wx.ALL, 5)
        sizer.Add(wx.StaticText(self, label="&Mensagens na fila"), 0, wx.LEFT | wx.TOP, 5)
        self.list = wx.ListBox(self, style=wx.LB_SINGLE)
        sizer.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)
        row = wx.BoxSizer(wx.HORIZONTAL)
        for label, handler in (("&Editar", self.on_edit), ("&Remover", self.on_remove),
                               ("&Subir", lambda e: self.on_move(-1)),
                               ("&Descer", lambda e: self.on_move(1)),
                               ("Enviar a&gora", lambda e: self.EndModal(self.SEND_NOW))):
            button = wx.Button(self, label=label)
            button.Bind(wx.EVT_BUTTON, handler)
            row.Add(button, 0, wx.RIGHT, 5)
        row.Add(wx.Button(self, wx.ID_CANCEL, "&Fechar"), 0)
        sizer.Add(row, 0, wx.ALL | wx.ALIGN_RIGHT, 5)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CANCEL)
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, self.on_edit)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)
        self._fill(0)
        self.list.SetFocus()

    def _fill(self, selection):
        self.list.Set([item.label(n + 1) for n, item in enumerate(self.queue.items)]
                      or ["Fila vazia."])
        if self.queue.items:
            self.list.SetSelection(max(0, min(selection, len(self.queue) - 1)))

    def _selected(self):
        index = self.list.GetSelection()
        return index if self.queue.items and index != wx.NOT_FOUND else None

    def _on_key(self, event):
        key = event.GetKeyCode()
        if (wx.Window.FindFocus() is self.list and event.GetModifiers() == wx.MOD_ALT
                and key in (wx.WXK_UP, wx.WXK_DOWN)):
            self.on_move(-1 if key == wx.WXK_UP else 1)
            return
        if wx.Window.FindFocus() is self.list and not event.HasAnyModifiers():
            if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
                self.on_edit(None)
                return
            if key == wx.WXK_DELETE:
                self.on_remove(None)
                return
        event.Skip()

    def on_edit(self, _):
        index = self._selected()
        if index is None:
            return
        with wx.TextEntryDialog(self, "Texto da mensagem", "Editar mensagem agendada",
                                self.queue.items[index].text,
                                style=wx.TE_MULTILINE | wx.OK | wx.CANCEL) as dialog:
            if dialog.ShowModal() == wx.ID_OK and dialog.GetValue().strip():
                self.queue.edit(index, dialog.GetValue().strip())
        self._fill(index)
        self.list.SetFocus()

    def on_remove(self, _):
        index = self._selected()
        if index is None:
            return
        self.queue.remove(index)
        self._fill(index)
        self.list.SetFocus()

    def on_move(self, delta):
        index = self._selected()
        if index is None:
            return
        target = self.queue.move(index, delta)
        self._fill(target)
        self.list.SetFocus()
        if self.speaker:
            self.speaker.speak(formatting.move_text(index, target, len(self.queue)), interrupt=True)


class ActivityDialog(wx.Dialog):
    """Alt+R: as sessões com atividade. A lista resume cada uma; o campo abaixo
    mostra a pergunta pendente e as últimas ações. Enter vai para a sessão."""

    def __init__(self, parent, entries):
        super().__init__(parent, title="Andamento das sessões", size=(760, 500),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.entries = [s for s, _ in entries]
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Sessões com atividade"), 0, wx.LEFT | wx.TOP, 5)
        self.list = wx.ListBox(self, choices=[session_state.list_label(s, current) for s, current in entries],
                               style=wx.LB_SINGLE)
        sizer.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)
        sizer.Add(wx.StaticText(self, label="&Detalhes"), 0, wx.LEFT | wx.TOP, 5)
        self.text = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY, name="Detalhes")
        sizer.Add(self.text, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)
        row = wx.BoxSizer(wx.HORIZONTAL)
        go = wx.Button(self, label="&Ir para a sessão")
        go.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_OK))
        row.Add(go, 0, wx.RIGHT, 5)
        row.Add(wx.Button(self, wx.ID_CANCEL, "&Fechar"), 0)
        sizer.Add(row, 0, wx.ALL | wx.ALIGN_RIGHT, 5)
        self.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CANCEL)
        self.list.Bind(wx.EVT_LISTBOX, lambda e: self._details())
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self.EndModal(wx.ID_OK))
        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)
        self.list.SetSelection(0)
        self._details()
        self.list.SetFocus()

    def _on_key(self, event):
        if (wx.Window.FindFocus() is self.list and not event.HasAnyModifiers()
                and event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER)):
            self.EndModal(wx.ID_OK)
            return
        event.Skip()

    def chosen(self):
        index = self.list.GetSelection()
        return self.entries[index] if index != wx.NOT_FOUND else None

    def _details(self):
        if self.chosen():
            self.text.SetValue(session_state.details_text(self.chosen()))


class SettingsDialog(wx.Dialog):
    def __init__(self, parent, config, cwd, models):
        super().__init__(parent, title="Configurações")
        self.cwd = cwd
        self.models = list(models)
        sizer = self.sizer = wx.BoxSizer(wx.VERTICAL)

        def check(label, key):
            box = wx.CheckBox(self, label=label)
            box.SetValue(bool(config.get(key)))
            sizer.Add(box, 0, wx.ALL, 5)
            return box

        def choice(label, choices, value):
            text = wx.StaticText(self, label=label)
            sizer.Add(text, 0, wx.LEFT | wx.TOP, 5)
            ctrl = wx.Choice(self, choices=[c[1] for c in choices])
            ctrl.caption = text
            values = [c[0] for c in choices]
            ctrl.SetSelection(values.index(value) if value in values else 0)
            sizer.Add(ctrl, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)
            return ctrl

        self.sound_attention = check("&Som quando o Claude precisar de você", "sound_attention")
        self.sound_done = check("Som quando a resposta &terminar", "sound_done")
        self.sound_list_edge = check("Som no &início ou fim de uma lista", "sound_list_edge")
        self.speak_steps = check("&Falar as etapas pelo leitor de telas (ações, perguntas, pronto)", "speak_steps")
        self.speak_answer = check("&Ler a resposta inteira pelo leitor de telas ao terminar", "speak_answer")
        self.mode = choice("&Modo de permissão", formatting.PERMISSION_MODES, config.get("permission_mode"))
        self.model = choice("M&odelo", self.models, config.get("model"))
        self.refresh = wx.Button(self, label="Atualizar lista de mo&delos")
        self.refresh.Bind(wx.EVT_BUTTON, lambda e: parent.refresh_models(True, done=self.set_models))
        sizer.Add(self.refresh, 0, wx.ALL, 5)
        self.effort = choice("&Esforço", formatting.EFFORTS, config.get("effort"))
        self.navegador = check("Navegador &interno do CCA (o Claude abre os sites sem o Chrome)", "navegador")
        self.chrome = check("Na&vegar pelo Chrome (extensão Claude in Chrome)", "chrome")
        self.compact_mode = choice("&Compactar a conversa", formatting.COMPACT_MODES, config.get("compact_mode"))
        self.reminder = choice("&Quantidade de tokens para compactar",
                               formatting.COMPACT_REMINDERS, config.get("compact_reminder"))
        self.compact_mode.Bind(wx.EVT_CHOICE, lambda e: self._update_reminder())
        self._update_reminder(fit=False)
        self.folder = wx.Button(self, label="")
        self._update_folder()
        self.folder.Bind(wx.EVT_BUTTON, self.on_folder)
        sizer.Add(self.folder, 0, wx.ALL, 5)
        buttons = self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
        self.FindWindowById(wx.ID_OK).SetLabel("Salvar")
        self.FindWindowById(wx.ID_CANCEL).SetLabel("Cancelar")
        sizer.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 5)
        self.SetSizerAndFit(sizer)
        self.sound_attention.SetFocus()

    def _update_reminder(self, fit=True):
        """A caixa das quantidades só aparece em Lembrar e Automático."""
        show = formatting.COMPACT_MODES[self.compact_mode.GetSelection()][0] != "off"
        sizer = self.sizer
        sizer.Show(self.reminder.caption, show)
        sizer.Show(self.reminder, show)
        if fit:
            self.Layout()
            self.Fit()

    def set_models(self, models):
        """Lista nova depois de Atualizar; mantém o modelo escolhido."""
        if not self:
            return
        current = self.models[self.model.GetSelection()][0] if self.model.GetSelection() >= 0 else ""
        self.models = list(models)
        self.model.Set([label for _, label in self.models])
        values = [value for value, _ in self.models]
        self.model.SetSelection(values.index(current) if current in values else 0)

    def _update_folder(self):
        self.folder.SetLabel("&Pasta de trabalho das novas sessões: " + self.cwd)

    def on_folder(self, _):
        with wx.DirDialog(self, "Escolha a pasta de trabalho para novas sessões", self.cwd) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.cwd = dialog.GetPath()
                self._update_folder()

    def values(self):
        return {
            "sound_attention": self.sound_attention.GetValue(),
            "sound_done": self.sound_done.GetValue(),
            "sound_list_edge": self.sound_list_edge.GetValue(),
            "speak_steps": self.speak_steps.GetValue(),
            "speak_answer": self.speak_answer.GetValue(),
            "permission_mode": formatting.PERMISSION_MODES[self.mode.GetSelection()][0],
            "model": self.models[self.model.GetSelection()][0],
            "effort": formatting.EFFORTS[self.effort.GetSelection()][0],
            "navegador": self.navegador.GetValue(),
            "chrome": self.chrome.GetValue(),
            "compact_mode": formatting.COMPACT_MODES[self.compact_mode.GetSelection()][0],
            "compact_reminder": formatting.COMPACT_REMINDERS[self.reminder.GetSelection()][0],
        }


def _of_current(name):
    """Atributo da sessão que está na tela."""
    return property(lambda self: getattr(self.current, name),
                    lambda self, value: setattr(self.current, name, value))


class MainFrame(wx.Frame):
    worker = _of_current("worker")
    session_title = _of_current("session_title")
    session_cwd = _of_current("session_cwd")
    new_group = _of_current("new_group")
    pending_title = _of_current("pending_title")
    state = _of_current("state")
    items = _of_current("items")
    turn_items = _of_current("turn_items")
    item_files = _of_current("item_files")
    turn_files = _of_current("turn_files")
    dirty = _of_current("dirty")
    request = _of_current("request")
    context = _of_current("context")
    context_max = _of_current("context_max")
    skip_auto = _of_current("skip_auto")
    reminded_at = _of_current("reminded_at")
    compacting = _of_current("compacting")

    def __init__(self):
        super().__init__(None, title=formatting.APP_NAME, size=(900, 750))
        self.config = dict(DEFAULTS)
        saved = sessions.load_config()
        self.config.update(saved)
        if "compact_mode" not in saved and saved.get("compact_reminder") == 0:
            self.config["compact_mode"] = "off"   # antes, 0 era "Nunca"
        if not self.config.get("compact_reminder"):
            self.config["compact_reminder"] = DEFAULTS["compact_reminder"]
        self.cwd = self.config.get("cwd") or os.path.expanduser("~")
        self.cli = find_cli()
        self.speaker = feedback.Speaker(self.GetHandle())
        feedback.ensure_sounds()
        self.navegador = navegador.Navegador(
            os.path.join(os.path.dirname(sessions.config_path()), "navegador"),
            ao_pedir_ajuda=self.ajuda_pedida, ao_terminar_ajuda=self.ajuda_terminada)
        # Cada sessão tem o seu Claude Code: a da tela e as que trabalham em segundo plano.
        self.background = []
        self.current = self._make_session(self.cwd)
        self.flush_pending = False
        self.session_entries = []
        self.request_dialog = None
        self.queue = scheduled.Queue()
        self.limit_told = False              # o "Ainda no limite" deste envio já foi falado
        self._update_offered = None          # versão nova já mostrada nesta abertura
        self.limit_tracker = limits.LimitTracker()
        self.limited_until = self.config.get("limit_resets_at") or None
        self.queued_rows = []                # mensagens agendadas mostradas no fim da conversa

        self._build()
        self._update_title()
        self.worker.start_session(None, self.cwd)
        self.refresh_sessions()
        self.check_login()
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.queue_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda e: self.on_queue_timer(), self.queue_timer)
        self.limit_probed = 0                # quando o /usage foi consultado por último, no limite
        self.queue_timer.Start(20000)
        self.update_awake()
        if self.queue.items:
            wx.CallLater(3000, self._announce_queue_at_start)
        # A Anthropic lança modelos novos: confere a lista uma vez por semana.
        # Também confere quando o Claude Code embutido mudou (o abrir.cmd atualiza o
        # claude-agent-sdk todo dia), pois é ele que conhece os modelos novos.
        checked = self.config.get("models_checked") or 0
        sdk = sdk_version()
        if (datetime.datetime.now().timestamp() - checked > 7 * 86400
                or sdk != self.config.get("models_sdk")):
            wx.CallLater(8000, lambda: self and self.refresh_models(False, sdk=sdk))
        # Versão nova no GitHub: confere a cada abertura e, com o app aberto, a cada hora.
        wx.CallLater(5000, lambda: self and self.check_updates(False))

    # ---------- montagem ----------

    def _build(self):
        menubar = wx.MenuBar()
        arquivo = wx.Menu()
        self.id_new = arquivo.Append(wx.ID_ANY, "&Nova sessão\tCtrl+N").GetId()
        self.id_rename = arquivo.Append(wx.ID_ANY, "&Renomear sessão…\tF2").GetId()
        self.id_move = arquivo.Append(wx.ID_ANY, "&Mover sessão para outra pasta…\tCtrl+M").GetId()
        self.id_refresh = arquivo.Append(wx.ID_ANY, "&Atualizar lista de sessões\tF5").GetId()
        self.id_folder = arquivo.Append(wx.ID_ANY, "Escolher &pasta de trabalho…").GetId()
        self.id_stop = arquivo.Append(wx.ID_ANY, "&Interromper resposta").GetId()
        arquivo.AppendSeparator()
        self.id_export = arquivo.Append(wx.ID_ANY, "E&xportar preferências e memórias…").GetId()
        self.id_import = arquivo.Append(wx.ID_ANY, "Importar pre&ferências e memórias…").GetId()
        arquivo.AppendSeparator()
        arquivo.Append(wx.ID_EXIT, "&Sair\tCtrl+Q")
        conta = wx.Menu()
        self.id_login = conta.Append(wx.ID_ANY, "&Entrar na conta Claude…").GetId()
        self.id_status = conta.Append(wx.ID_ANY, "&Verificar conexão").GetId()
        claude = wx.Menu()
        self.mode_items = self._radio_submenu(claude, "Modo de &permissão", formatting.PERMISSION_MODES,
                                              "permission_mode", self.change_mode)
        self.model_menu = wx.Menu()
        claude.AppendSubMenu(self.model_menu, "&Modelo")
        self._fill_model_menu()
        self.effort_items = self._radio_submenu(claude, "&Esforço", formatting.EFFORTS, "effort", self.change_effort)
        claude.AppendSeparator()
        self.speech_item = claude.AppendCheckItem(wx.ID_ANY, "&Fala automática\tAlt+S")
        self.speech_item.Check(bool(self.config.get("speak_steps")))
        self.navegador_item = claude.AppendCheckItem(wx.ID_ANY, "Navegador &interno do CCA")
        self.navegador_item.Check(bool(self.config.get("navegador")))
        self.id_mostrar_nav = claude.Append(wx.ID_ANY, "&Mostrar o navegador interno (para entrar num site)").GetId()
        self.chrome_item = claude.AppendCheckItem(wx.ID_ANY, "Na&vegar pelo Chrome (extensão Claude in Chrome)")
        self.chrome_item.Check(bool(self.config.get("chrome")))
        self.id_compact = claude.Append(wx.ID_ANY, "Com&pactar a conversa…\tCtrl+K").GetId()
        self.id_activity = claude.Append(wx.ID_ANY, "Andamento das sessõe&s\tAlt+R").GetId()
        self.Bind(wx.EVT_MENU, lambda e: self.show_activity(), id=self.id_activity)
        self.id_context = claude.Append(wx.ID_ANY, "&Tamanho da conversa").GetId()
        self.id_usage = claude.Append(wx.ID_ANY, "Consultar &limite de uso\tAlt+L").GetId()
        self.id_queue = claude.Append(wx.ID_ANY, "Fila de mensagens a&gendadas…\tAlt+F").GetId()
        self.id_send_queue = claude.Append(
            wx.ID_ANY, "E&nviar a fila agora (o limite já voltou)\tCtrl+Shift+F").GetId()
        self.Bind(wx.EVT_MENU, lambda e: self.send_queue_now(), id=self.id_send_queue)
        self.id_enqueue = claude.Append(
            wx.ID_ANY, "&Agendar a mensagem escrita para quando o limite renovar (Ctrl+Shift+Enter)").GetId()
        self.id_settings = claude.Append(wx.ID_ANY, "&Configurações…\tCtrl+,").GetId()
        menubar.Append(arquivo, "&Arquivo")
        menubar.Append(claude, "&Claude")
        menubar.Append(conta, "C&onta")
        ajuda = wx.Menu()
        self.id_update = ajuda.Append(wx.ID_ANY, "Verificar &atualizações…").GetId()
        self.id_about = ajuda.Append(wx.ID_ANY, "&Sobre, versão").GetId()
        menubar.Append(ajuda, "A&juda")
        self.SetMenuBar(menubar)
        self.Bind(wx.EVT_MENU, lambda e: self.check_updates(True), id=self.id_update)
        self.Bind(wx.EVT_MENU, lambda e: self.show_about(), id=self.id_about)
        self.Bind(wx.EVT_MENU, lambda e: self.compact(), id=self.id_compact)
        self.Bind(wx.EVT_MENU, lambda e: self.show_context(), id=self.id_context)
        self.Bind(wx.EVT_MENU, lambda e: self.show_usage(), id=self.id_usage)
        self.Bind(wx.EVT_MENU, lambda e: self.open_queue(), id=self.id_queue)
        self.Bind(wx.EVT_MENU, lambda e: self.enqueue(), id=self.id_enqueue)
        self.Bind(wx.EVT_MENU, lambda e: self.open_settings(), id=self.id_settings)
        self.Bind(wx.EVT_MENU, lambda e: self.toggle_speech(), id=self.speech_item.GetId())
        self.Bind(wx.EVT_MENU, lambda e: self.toggle_chrome(), id=self.chrome_item.GetId())
        self.Bind(wx.EVT_MENU, lambda e: self.toggle_navegador(), id=self.navegador_item.GetId())
        self.Bind(wx.EVT_MENU, lambda e: self.mostrar_navegador(), id=self.id_mostrar_nav)

        panel = wx.Panel(self)
        self.panel = panel
        sizer = wx.BoxSizer(wx.VERTICAL)

        def labeled(text, make, proportion=0):
            # O NVDA dá ao controle o nome do texto que vem logo antes dele na
            # ordem real das janelas do Windows, que é a ordem de criação
            # (MoveBeforeInTabOrder do wx não muda isso). Por isso o rótulo é
            # criado primeiro e o campo depois; o SetName reforça o nome.
            sizer.Add(wx.StaticText(panel, label=text), 0, wx.LEFT | wx.TOP, 5)
            ctrl = make()
            ctrl.SetName(text)
            sizer.Add(ctrl, proportion, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)
            return ctrl

        # De cima para baixo: pastas, conversa, mensagem. A ordem de criação
        # também é a do Tab e acompanha a ordem na tela (e Alt+1/2/3).
        self.sess = labeled("Sessões por pasta", lambda: wx.TreeCtrl(
            panel, style=wx.TR_HIDE_ROOT | wx.TR_HAS_BUTTONS | wx.TR_LINES_AT_ROOT | wx.TR_SINGLE), 2)
        self.conv = labeled("Conversa", lambda: wx.ListBox(panel, style=wx.LB_SINGLE), 3)
        self.msg = labeled("Mensagem", lambda: wx.TextCtrl(panel, style=wx.TE_MULTILINE, size=(-1, 70)))
        panel.SetSizer(sizer)
        # Fora da ordem do Tab; o NVDA lê com NVDA+End e o JAWS com Insert+Page Down.
        self.CreateStatusBar()

        self.msg.Bind(wx.EVT_KEY_DOWN, self.on_msg_key)
        # Nas listas o Enter é consumido pela navegação do painel antes do
        # EVT_KEY_DOWN; o EVT_CHAR_HOOK da janela vê a tecla antes disso.
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)
        self.conv.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self.open_message())
        self.conv.Bind(wx.EVT_CONTEXT_MENU, lambda e: self.message_menu())
        self.sess.Bind(wx.EVT_TREE_ITEM_ACTIVATED, lambda e: self.open_session())
        self.sess.Bind(wx.EVT_TREE_ITEM_MENU, lambda e: self.tree_menu())
        self.sess.Bind(wx.EVT_TREE_ITEM_EXPANDED, lambda e: self._remember_expanded())
        self.sess.Bind(wx.EVT_TREE_ITEM_COLLAPSED, lambda e: self._remember_expanded())

        shortcuts = (("1", self.sess.SetFocus), ("2", self.conv.SetFocus), ("3", self.msg.SetFocus),
                     ("P", self.reopen_request), ("T", self.choose_folder))
        entries = []
        for key, action in shortcuts:
            ident = wx.NewIdRef()
            entries.append(wx.AcceleratorEntry(wx.ACCEL_ALT, ord(key), ident))
            self.Bind(wx.EVT_MENU, lambda e, a=action: a(), id=ident)
        self.id_escape = wx.NewIdRef()
        entries.append(wx.AcceleratorEntry(wx.ACCEL_NORMAL, wx.WXK_ESCAPE, self.id_escape))
        self.SetAcceleratorTable(wx.AcceleratorTable(entries))

        self.Bind(wx.EVT_MENU, lambda e: self.new_session(), id=self.id_new)
        self.Bind(wx.EVT_MENU, lambda e: self.rename_selected(), id=self.id_rename)
        self.Bind(wx.EVT_MENU, lambda e: self.move_session(), id=self.id_move)
        self.Bind(wx.EVT_MENU, lambda e: self.refresh_sessions(), id=self.id_refresh)
        self.Bind(wx.EVT_MENU, lambda e: self.choose_folder(), id=self.id_folder)
        self.Bind(wx.EVT_MENU, lambda e: self.stop(), id=self.id_stop)
        self.Bind(wx.EVT_MENU, lambda e: self.export_memories(), id=self.id_export)
        self.Bind(wx.EVT_MENU, lambda e: self.import_memories(), id=self.id_import)
        self.Bind(wx.EVT_MENU, lambda e: self.stop(), id=self.id_escape)
        self.Bind(wx.EVT_MENU, lambda e: self.Close(), id=wx.ID_EXIT)
        self.Bind(wx.EVT_MENU, lambda e: self.login(), id=self.id_login)
        self.Bind(wx.EVT_MENU, lambda e: self.check_login(), id=self.id_status)
        self.msg.SetFocus()

    def _radio_submenu(self, menu, label, choices, key, handler):
        sub = wx.Menu()
        items = {}
        for value, text in choices:
            item = sub.AppendRadioItem(wx.ID_ANY, text)
            items[value] = item
            self.Bind(wx.EVT_MENU, lambda e, v=value: handler(v), id=item.GetId())
        current = self.config.get(key, "")
        if current in items:
            items[current].Check()
        menu.AppendSubMenu(sub, label)
        return items

    # ---------- modelos ----------

    def model_choices(self):
        """Modelos da última atualização, ou a lista embutida se nunca atualizou.
        O modelo escolhido sempre aparece, mesmo que tenha saído da lista."""
        saved = self.config.get("models")
        choices = formatting.model_choices(saved) if saved else list(formatting.MODELS)
        current = self.config.get("model", "")
        if current not in [value for value, _ in choices]:
            choices.append((current, current))
        return choices

    def _fill_model_menu(self):
        menu = self.model_menu
        for item in list(menu.GetMenuItems()):
            menu.Delete(item)
        self.model_items = {}
        for value, text in self.model_choices():
            item = menu.AppendRadioItem(wx.ID_ANY, text.replace("&", "&&"))
            self.model_items[value] = item
            self.Bind(wx.EVT_MENU, lambda e, v=value: self.change_model(v), id=item.GetId())
        current = self.config.get("model", "")
        if current in self.model_items:
            self.model_items[current].Check()
        menu.AppendSeparator()
        refresh = menu.Append(wx.ID_ANY, "&Atualizar lista de modelos")
        self.Bind(wx.EVT_MENU, lambda e: self.refresh_models(True), id=refresh.GetId())

    def refresh_models(self, announce, done=None, sdk=None):
        """Pergunta ao Claude Code quais modelos a conta tem. Sem `announce`
        (a checagem semanal ao abrir), só fala se aparecer modelo novo."""
        if not self.cli:
            if announce:
                self.set_status("Não encontrei o Claude Code.")
            return
        if announce:
            self.announce("Atualizando lista de modelos…")

        def work():
            try:
                models, error = fetch_models(self.cli, os.path.dirname(os.path.abspath(__file__))), None
            except Exception as exc:
                models, error = [], str(exc)
            wx.CallAfter(self._models_ready, models, error, announce, done, sdk or sdk_version())

        threading.Thread(target=work, daemon=True).start()

    def _models_ready(self, models, error, announce, done, sdk=""):
        if not self:
            return
        if error or not models:
            self.write_log("ERRO lista de modelos: " + (error or "vazia"))
            if announce:
                self.set_status("Não consegui atualizar a lista de modelos: " + (error or "lista vazia"))
            return
        old = {m[0] for m in self.config.get("models") or []}
        self.config["models"] = [list(m) for m in models]
        self.config["models_checked"] = datetime.datetime.now().timestamp()
        self.config["models_sdk"] = sdk
        self.save_config()
        self._fill_model_menu()
        labels = dict(formatting.model_choices(models))
        new = [labels[m[0]] for m in models if old and m[0] not in old]
        text = f"Lista de modelos atualizada: {len(models)} opções."
        if new:
            text += " Novos: " + ", ".join(new) + "."
        if announce or new:
            self.announce(text)
        if done:
            done(self.model_choices())

    # ---------- configurações ----------

    def save_config(self):
        self.config["cwd"] = self.cwd
        sessions.save_config(self.config)

    def announce(self, text):
        """Status, e fala pelo NVDA quando a opção estiver ligada."""
        self.set_status(text)
        if self.config.get("speak_steps"):
            self.speaker.speak(text)

    def say(self, text):
        """Resposta direta a uma ação da pessoa (recusa, erro, conclusão): vai
        para o status e é falada sempre, mesmo com a fala automática desligada.
        A barra de status sozinha o leitor de tela não lê."""
        self.set_status(text)
        self.speaker.speak(text, interrupt=True)

    def change_mode(self, mode, announce=True):
        self.config["permission_mode"] = mode
        self.mode_items[mode].Check()
        self.save_config()
        for session in self.sessions_open():
            session.worker.set_permission_mode(mode)
        if announce:
            self.announce("Modo de permissão: " + formatting.choice_label(formatting.PERMISSION_MODES, mode))

    def change_model(self, model, announce=True):
        self.config["model"] = model
        if model in self.model_items:
            self.model_items[model].Check()
        self.save_config()
        for session in self.sessions_open():
            session.worker.set_model(model)
        if announce:
            text = "Modelo: " + formatting.choice_label(self.model_choices(), model)
            if self.items:
                # O cache do contexto é por modelo: a conversa toda é gravada de novo.
                text += (". Nesta conversa, a próxima mensagem gasta mais: o contexto inteiro é"
                         " enviado de novo para o modelo novo.")
            self.announce(text)

    def change_effort(self, effort, announce=True):
        self.config["effort"] = effort
        self.effort_items[effort].Check()
        self.save_config()
        for session in self.sessions_open():
            session.worker.set_effort(effort)
        if announce:
            self.announce("Esforço: " + formatting.choice_label(formatting.EFFORTS, effort)
                          + ". Vale a partir da próxima mensagem.")

    def toggle_navegador(self):
        self.set_navegador(not self.config.get("navegador"))

    def set_navegador(self, on, announce=True):
        self.config["navegador"] = bool(on)
        self.navegador_item.Check(bool(on))
        self.save_config()
        for session in self.sessions_open():
            session.worker.set_navegador(on)
        if announce:
            self.announce(
                "Navegador interno ligado. O Claude abre os sites nele, sem precisar do Chrome. Vale a"
                " partir da próxima mensagem; ele só mostra a janela quando precisar da sua ajuda."
                if on else "Navegador interno desligado. Vale a partir da próxima mensagem.")

    def mostrar_navegador(self):
        try:
            self.navegador.mostrar_janela()
        except Exception as exc:
            self.announce(f"Não consegui abrir o navegador interno: {exc}")
            return
        self.announce("Navegador interno aberto. Para voltar ao CCA, feche a janela do navegador.")

    def ajuda_pedida(self, motivo, dono):
        """O Claude precisa de você no navegador: avisa antes de a janela tomar o foco.
        Devolve False se for outra sessão, para a janela esperar você ir até ela."""
        if self.config.get("sound_attention"):
            feedback.play("atencao")
        session = next((s for s in self.sessions_open() if s.worker is dono), None)
        if session is not None and session is not self.current:
            session.help_reason = motivo
            texto = f"Sessão {session.session_title} precisa de você no navegador: {motivo}. Alt+P leva até ela."
            self.set_status(texto)
            self.speaker.speak(texto, interrupt=True)
            return False
        texto = ("O Claude precisa da sua ajuda no navegador: " + motivo
                 + ". A janela vai abrir. Quando terminar, aperte Control Enter ou ative Pronto, continuar.")
        self.set_status(texto)
        self.speaker.speak(texto, interrupt=True)
        return True

    def ajuda_terminada(self, resultado):
        for session in self.sessions_open():
            session.help_reason = None
        self.set_status("Navegador: " + ("pronto, continuando." if resultado == "pronto" else "cancelado."))
        self.Raise()
        self.msg.SetFocus()

    def toggle_chrome(self):
        self.set_chrome(not self.config.get("chrome"))

    def set_chrome(self, on, announce=True):
        self.config["chrome"] = bool(on)
        self.chrome_item.Check(bool(on))
        self.save_config()
        for session in self.sessions_open():
            session.worker.set_chrome(on)
        if announce:
            self.announce(
                "Navegação pelo Chrome ligada. Deixe o Chrome aberto, com a extensão Claude in Chrome"
                " entrada na sua conta. Vale a partir da próxima mensagem; cada ação no Chrome pede"
                " a sua confirmação." if on else
                "Navegação pelo Chrome desligada. Vale a partir da próxima mensagem.")

    def toggle_speech(self):
        on = not self.config.get("speak_steps")
        self.config["speak_steps"] = on
        self.speech_item.Check(on)
        self.save_config()
        text = "Fala automática ligada." if on else "Fala automática desligada."
        self.set_status(text)
        self.speaker.speak(text, interrupt=True)  # fala mesmo ao desligar

    def open_settings(self):
        with SettingsDialog(self, self.config, self.cwd, self.model_choices()) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            values = dialog.values()
            new_cwd = dialog.cwd
        old = dict(self.config)
        self.config.update(values)
        if new_cwd != self.cwd:
            self.cwd = new_cwd
        self.save_config()
        self.speech_item.Check(bool(self.config.get("speak_steps")))
        if values["permission_mode"] != old.get("permission_mode"):
            self.change_mode(values["permission_mode"], announce=False)
        if values["model"] != old.get("model"):
            self.change_model(values["model"], announce=False)
        if values["effort"] != old.get("effort"):
            self.change_effort(values["effort"], announce=False)
        if values["navegador"] != bool(old.get("navegador")):
            self.set_navegador(values["navegador"], announce=False)
        if values["chrome"] != bool(old.get("chrome")):
            self.set_chrome(values["chrome"], announce=False)
        self.announce("Configurações salvas.")

    def show_usage(self):
        if not self.cli:
            self.set_status("Não encontrei o Claude Code.")
            return
        self.announce("Consultando limite de uso…")
        self._run_usage(self._usage_ready)

    def _run_usage(self, then):
        """Roda o /usage do Claude Code numa thread (não cria sessão nem gasta
        uso) e entrega o texto a `then` na thread da janela."""
        def work():
            try:
                result = subprocess.run(
                    [self.cli, "-p", "/usage", "--no-session-persistence"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
                    cwd=os.path.dirname(os.path.abspath(__file__)),
                    creationflags=subprocess.CREATE_NO_WINDOW)
                text = result.stdout.strip() or result.stderr.strip()
            except Exception as exc:
                text = f"Não consegui consultar o limite: {exc}"
            wx.CallAfter(lambda: self and then(text))

        threading.Thread(target=work, daemon=True).start()

    def _usage_ready(self, text):
        if not self:
            return
        if self.limited() and formatting.usage_exhausted(text) is False:
            self.release_limit("O limite já renovou.")
        summary = formatting.usage_summary(text)
        if summary:
            self.set_status(" ".join(summary))  # a janela abaixo já é lida pelo NVDA
            full = "\n".join(summary) + "\n\nDetalhes do Claude Code (em inglês):\n\n" + text
        else:
            self.set_status("Limite de uso: veja os detalhes.")
            full = text
        with MessageDialog(self, "Limite de uso", full) as dialog:
            dialog.ShowModal()

    # ---------- título e status ----------

    def _update_title(self):
        self.SetTitle(formatting.window_title(self.state, self.session_title))

    def set_state(self, state):
        self._set_state(self.current, state)

    def _set_state(self, session, state):
        session.state = state
        if session is self.current:
            self._update_title()
            self.set_status(state)

    def set_status(self, text):
        self.SetStatusText(text)

    # ---------- sessões abertas ao mesmo tempo ----------

    def _make_session(self, cwd, title=NEW_SESSION_TITLE, group=None):
        session = Session(cwd, title, group)
        session.worker = AgentWorker(lambda name, **data: self._post(session, name, **data), cli_path=self.cli,
                                     navegador=self.navegador,
                                     navegador_ligado=bool(self.config.get("navegador")),
                                     permission_mode=self.config["permission_mode"],
                                     model=self.config["model"], effort=self.config["effort"],
                                     chrome=bool(self.config.get("chrome")))
        return session

    def sessions_open(self):
        return [self.current] + self.background

    def other_session(self, session_id):
        return next((s for s in self.background if session_id and s.worker.session_id == session_id), None)

    def _discard(self, session):
        """Encerra o Claude Code da sessão; o que ela ainda mandar é ignorado."""
        session.discarded = True
        if session.queued is not None:
            session.queued = None            # continua na fila e sai de novo
        self.navegador.liberar(session.worker)
        session.worker.shutdown()
        if session in self.background:
            self.background.remove(session)

    def _leave_current(self):
        """Antes de mostrar outra sessão: a que está trabalhando continua em
        segundo plano; a parada é encerrada (o histórico está gravado)."""
        session = self.current
        self.close_request_dialog()
        if not session.busy:
            self._discard(session)
            return
        self.background.append(session)
        sid = session.worker.session_id
        if sid and not any(e.session_id == sid for e in self.session_entries):
            self.refresh_sessions()  # sessão nova: entra na árvore já enquanto trabalha

    def _show(self, session):
        """Põe a sessão na tela, sem mexer no que ela está fazendo."""
        if session in self.background:
            self.background.remove(session)
        self.current = session
        session.dirty.clear()
        self.conv.Set([self._item_label(n) for n in range(len(self.items))])
        self.queued_rows = []
        self.refresh_queued_rows()
        self._update_title()
        self.set_status(self.state)

    def switch_to(self, session):
        """Vai para uma sessão que está aberta e diz o que ela está fazendo."""
        if session is not self.current:
            self._leave_current()
            self._show(session)
        if self.items:
            self.conv.SetSelection(len(self.items) - 1)
            self.conv.SetFocus()
        else:
            self.msg.SetFocus()
        self.set_status(session_state.activity_text(session))
        if session.request is not None:
            self.open_request_dialog()  # o leitor de tela lê a janela da pergunta
            return
        if session.help_reason is not None:
            session.help_reason = None
            self.mostrar_navegador()
            return
        # Depois de o leitor de tela falar o item que recebeu o foco.
        wx.CallLater(700, self._speak_activity, session)

    def _speak_activity(self, session):
        if self and session is self.current:
            self.speaker.speak(session_state.activity_text(session))

    def go_to(self, session):
        sid = session.worker.session_id
        if session is not self.current and not session.busy and sid:
            self.resume_session(sid, session.session_cwd, session.session_title)
        else:
            self.switch_to(session)

    def show_activity(self):
        entries = [(s, s is self.current) for s in self.sessions_open() if s is not self.current or s.busy]
        if not entries:
            self.say("Nenhuma sessão com atividade em andamento.")
            return
        with ActivityDialog(self, entries) as dialog:
            chosen = dialog.chosen() if dialog.ShowModal() == wx.ID_OK else None
        if chosen is not None and not chosen.discarded:
            self.go_to(chosen)

    def _release(self, session):
        """Sessão em segundo plano que terminou: fecha o processo para liberar memória."""
        if self and not session.discarded and session is not self.current and not session.busy:
            session.worker.release()

    def _warn_same_folder(self, session):
        key = subjects.folder_key(session.session_cwd)
        other = next((s for s in self.sessions_open() if s is not session and s.working
                      and subjects.folder_key(s.session_cwd) == key), None)
        if other:
            self.say(f"Atenção: a sessão {other.session_title} também está trabalhando nesta pasta. "
                     "Uma pode alterar os arquivos da outra.")

    # ---------- eventos do worker (chegam de outra thread) ----------

    def _post(self, session, name, **data):
        wx.CallAfter(self._dispatch, session, name, data)

    def _dispatch(self, session, name, data):
        if not self or session.discarded:
            return
        handler = getattr(self, "ev_" + name, None)
        if handler:
            handler(session, **data)

    def ev_status(self, session, text):
        if session is self.current:
            self.set_status(text)

    def ev_busy(self, session, state, step=False):
        session.begin()
        if step:
            session.actions.append(state)
        if session.compacting and state == "Respondendo":
            state = "Compactando a conversa"
        self._set_state(session, state)
        if session is not self.current:
            return  # em segundo plano não fala cada etapa
        # A pergunta tem fala própria. Cada ação de ferramenta (step) é falada,
        # mesmo repetida; os outros estados só quando mudam.
        if (self.config.get("speak_steps") and (step or state != session.last_spoken_state)
                and state != "Aguardando sua resposta"):
            session.last_spoken_state = state
            self.speaker.speak(state)

    def ev_error(self, session, text):
        self.write_log("ERRO " + text)
        if session is not self.current:
            text = f"Sessão {session.session_title}: {text}"
        self.set_status(text)
        if self.config.get("sound_done"):
            feedback.play("erro")
        if self.config.get("speak_steps"):
            self.speaker.speak(text)

    def ev_context(self, session, session_id, tokens, max_tokens, percentage):
        if session_id != session.worker.session_id:
            return
        session.context = (tokens, percentage)
        session.context_max = max_tokens
        if session is not self.current:
            return
        threshold = self.compact_threshold()
        if tokens < threshold:
            self.reminded_at = 0  # compactou ou é outra conversa: o próximo aviso volta a valer
            self.skip_auto = False
        if self.config.get("compact_mode") == "auto":
            if threshold and tokens >= threshold:
                wx.CallLater(1500, self.auto_compact)
            return
        if formatting.should_remind_compact(tokens, threshold, self.reminded_at):
            self.reminded_at = tokens
            text = (formatting.context_text(tokens, percentage) + ". Cada mensagem relê tudo isso:"
                    " Ctrl+K compacta a conversa e deixa as próximas mais baratas.")
            self.set_status(text)
            self.write_log(text)
            # Fala mesmo com a fala automática desligada; quem não quer, escolhe Nunca em Configurações.
            self.speaker.speak(text)

    def compact_threshold(self):
        """Tokens a partir dos quais lembrar ou compactar; 0 se desativado."""
        if self.config.get("compact_mode") == "off":
            return 0
        return self.config.get("compact_reminder") or 0

    def auto_compact(self):
        """Modo Automático: compacta sozinho quando a conversa passa do limite
        e o Claude está parado. Uma vez por estouro, para não repetir em laço."""
        if not self or self.config.get("compact_mode") != "auto" or self.skip_auto:
            return
        threshold = self.compact_threshold()
        if not self.context or not threshold or self.context[0] < threshold:
            return
        if (self.worker.session_id is None or self.state not in ("Pronto", "Erro")
                or self.request is not None or self.compacting):
            return
        self.skip_auto = True
        self.announce(formatting.context_text(*self.context) + ". Compactando a conversa automaticamente.")
        self.compacting = True
        self.current.begin()
        self.set_state("Compactando a conversa")
        self.worker.send("/compact")

    def show_context(self):
        """Janela somente leitura, como a do limite de uso: o NVDA lê o texto
        ao abrir, sem depender da fala automática."""
        if self.context:
            tokens, percentage = self.context
            text = formatting.context_details(tokens, self.context_max, percentage,
                                              self.compact_threshold(),
                                              self.config.get("compact_mode") == "auto")
            self.set_status(formatting.context_text(tokens, percentage) + ".")
        else:
            text = ("O tamanho ainda não foi medido. Ele é medido ao fim de cada resposta do Claude: "
                    "envie uma mensagem nesta sessão e abra esta janela de novo.")
            self.set_status("Tamanho da conversa: ainda não medido.")
        with MessageDialog(self, "Tamanho da conversa", text, label="Tamanho da conversa") as dialog:
            dialog.ShowModal()

    def ev_rate_limit(self, session, status, utilization=None, resets_at=None, kind=None):
        """O Claude Code informa cada janela (5 horas, semanal...) em eventos
        separados. Todas entram no rastreador, e só a mais próxima do fim gera
        aviso."""
        self.limit_tracker.update(kind, status, utilization, resets_at)
        if self.limit_tracker.is_rejected():
            self.set_limit(self.limit_tracker.rejected_until() or self.limited_until)
        elif status == "allowed" and self.limited_until:
            self.set_limit(None)
        text = self.limit_tracker.message()
        if text:
            self.write_log(text)
            self.announce(text)

    def ev_log(self, session, text):
        self.write_log(text)

    def ev_session(self, session, session_id):
        # O título é buscado quando o turno termina. Mensagens agendadas na
        # sessão nova, antes de ela ter id, passam a apontar para ela.
        self.queue.bind_session(session.new_group, session_id)
        if session is self.current:
            self.refresh_queued_rows()

    def ev_tool_file(self, session, turn, path):
        files = session.turn_files.setdefault(turn, [])
        if path not in files:
            files.append(path)
        index = session.turn_items.get(turn)
        if index is not None:
            session.item_files[index] = files
            if session is self.current:
                self._refresh_item(index)

    def _refresh_item(self, index):
        self.dirty.add(index)
        if not self.flush_pending:
            self.flush_pending = True
            wx.CallLater(800, self.flush)

    def _links(self, index):
        role, text = self.items[index]
        return links.find_links(text, self.session_cwd, self.item_files.get(index, ()))

    def _item_label(self, index):
        role, text = self.items[index]
        return formatting.item_label(role, index + 1, text, links.summary(self._links(index)))

    def ev_assistant_text(self, session, turn, text):
        session.new_answer = True
        index = session.turn_items.get(turn)
        if index is None:
            session.items.append(["assistant", text])
            index = len(session.items) - 1
            session.turn_items[turn] = index
            if turn in session.turn_files:
                session.item_files[index] = session.turn_files[turn]
            if session is self.current:
                self.conv.Insert(self._item_label(index), index)
        else:
            session.items[index][1] = text
            if session is self.current:
                self._refresh_item(index)

    def flush(self):
        self.flush_pending = False
        for index in sorted(self.dirty):
            role, text = self.items[index]
            self.conv.SetString(index, self._item_label(index))
        self.dirty.clear()

    def ev_done(self, session, state, session_id, error, cost=None):
        here = session is self.current
        if here:
            self.flush()
        session.last_spoken_state = None
        session.end(error)
        session.help_reason = None
        self.navegador.liberar(session.worker)
        if error:
            self.write_log("ERRO " + error)
            sound = "erro"
            self._set_state(session, "Erro")
            spoken = "Erro: " + error
        else:
            sound = "pronto"
            self._set_state(session, state)
            spoken = state
        if not here:
            name = session.session_title
            spoken = f"Sessão {name} deu erro: {error}" if error else f"Sessão {name} terminou."
            self.set_status(spoken)
        else:
            if error:
                self.set_status(spoken)
            # Só a resposta que acabou de chegar: a compactação e os comandos sem
            # resposta terminam com a anterior ainda no fim da lista.
            elif (self.config.get("speak_answer") and session.new_answer and not session.compacting
                    and session.items and session.items[-1][0] == "assistant"):
                spoken += ". " + markup.announce(session.items[-1][1])
        session.new_answer = False
        if self.config.get("sound_done"):
            feedback.play(sound)
        if self.config.get("speak_steps") or self.config.get("speak_answer"):
            self.speaker.speak(spoken)
        if session_id and session.pending_title:
            # Só agora o arquivo da sessão existe para receber o nome.
            title, session.pending_title = session.pending_title, None
            self._apply_rename(session_id, session.session_cwd, title, announce=False)
        elif session_id:
            threading.Thread(target=self._fetch_title, args=(session, session_id), daemon=True).start()
        if session_id and not error:
            self._drop_rewind(session_id)  # a próxima mensagem já gravou o novo ramo
        if session_id and not any(e.session_id == session_id for e in self.session_entries):
            wx.CallLater(1500, self.refresh_sessions)  # sessão nova entra na árvore
        if error and "limit" in error.lower() and not self.limited():
            ts = formatting.reset_timestamp(error, datetime.datetime.now().timestamp())
            if ts:
                self.set_limit(ts)
        if session.compacting:
            session.compacting = False
            if not error and here:
                self.announce("Conversa compactada. O Claude segue com um resumo do que foi feito até aqui.")
        self._scheduled_done(session, error)
        if not here:
            wx.CallLater(5000, self._release, session)  # dá tempo de medir a conversa
        elif self.config.get("compact_mode") == "auto":
            wx.CallLater(2000, self.auto_compact)

    def _fetch_title(self, session, session_id):
        title = sessions.fetch_title(session_id)
        if title:
            wx.CallAfter(self._set_title, session, session_id, title)

    def _set_title(self, session, session_id, title):
        if self and not session.discarded and session.worker.session_id == session_id:
            session.session_title = title
            if session is self.current:
                self._update_title()

    def ev_request(self, session, request):
        session.begin()
        session.request = request
        self._set_state(session, "Aguardando sua resposta")
        active = self.IsActive()
        if self.config.get("sound_attention"):
            feedback.play("atencao")
        if session is not self.current:
            # Não abre a janela sozinha, para não tirar o foco do que você está fazendo.
            text = f"Sessão {session.session_title} precisa de você. Alt+P leva até ela."
            self.set_status(text)
            if self.config.get("speak_steps"):
                self.speaker.speak(text, interrupt=True)
        else:
            self.open_request_dialog()
            # Com a janela aberta em primeiro plano, o NVDA já lê a pergunta; falar
            # junto atropelaria. Com o app em segundo plano o Windows pode não dar o
            # foco à janela, então a fala continua.
            if self.config.get("speak_steps") and not active:
                self.speaker.speak("Pergunta do Claude, Alt+P. " + request.text[:400]
                                   + ". Opções: " + ", ".join(request.options), interrupt=True)
        if not active:
            self.RequestUserAttention()

    def ev_request_closed(self, session):
        session.request = None
        if session is not self.current:
            return
        had_focus = self.request_dialog is not None
        self.close_request_dialog()
        if had_focus:
            wx.CallAfter(self.msg.SetFocus)

    def reopen_request(self):
        """Alt+P: volta à pergunta pendente, se a janela foi fechada com Escape,
        ou vai para a sessão em segundo plano que está esperando você."""
        if self.request is not None:
            self.open_request_dialog()
            return
        waiting = next((s for s in self.sessions_open() if s.waiting_you), None)
        if waiting is None:
            self.announce("Nenhuma pergunta do Claude no momento.")
            return
        self.switch_to(waiting)

    def open_request_dialog(self):
        if self.request is None:
            return
        self.close_request_dialog()
        self.request_dialog = RequestDialog(self, self.request, self.on_option,
                                            self._request_dialog_dismissed)
        self.request_dialog.Show()

    def close_request_dialog(self):
        dialog, self.request_dialog = self.request_dialog, None
        if dialog:
            dialog.answered = True  # fechada por nós: não é um Escape
            dialog.Destroy()

    def _request_dialog_dismissed(self, dialog):
        if self.request_dialog is dialog:
            self.request_dialog = None
        if self.request is not None:
            self.set_status("Janela fechada sem responder. Alt+P reabre a pergunta; o que você "
                            "escrever na caixa de mensagem responde a ela.")
            wx.CallAfter(self.msg.SetFocus)

    def on_option(self, index, label):
        # O foco vai depois que a janela de pergunta some, senão o Windows o
        # devolve ao último controle ativo da janela principal.
        self.close_request_dialog()
        wx.CallAfter(self.msg.SetFocus)
        if label == OTHER:
            self.set_status("Digite sua resposta na caixa de mensagem e pressione Enter.")
            return
        self.worker.answer(Answer(index=index))

    # ---------- caixa de mensagem ----------

    def on_msg_key(self, event):
        key = event.GetKeyCode()
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            if event.ControlDown() and event.ShiftDown():
                self.enqueue()
            elif event.ControlDown():
                self.msg.WriteText("\n")
            elif not event.HasAnyModifiers():
                self.send()
            else:
                event.Skip()
            return
        if key == ord("V") and event.ControlDown() and not event.AltDown():
            if self.paste_files():
                return
        event.Skip()

    def paste_files(self):
        paths = []
        if wx.TheClipboard.Open():
            try:
                if wx.TheClipboard.IsSupported(wx.DataFormat(wx.DF_FILENAME)):
                    data = wx.FileDataObject()
                    if wx.TheClipboard.GetData(data):
                        paths = data.GetFilenames()
            finally:
                wx.TheClipboard.Close()
        if not paths:
            return False
        self.msg.WriteText(formatting.file_refs(paths) + " ")
        self.set_status(f"{len(paths)} arquivo(s) inserido(s) como referência.")
        return True

    def send(self):
        text = self.msg.GetValue().strip()
        if not text:
            return
        if self.request is not None:
            self.msg.SetValue("")
            self.worker.answer(Answer(text=text))
            self.set_status("Resposta enviada.")
            return
        if self.limited():
            self.enqueue()
            return
        self.msg.SetValue("")
        self.send_text(text)

    def send_text(self, text, session=None):
        session = session or self.current
        session.items.append(["user", text])
        if session is self.current:
            self.conv.Insert(self._item_label(len(self.items) - 1), len(self.items) - 1)
            self.refresh_queued_rows()
        if session.session_title == NEW_SESSION_TITLE and len(session.items) == 1:
            session.session_title = formatting.one_line(text)[:60]
        self._warn_same_folder(session)
        session.begin()
        self._set_state(session, "Respondendo")
        session.worker.send(text)

    def compact(self):
        """Ctrl+K: o /compact do Claude Code. Troca a conversa por um resumo,
        e as próximas mensagens ficam bem mais baratas numa sessão longa."""
        if self.worker.session_id is None:
            self.set_status("Ainda não há conversa para compactar.")
            return
        if self.state not in ("Pronto", "Erro") or self.request is not None:
            self.set_status("Espere a resposta terminar. Escape interrompe.")
            return
        size = formatting.context_text(*self.context) + ". " if self.context else ""
        with wx.TextEntryDialog(
                self, size + "Instruções para o resumo, opcional. Por exemplo: guarde as decisões sobre a fila. "
                "Deixe em branco para o resumo padrão.", "Compactar a conversa") as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            instructions = formatting.one_line(dialog.GetValue())
        self.compacting = True
        self.current.begin()
        self.set_state("Compactando a conversa")
        self.worker.send(("/compact " + instructions).strip())

    def stop(self):
        if self.state != "Pronto":
            self.worker.interrupt()
            self.set_status("Interrompendo…")

    # ---------- conversa ----------

    def on_char_hook(self, event):
        key = event.GetKeyCode()
        focused = wx.Window.FindFocus()
        enter = key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and not event.HasAnyModifiers()
        if focused is self.sess:
            if enter:
                self.open_session()
                return
        if focused is self.conv:
            if enter:
                self.open_message()
                return
            if key == ord("C") and event.GetModifiers() == wx.MOD_CONTROL:
                self.copy_message()
                return
            if key == wx.WXK_DELETE and not event.HasAnyModifiers():
                self.remove_message()
                return
            if key == ord("L") and event.GetModifiers() == wx.MOD_CONTROL:
                self.show_links()
                return
            if key in (wx.WXK_UP, wx.WXK_DOWN) and event.GetModifiers() == wx.MOD_ALT:
                self.move_queued(-1 if key == wx.WXK_UP else 1)
                return
        event.Skip()

    def _row_links(self, row):
        kind, value = row
        return self._links(value) if kind == "item" else links.find_links(value.text, value.cwd)

    def show_links(self):
        row = self._selected_row()
        if not row:
            return
        found = self._row_links(row)
        if not found:
            self.set_status("Esta mensagem não tem links nem arquivos.")
            return
        LinksDialog.show(self, found)

    def _selected_row(self):
        """("item", índice) para mensagem da conversa, ("queued", item) para
        mensagem agendada, ou None."""
        index = self.conv.GetSelection()
        if index == wx.NOT_FOUND:
            return None
        if index < len(self.items):
            return "item", index
        queued = index - len(self.items)
        if queued < len(self.queued_rows):
            return "queued", self.queued_rows[queued]
        return None

    def _row_text(self, row):
        kind, value = row
        return self.items[value][1] if kind == "item" else value.text

    def copy_message(self):
        row = self._selected_row()
        if row and wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(self._row_text(row)))
            wx.TheClipboard.Close()
            self.set_status("Mensagem copiada.")

    def open_message(self):
        row = self._selected_row()
        if not row:
            return
        kind, value = row
        if kind == "queued":
            title = "Você, mensagem agendada"
        else:
            title = ("Você" if self.items[value][0] == "user" else "Claude") + f", mensagem {value + 1}"
        with MessageDialog(self, title, markup.announce(self._row_text(row)), self._row_links(row)) as dialog:
            dialog.ShowModal()

    def load_items(self, items, files=None):
        self.items = [list(i) for i in items]
        self.item_files = {i: f for i, f in (files or {}).items() if i < len(self.items)}
        self.turn_items = {}
        self.turn_files = {}
        self.dirty.clear()
        self.conv.Set([self._item_label(n) for n in range(len(self.items))])
        self.queued_rows = []
        self.refresh_queued_rows()

    def refresh_queued_rows(self):
        """As mensagens agendadas desta sessão aparecem no fim da conversa.

        Só mexe na lista se algo mudou: marcar de novo o item já marcado faz o
        leitor de telas lê-lo, mesmo com o foco na caixa de mensagem."""
        selection = self.conv.GetSelection()
        sid = self.worker.session_id
        self.queued_rows = [
            q for q in self.queue.items if not self._sending(q) and (
                (sid and q.session_id == sid) or (not sid and q.session_id is None and q.group == self.new_group))]
        when = self._queue_when()
        labels = [formatting.queued_label(when, q.text) for q in self.queued_rows]
        start = len(self.items)
        if [self.conv.GetString(n) for n in range(start, self.conv.GetCount())] != labels:
            while self.conv.GetCount() > start:
                self.conv.Delete(start)
            for label in labels:
                self.conv.Append(label)
        if selection != wx.NOT_FOUND and self.conv.GetCount():
            wanted = min(selection, self.conv.GetCount() - 1)
            if self.conv.GetSelection() != wanted:
                self.conv.SetSelection(wanted)

    # ---------- menu de contexto das mensagens ----------

    def message_menu(self):
        """Tecla de aplicativos, Shift+F10 ou clique direito na conversa."""
        row = self._selected_row()
        if not row:
            return
        kind, value = row
        actions = [("&Ler mensagem\tEnter", self.open_message), ("&Copiar\tCtrl+C", self.copy_message)]
        found = self._row_links(row)
        if found:
            actions.append((f"Lin&ks e arquivos: {links.summary(found)}…\tCtrl+L", self.show_links))
        if kind == "queued":
            actions += [("&Editar mensagem agendada…", self.edit_message),
                        ("&Subir na fila (Alt+Seta para cima)", lambda: self.move_queued(-1)),
                        ("&Descer na fila (Alt+Seta para baixo)", lambda: self.move_queued(1)),
                        ("&Remover da fila\tDelete", self.remove_message)]
        elif self.items[value][0] == "user":
            actions += [("&Editar e reenviar", self.edit_message),
                        ("A&diar: tirar da conversa e pôr na fila", self.postpone_message),
                        ("&Remover da conversa\tDelete", self.remove_message)]
        menu = wx.Menu()
        for label, handler in actions:
            item = menu.Append(wx.ID_ANY, label)
            menu.Bind(wx.EVT_MENU, lambda e, h=handler: h(), id=item.GetId())
        self.conv.PopupMenu(menu)
        menu.Destroy()

    def edit_message(self):
        row = self._selected_row()
        if not row:
            return
        kind, value = row
        if kind == "queued":
            with wx.TextEntryDialog(self, "Texto da mensagem", "Editar mensagem agendada", value.text,
                                    style=wx.TE_MULTILINE | wx.OK | wx.CANCEL) as dialog:
                if dialog.ShowModal() != wx.ID_OK or not dialog.GetValue().strip():
                    return
                text = dialog.GetValue().strip()
            for index, queued in enumerate(self.queue.items):
                if queued is value:
                    self.queue.edit(index, text)
            self.refresh_queued_rows()
            self.announce("Mensagem agendada editada.")
            return
        self.rewind(value, "edit")

    def move_queued(self, delta):
        """Alt+Seta na conversa: troca a mensagem agendada de lugar com a
        vizinha desta sessão, mantendo as das outras sessões onde estão."""
        row = self._selected_row()
        if not row or row[0] != "queued":
            self.set_status("Alt+Seta para cima e para baixo mudam a ordem só das mensagens agendadas.")
            return
        rows = self.queued_rows
        pos = next(n for n, q in enumerate(rows) if q is row[1])
        target = pos + delta
        if 0 <= target < len(rows):
            self.queue.swap(rows[pos], rows[target])
        else:
            target = pos
        self.refresh_queued_rows()
        self.conv.SetSelection(len(self.items) + target)
        text = formatting.move_text(pos, target, len(rows))
        self.set_status(text)
        self.speaker.speak(text, interrupt=True)

    def postpone_message(self):
        row = self._selected_row()
        if row and row[0] == "item":
            self.rewind(row[1], "postpone")

    def remove_message(self):
        row = self._selected_row()
        if not row:
            return
        kind, value = row
        if kind == "queued":
            for index, queued in enumerate(self.queue.items):
                if queued is value:
                    self.queue.remove(index)
                    break
            self.update_awake()
            self.refresh_queued_rows()
            self.announce("Mensagem removida da fila.")
            return
        if self.items[value][0] != "user":
            self.set_status("Só as suas mensagens podem ser removidas.")
            return
        self.rewind(value, "remove")

    _REWIND_VERB = {"edit": "Editar", "postpone": "Adiar", "remove": "Remover"}

    def rewind(self, index, action):
        """Volta a conversa para antes da mensagem `index` da pessoa, como o
        rewind do Claude Code. O arquivo da sessão só muda quando a próxima
        mensagem for enviada; até lá o app guarda o ponto de volta."""
        if self.items[index][0] != "user":
            self.set_status("Só as suas mensagens podem ser editadas, adiadas ou removidas.")
            return
        if self.state not in ("Pronto", "Erro") or self.request is not None:
            self.set_status("Espere a resposta terminar. Escape interrompe.")
            return
        sid = self.worker.session_id
        if not sid:
            self.set_status("A sessão ainda não foi gravada. Espere a primeira resposta.")
            return
        after = len(self.items) - index - 1
        text = (f"{self._REWIND_VERB[action]} volta a conversa para antes da mensagem {index + 1}. "
                "Ela sai da conversa")
        text += f", junto com as {after} mensagens depois dela." if after > 1 else (
            ", junto com a resposta do Claude." if after == 1 else ".")
        if action == "edit":
            text += " O texto vai para a caixa de mensagem para você mudar e enviar."
        elif action == "postpone":
            text += " O texto vai para a fila e sai quando o limite renovar ou o Claude ficar livre."
        if wx.MessageBox(text + " Continuar?", self._REWIND_VERB[action] + " mensagem",
                         wx.YES_NO | wx.NO_DEFAULT, self) != wx.YES:
            return
        expected = self.items[index][1]
        cwd = self.session_cwd
        self.set_status("Voltando a conversa…")

        def work():
            try:
                result, error = sessions.load_history_points(sid, cwd or None), None
            except Exception as exc:
                result, error = None, str(exc)
            wx.CallAfter(self._rewind_loaded, sid, index, expected, action, result, error)

        threading.Thread(target=work, daemon=True).start()

    def _rewind_loaded(self, sid, index, expected, action, result, error):
        if not self or self.worker.session_id != sid:
            return
        if error:
            self.set_status("Não consegui ler o histórico da sessão: " + error)
            return
        items, points, last, files = result
        same = (index < len(items) and items[index][0] == "user"
                and formatting.one_line(items[index][1]) == formatting.one_line(expected))
        if not same:
            self.set_status("Não encontrei esta mensagem no histórico gravado. Atualize a sessão e tente de novo.")
            return
        at = points.get(index)
        if not at:
            self.set_status("É a primeira mensagem da sessão: não há para onde voltar. "
                            "Para recomeçar, use Ctrl+N e envie de novo.")
            return
        rewinds = dict(self.config.get("rewinds") or {})
        rewinds[sid] = {"at": at, "keep": index, "last": last}
        self.config["rewinds"] = rewinds
        self.save_config()
        self.worker.start_session(sid, self.session_cwd, resume_at=at)
        self.load_items(items[:index], files)
        if action == "edit":
            self.msg.SetValue(expected)
            self.msg.SetInsertionPointEnd()
            self.msg.SetFocus()
            self.announce(f"Conversa voltou para antes da mensagem {index + 1}. Edite e envie com Enter.")
        elif action == "postpone":
            self.add_to_queue(expected)
        else:
            if self.conv.GetCount():
                self.conv.SetSelection(self.conv.GetCount() - 1)
            self.announce("Mensagem removida; a conversa voltou para antes dela.")

    # ---------- sessões ----------

    def refresh_sessions(self):
        self.set_status("Carregando sessões…")

        def work():
            try:
                entries = sessions.list_user_sessions()
                error = None
            except Exception as exc:
                entries, error = [], str(exc)
            wx.CallAfter(self._fill_sessions, entries, error)

        threading.Thread(target=work, daemon=True).start()

    def _fill_sessions(self, entries, error):
        if not self:
            return
        self.session_entries = entries
        self.fill_tree()
        self.set_status(f"Erro ao listar sessões: {error}" if error else f"{len(entries)} sessões encontradas.")

    def fill_tree(self):
        """Monta a árvore: Nova sessão e depois as pastas. Cada
        grupo começa com um item para criar sessão nele. Guarda o que estava
        selecionado e os grupos abertos."""
        tree = self.sess
        keep = self._tree_ident(self._tree_data())
        expanded = set(self.config.get("expanded_groups") or [])
        self.filling_tree = True
        tree.DeleteAllItems()
        root = tree.AddRoot("Sessões")
        select = tree.AppendItem(root, NEW_SESSION_TITLE, data=("new", None))
        groups = subjects.group_sessions(self.session_entries)
        for group in groups:
            node = tree.AppendItem(root, group.label(), data=("group", group))
            tree.AppendItem(node, f"{NEW_SESSION_TITLE} nesta pasta", data=("new", group))
            for entry in group.entries:
                item = tree.AppendItem(node, entry.label(show_folder=False),
                                       data=("session", entry))
                if keep == "session:" + entry.session_id:
                    select = item
            if keep == group.ident:
                select = node
            if group.ident in expanded or (select != node and tree.GetItemParent(select) == node):
                tree.Expand(node)
        tree.SelectItem(select)
        self.filling_tree = False

    def _tree_data(self, item=None):
        item = item if item is not None else self.sess.GetSelection()
        if not item or not item.IsOk() or item == self.sess.GetRootItem():
            return None
        return self.sess.GetItemData(item)

    @staticmethod
    def _tree_ident(data):
        if not data:
            return None
        kind, value = data
        if kind == "session":
            return "session:" + value.session_id
        if kind == "group":
            return value.ident
        return None

    def _remember_expanded(self):
        if getattr(self, "filling_tree", False):
            return
        tree, opened = self.sess, []
        child, cookie = tree.GetFirstChild(tree.GetRootItem())
        while child.IsOk():
            data = tree.GetItemData(child)
            if data and data[0] == "group" and tree.IsExpanded(child):
                opened.append(data[1].ident)
            child, cookie = tree.GetNextChild(tree.GetRootItem(), cookie)
        self.config["expanded_groups"] = opened
        self.save_config()

    def open_session(self):
        item = self.sess.GetSelection()
        data = self._tree_data(item)
        if not data:
            return
        kind, value = data
        if kind == "group":
            self.sess.Toggle(item)
        elif kind == "new":
            self.new_session(value.cwd if value else None)
        else:
            self.resume_session(value.session_id, value.cwd, value.title)

    # ---------- mover sessão de pasta ----------

    def move_session(self):
        """Ctrl+M: move a sessão escolhida na árvore para o grupo de outra
        pasta. O arquivo da sessão vai para a pasta de projeto do destino."""
        data = self._tree_data() if wx.Window.FindFocus() is self.sess else None
        if not data or data[0] != "session":
            self.say("Para mover, escolha uma sessão na árvore (Alt+1) e aperte Ctrl+M.")
            return
        entry = data[1]
        if entry.session_id == self.worker.session_id:
            self.say("Esta sessão está aberta, por isso não dá para movê-la. Abra outra sessão ou crie uma "
                     "nova com Ctrl+N e mova esta de lá.")
            return
        other = self.other_session(entry.session_id)
        if other is not None:
            if other.busy:
                self.say("Esta sessão está trabalhando, por isso não dá para movê-la agora.")
                return
            self._discard(other)
        here = subjects.folder_key(entry.cwd)
        groups = [g for g in subjects.group_sessions(self.session_entries) if g.key != here and g.cwd]
        choices = [f"{g.name} ({g.cwd})" if g.name != g.cwd else g.cwd for g in groups]
        choices.append("Outra pasta do computador…")
        with wx.SingleChoiceDialog(self, f"Mover a sessão {entry.title} para a pasta",
                                   "Mover sessão para outra pasta", choices) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            index = dialog.GetSelection()
        if index < len(groups):
            target, like = groups[index].cwd, groups[index].entries[0].session_id
        else:
            with wx.DirDialog(self, "Pasta de destino da sessão", self.cwd or "") as picker:
                if picker.ShowModal() != wx.ID_OK:
                    return
                target = picker.GetPath()
            like = next((e.session_id for e in self.session_entries
                         if subjects.folder_key(e.cwd) == subjects.folder_key(target)), None)
        folder = os.path.basename(target.rstrip("\\/")) or target
        if wx.MessageBox(f"Mover a sessão {entry.title} para a pasta {folder}? O arquivo dela muda de lugar "
                         "no Claude Code; vale também no aplicativo Claude e no terminal. Arquivos do projeto "
                         "não são mexidos.", "Mover sessão", wx.YES_NO | wx.NO_DEFAULT, self) != wx.YES:
            return
        try:
            sessions.move_session_file(entry.session_id, entry.cwd, target, like)
        except OSError as exc:
            self.say(f"Não consegui mover a sessão: {exc}")
            self.write_log(f"ERRO ao mover sessão {entry.session_id}: {exc}")
            return
        entry.cwd = target
        self.fill_tree()
        self.say(f"Sessão movida para a pasta {folder}.")
        self.refresh_sessions()

    def export_memories(self):
        """Arquivo, Exportar: grava num .zip o CLAUDE.md global, os comandos e a
        memória de cada pasta. Não leva sessões nem credenciais."""
        default = f"claude-memorias-{datetime.date.today():%Y-%m-%d}.zip"
        with wx.FileDialog(self, "Exportar preferências e memórias", defaultFile=default,
                           wildcard="Pacote zip (*.zip)|*.zip",
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            dest = dialog.GetPath()
        try:
            count, secrets = transfer.export_zip(dest)
        except OSError as exc:
            self.set_status(f"Não consegui exportar: {exc}")
            self.write_log(f"ERRO ao exportar memórias: {exc}")
            return
        text = f"Exportei {count} arquivos para {os.path.basename(dest)}. O pacote não leva sessões nem login."
        if secrets:
            text += (" Atenção: estes arquivos parecem conter chave ou senha, confira antes de compartilhar: "
                     + ", ".join(secrets) + ".")
            wx.MessageBox(text, "Exportar preferências e memórias", wx.OK | wx.ICON_WARNING, self)
        self.announce(text)

    def _ask_folder_mapping(self, src):
        """Pastas de memória do pacote que não existem aqui com o mesmo caminho
        precisam de um destino (o nome da pasta de memória vem do caminho).
        Devolve {pasta no pacote: novo caminho, ou None para não importar},
        None se não há o que mapear, ou False se a pessoa desistiu."""
        folders = transfer.unmatched_folders(transfer.package_folders(src))
        if not folders:
            return None
        names = [f.path or f"{f.key} (caminho original desconhecido)" for f in folders]
        shown = NL.join(names[:12]) + (f"{NL}… e mais {len(names) - 12}." if len(names) > 12 else "")
        message = (f"{len(folders)} pastas do pacote não existem aqui com o mesmo caminho:{NL}{shown}{NL}{NL}"
                   "O que fazer com a memória delas?")
        choices = ["Trocar o começo do caminho de todas (por exemplo, de C: para D:, ou de uma pasta para outra)",
                   "Escolher a pasta de destino de cada uma",
                   "Importar sem mudar o nome (para quando eu criar as pastas com o mesmo caminho)",
                   "Não importar a memória dessas pastas"]
        with wx.SingleChoiceDialog(self, message, "Pastas que não existem aqui", choices) as picker:
            if picker.ShowModal() != wx.ID_OK:
                return False
            option = picker.GetSelection()
        if option == 2:
            return None
        if option == 3:
            return {f.key: None for f in folders}
        mapping = {}
        if option == 0:
            with wx.DirDialog(self, "Pasta que passa a ser o começo dos caminhos", self.cwd or "") as picker:
                if picker.ShowModal() != wx.ID_OK:
                    return False
                mapping = transfer.suggest_mapping(folders, picker.GetPath())
            # As sem caminho conhecido não dá para trocar pelo começo: ficam como estão.
        else:
            for f in folders:
                title = f"Pasta de destino para {f.path or f.key}"
                with wx.DirDialog(self, title, self.cwd or "") as picker:
                    if picker.ShowModal() == wx.ID_OK:
                        mapping[f.key] = picker.GetPath()
                    else:
                        mapping[f.key] = None  # cancelar = não importar esta pasta
        lines = [f"{f.path or f.key}  →  {mapping[f.key] or 'não importar'}" for f in folders if f.key in mapping]
        more = f"{NL}… e mais {len(lines) - 15}." if len(lines) > 15 else ""
        if wx.MessageBox(f"Vai ficar assim:{NL}{NL.join(lines[:15])}{more}{NL}{NL}Continuar?",
                         "Pastas de destino", wx.YES_NO | wx.YES_DEFAULT, self) != wx.YES:
            return False
        return mapping

    def import_memories(self):
        """Arquivo, Importar: lê um pacote exportado e põe no lugar certo, sem
        apagar nada: ou só acrescenta o que falta, ou também troca os arquivos
        diferentes depois de guardar uma cópia dos atuais."""
        with wx.FileDialog(self, "Importar preferências e memórias",
                           wildcard="Pacote zip (*.zip)|*.zip",
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            src = dialog.GetPath()
        try:
            mapping = self._ask_folder_mapping(src)
            if mapping is False:
                return
            items, ignored = transfer.plan_import(src, mapping=mapping)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            self.set_status(f"Não consegui ler o pacote: {exc}")
            return
        new, different, same = transfer.summarize(items)
        if not new and not different:
            self.announce(f"Nada a importar: os {same} arquivos do pacote já são iguais aos daqui.")
            return
        choices = [f"Só acrescentar o que falta aqui ({new} novos)"]
        if different:
            choices.append(f"Acrescentar e também trocar os {different} que são diferentes "
                           "(guarda uma cópia dos atuais)")
        message = (f"O pacote tem {new} arquivos novos, {different} diferentes dos daqui e {same} iguais."
                   + (f" {len(ignored)} itens fora do padrão foram ignorados." if ignored else ""))
        with wx.SingleChoiceDialog(self, message, "Importar preferências e memórias", choices) as picker:
            if picker.ShowModal() != wx.ID_OK:
                return
            replace = picker.GetSelection() == 1
        try:
            created, replaced, backup = transfer.import_zip(src, replace, mapping=mapping)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            self.set_status(f"Não consegui importar: {exc}")
            self.write_log(f"ERRO ao importar memórias: {exc}")
            return
        text = f"Importei {created} arquivos novos"
        if replaced:
            text += f" e troquei {replaced}; a cópia dos atuais está em {backup}"
        text += ". Vale a partir da próxima sessão."
        self.write_log(text)
        self.announce(text)

    def rename_selected(self):
        """F2: renomeia a sessão escolhida na árvore; em outro lugar, a sessão aberta."""
        data = self._tree_data() if wx.Window.FindFocus() is self.sess else None
        if data and data[0] in ("group", "new"):
            return
        self.rename_session()

    def _select_group(self, ident):
        tree = self.sess
        child, cookie = tree.GetFirstChild(tree.GetRootItem())
        while child.IsOk():
            if self._tree_ident(tree.GetItemData(child)) == ident:
                tree.SelectItem(child)
                return
            child, cookie = tree.GetNextChild(tree.GetRootItem(), cookie)

    def tree_menu(self):
        """Tecla de aplicativos ou clique direito na árvore."""
        data = self._tree_data()
        menu = wx.Menu()
        actions = []
        if data and data[0] == "session":
            actions += [("&Abrir sessão", self.open_session), ("&Mover para outra pasta…\tCtrl+M", self.move_session),
                        ("&Renomear sessão…\tF2", self.rename_selected)]
        for label, handler in actions:
            item = menu.Append(wx.ID_ANY, label)
            menu.Bind(wx.EVT_MENU, lambda e, h=handler: h(), id=item.GetId())
        self.sess.PopupMenu(menu)
        menu.Destroy()

    def resume_session(self, session_id, cwd, title):
        """Retoma a sessão e carrega o histórico. Se ela já está trabalhando no
        CCA, só a mostra, sem interromper nada."""
        open_one = self.other_session(session_id)
        if open_one is None and self.worker.session_id == session_id:
            open_one = self.current if self.current.busy else None
        if open_one is not None and open_one.busy:
            self.switch_to(open_one)
            return
        context = None
        if open_one is not None:  # terminou em segundo plano: relê o que foi gravado
            context = (open_one.context, open_one.context_max)
            self._discard(open_one)
        self._leave_current()
        session = self._make_session(cwd or self.cwd, title)
        if context:
            session.context, session.context_max = context
        session.worker.start_session(session_id, session.session_cwd)
        self._show(session)
        self.set_state("Carregando histórico")
        self._load_history(session, session_id, cwd)

    def _load_history(self, session, session_id, cwd, then=None):
        """`then` roda depois, com a conversa já carregada (a fila usa para
        enviar a mensagem agendada)."""
        def work():
            try:
                items, points, last, files = sessions.load_history_points(session_id, cwd or None)
                error = None
            except Exception as exc:
                items, last, files, error = [], None, {}, str(exc)
            wx.CallAfter(self._history_loaded, session, session_id, items, error, then, last, files)

        threading.Thread(target=work, daemon=True).start()

    def _history_loaded(self, session, session_id, items, error, then=None, last=None, files=None):
        if not self or session.discarded or session.worker.session_id != session_id:
            return
        point = (self.config.get("rewinds") or {}).get(session_id)
        if point and not error:
            if point.get("last") == last:
                items = items[:point["keep"]]
                session.worker.start_session(session_id, session.session_cwd, resume_at=point["at"])
            else:
                self._drop_rewind(session_id)  # a sessão continuou em outro lugar
        here = session is self.current
        if here:
            self.load_items(items, files)
        else:
            session.items = [list(i) for i in items]
            session.item_files = {i: f for i, f in (files or {}).items() if i < len(items)}
        self._set_state(session, "Pronto")
        if error:
            self.set_status("Erro ao carregar histórico: " + error)
        elif here:
            self.set_status(f"Sessão retomada, {len(items)} mensagens.")
        if then:
            then()
            return
        if not here:
            return
        if self.items:
            self.conv.SetSelection(len(self.items) - 1)
            self.conv.SetFocus()
        else:
            self.msg.SetFocus()

    def rename_session(self):
        """F2: renomeia a sessão escolhida na lista de sessões, ou a sessão
        atual quando o foco está em outro lugar."""
        data = self._tree_data() if wx.Window.FindFocus() is self.sess else None
        if data and data[0] == "session":
            entry = data[1]
            session_id, cwd, current = entry.session_id, entry.cwd, entry.title
        else:
            session_id, cwd = self.worker.session_id, self.session_cwd
            current = self.pending_title or ("" if self.session_title == NEW_SESSION_TITLE
                                             else self.session_title)
        with wx.TextEntryDialog(self, "Novo nome da sessão", "Renomear sessão", current) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            title = formatting.one_line(dialog.GetValue())[:150]
        if not title:
            self.set_status("O nome não pode ficar vazio. A sessão não foi renomeada.")
            return
        if session_id is None:
            self.pending_title = title
            self.session_title = title
            self._update_title()
            self.announce(f"A sessão vai se chamar {title} quando você enviar a primeira mensagem.")
            return
        self._apply_rename(session_id, cwd, title)

    def _apply_rename(self, session_id, cwd, title, announce=True):
        def work():
            try:
                sessions.rename(session_id, title, cwd or None)
                error = None
            except Exception as exc:
                error = str(exc)
            wx.CallAfter(self._renamed, session_id, title, error, announce)

        threading.Thread(target=work, daemon=True).start()

    def _renamed(self, session_id, title, error, announce):
        if not self:
            return
        if error:
            self.set_status("Não consegui renomear a sessão: " + error)
            self.write_log("ERRO renomear " + error)
            return
        for session in self.sessions_open():
            if session.worker.session_id == session_id:
                session.session_title = title
        self._update_title()
        for item in self.queue.items:
            if item.session_id == session_id:
                item.session_title = title
        self.queue.save()
        for entry in self.session_entries:
            if entry.session_id == session_id:
                entry.title = title
        self.fill_tree()
        if announce:
            self.announce("Sessão renomeada: " + title)

    def ask_new_session_folder(self):
        """Pergunta em que pasta abrir a sessão nova. Devolve o caminho, ou
        None se a pessoa cancelou. 'Sem pasta' usa a pasta do usuário."""
        home = os.path.expanduser("~")
        choices = [f"Usar a pasta padrão: {self.cwd}",
                   "Escolher outra pasta…",
                   f"Iniciar sem abrir pasta (usa a pasta do usuário: {home})"]
        with wx.SingleChoiceDialog(self, "Em que pasta quer iniciar a nova sessão?",
                                   "Nova sessão", choices) as dialog:
            dialog.SetSelection(0)
            if dialog.ShowModal() != wx.ID_OK:
                return None
            picked = dialog.GetSelection()
        if picked == 0:
            return self.cwd
        if picked == 2:
            return home
        with wx.DirDialog(self, "Escolha a pasta da nova sessão", self.cwd) as picker:
            if picker.ShowModal() != wx.ID_OK:
                return None
            return picker.GetPath()

    def new_session(self, cwd=None, group=None):
        if cwd is None and group is None:
            cwd = self.ask_new_session_folder()
            if cwd is None:
                return
        cwd = cwd or self.cwd
        self._leave_current()
        session = self._make_session(cwd, group=group)
        session.worker.start_session(None, cwd)
        self._show(session)
        self.set_status("Nova sessão na pasta " + cwd)
        self.msg.SetFocus()

    def choose_folder(self):
        with wx.DirDialog(self, "Escolha a pasta de trabalho para novas sessões", self.cwd) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            self.cwd = dialog.GetPath()
        self.config["cwd"] = self.cwd
        sessions.save_config(self.config)
        if self.worker.session_id is None and not self.items:
            self.worker.start_session(None, self.cwd)
            self.session_cwd = self.cwd
        self.set_status("Pasta de trabalho para novas sessões: " + self.cwd)

    # ---------- fila para quando o limite renovar ----------

    def limited(self):
        return bool(self.limited_until) and not scheduled.is_due(self.limited_until)

    def set_limit(self, resets_at):
        self.limited_until = resets_at or None
        self.config["limit_resets_at"] = self.limited_until
        self.save_config()

    def update_awake(self):
        scheduled.keep_awake(bool(self.queue.items))

    # O limite pode voltar antes do horário previsto (um reset da Anthropic,
    # uso extra liberado...). Como no limite tudo vai para a fila, nada é
    # enviado e o Claude Code nunca diria que liberou: a fila ficava presa
    # até o horário antigo. Por isso, no limite, o app consulta o /usage
    # (não gasta uso) de tempos em tempos.
    PROBE_SECONDS = 600

    def on_queue_timer(self):
        self.check_queue()
        now = datetime.datetime.now().timestamp()
        if self.cli and self.limited() and now - self.limit_probed >= self.PROBE_SECONDS:
            self.limit_probed = now
            self._run_usage(self._probe_ready)

    def _probe_ready(self, text):
        exhausted = formatting.usage_exhausted(text)
        self.write_log(f"Consulta do limite enquanto na fila: {'esgotado' if exhausted else exhausted}")
        if self.limited() and exhausted is False:
            self.release_limit("O limite renovou antes do previsto.")

    def release_limit(self, reason=None):
        """Deixa de considerar o limite esgotado: o Enter volta a enviar e a
        fila sai. Se o limite ainda valer, o Claude Code avisa na primeira
        mensagem e ela volta para a fila."""
        self.set_limit(None)
        self.limit_tracker.clear_rejected()
        self.limit_probed = 0
        if self.queue.items:
            text = f"Enviando a fila, {len(self.queue)} mensagens."
        else:
            text = "O Enter volta a enviar."
        self.announce(" ".join(t for t in (reason, text) if t))
        self.refresh_queued_rows()
        wx.CallAfter(self.check_queue)

    def send_queue_now(self):
        """Claude, Enviar a fila agora (Ctrl+Shift+F): para quando você sabe
        que o limite já voltou."""
        if not self.limited() and not self.queue.items:
            self.announce("Não há limite em vigor nem mensagens na fila.")
            return
        if not self.limited():
            self.announce(f"A fila sai assim que o Claude ficar livre. {len(self.queue)} na fila.")
            self.check_queue()
            return
        self.release_limit("Limite liberado.")

    def _queue_when(self):
        return scheduled.when_text(self.limited_until if self.limited() else None)

    def enqueue(self):
        text = self.msg.GetValue().strip()
        if not text:
            self.set_status("Escreva a mensagem antes de agendar.")
            return
        self.msg.SetValue("")
        self.add_to_queue(text)

    def add_to_queue(self, text):
        item = scheduled.Item(text, self.worker.session_id, self.session_cwd, self.session_title,
                              group=self.worker.session_id or self.new_group)
        position = self.queue.add(item)
        self.update_awake()
        self.refresh_queued_rows()
        self.announce(f"Mensagem na fila, posição {position}. Sai {self._queue_when()}.")
        wx.CallAfter(self.check_queue)

    def _drop_rewind(self, session_id):
        rewinds = dict(self.config.get("rewinds") or {})
        if rewinds.pop(session_id, None) is not None:
            self.config["rewinds"] = rewinds
            self.save_config()

    def open_queue(self):
        with QueueDialog(self, self.queue, self._queue_when(), self.speaker) as dialog:
            send_now = dialog.ShowModal() == QueueDialog.SEND_NOW
        self.update_awake()
        self.refresh_queued_rows()
        if send_now:
            self.send_queue_now()
        else:
            self.set_status(f"Mensagens na fila: {len(self.queue)}.")

    def _announce_queue_at_start(self):
        if self and self.queue.items:
            self.announce(f"Mensagens na fila: {len(self.queue)}. Saem {self._queue_when()}.")

    def _sending(self, item):
        """A mensagem da fila já foi enviada e espera a resposta."""
        return any(s.queued is item for s in self.sessions_open())

    def _session_for(self, item):
        return next((s for s in self.sessions_open()
                     if (s.worker.session_id == item.session_id if item.session_id
                         else s.worker.session_id is None and s.new_group == item.group)), None)

    def check_queue(self):
        """Chamada pelo relógio: com o limite renovado, envia a próxima mensagem
        de cada sessão livre, todas ao mesmo tempo, sem tirar você da sessão
        que está na tela. Dentro da mesma sessão sai uma de cada vez, na ordem
        da fila."""
        if not self or not self.queue.items or self.limited():
            return
        seen, ready = set(), []
        for item in self.queue.items:
            key = item.session_id or item.group
            if key in seen:
                continue  # só a primeira de cada sessão
            seen.add(key)
            session = self._session_for(item)
            if session is not None and (session.queued is not None or session.busy
                                        or session.state not in READY_STATES):
                continue  # as outras sessões não esperam por esta
            ready.append((item, session))
        if not ready:
            return
        if self.limited_until:
            self.set_limit(None)  # já renovou
        self.limit_told = False
        if len(ready) == 1:
            self.announce(f"Enviando mensagem agendada, {len(self.queue)} na fila.")
        else:
            self.announce(f"Enviando mensagens agendadas em {len(ready)} sessões, "
                          f"{len(self.queue)} na fila.")
        for item, session in ready:
            self._send_queued(item, session)

    def _send_queued(self, item, session):
        send = lambda: self.send_text(item.text, session)
        if session is not None:
            session.queued = item
            send()
            return
        session = self._make_session(item.cwd or self.cwd, item.session_title, item.group)
        session.worker.start_session(item.session_id, session.session_cwd)
        session.queued = item
        self.background.append(session)
        if item.session_id:
            session.begin()
            session.state = "Carregando histórico"
            self._load_history(session, item.session_id, item.cwd, then=send)
        else:
            send()

    def _scheduled_done(self, session, error):
        item, session.queued = session.queued, None
        if item is None:
            return
        if error and (self.limited() or "limit" in error.lower()):
            if not self.limited():
                # Erro de limite sem horário: tenta de novo em alguns minutos
                # (e a consulta do /usage pode liberar antes).
                now = datetime.datetime.now().timestamp()
                self.set_limit(now + self.PROBE_SECONDS - scheduled.MARGIN_SECONDS)
                self.limit_probed = now
            if not self.limit_told:  # várias sessões podem voltar com o mesmo erro
                self.limit_told = True
                self.announce("Ainda no limite. O que não foi enviado continua na fila e sai "
                              + self._queue_when() + ". Ctrl+Shift+F tenta de novo antes disso.")
            self.refresh_queued_rows()
            return
        for index, queued in enumerate(self.queue.items):
            if queued is item:
                self.queue.remove(index)
                break
        if item.session_id is None and session.worker.session_id:
            self.queue.bind_session(item.group, session.worker.session_id)
        self.update_awake()
        self.refresh_queued_rows()
        if self.queue.items:
            wx.CallLater(3000, self.check_queue)
        else:
            self.announce("Fila de mensagens agendadas concluída.")

    # ---------- conta ----------

    def login(self):
        if not self.cli:
            self.set_status("Não encontrei o Claude Code. Reinstale o pacote claude-agent-sdk.")
            return
        subprocess.Popen([self.cli, "auth", "login"], creationflags=subprocess.CREATE_NEW_CONSOLE)
        self.set_status("Abri a janela de login da Anthropic. Depois de entrar, use Conta, Verificar conexão.")

    def check_login(self):
        if not self.cli:
            self.set_status("Não encontrei o Claude Code.")
            return

        def work():
            try:
                out = subprocess.run([self.cli, "auth", "status"], capture_output=True, text=True,
                                     timeout=30, creationflags=subprocess.CREATE_NO_WINDOW).stdout
                info = json.loads(out)
                if info.get("loggedIn"):
                    text = "Conectado à conta Claude."
                else:
                    text = "Não conectado. Use o menu Conta, Entrar na conta Claude."
            except Exception as exc:
                text = f"Não consegui verificar a conexão: {exc}"
            wx.CallAfter(lambda: self and self.set_status(text))

        threading.Thread(target=work, daemon=True).start()

    # ---------- registro e saída ----------

    def write_log(self, text):
        try:
            path = log_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
        except OSError:
            pass

    # ---------- atualização ----------

    def check_updates(self, manual):
        """Consulta as releases do GitHub em segundo plano. Automática: ao abrir
        e depois a cada hora, calada se não há nada novo."""
        if not manual:
            # Próxima checagem automática daqui a uma hora, aconteça o que acontecer agora.
            wx.CallLater(updater.CHECK_EVERY_HOURS * 3600 * 1000, lambda: self and self.check_updates(False))
            # Não interrompe uma resposta em andamento; a da próxima hora pega.
            if self.state != "Pronto" or any(s.busy for s in self.sessions_open()):
                return
        if getattr(self, "_update_busy", False):
            return
        self._update_busy = True
        if manual:
            self.announce("Procurando versão nova…")

        def work():
            release, error = updater.check()
            wx.CallAfter(self._update_checked, release, error, manual)
        threading.Thread(target=work, daemon=True).start()

    def _update_checked(self, release, error, manual):
        self._update_busy = False
        if error:
            if manual:
                self.announce(error)
            return
        self.config["update_checked_at"] = datetime.datetime.now().timestamp()
        self.save_config()
        if release is None:
            if manual:
                self.announce(f"Você já usa a versão mais nova, {formatting.VERSION}.")
            return
        if not manual:
            # Já ofereceu esta versão nesta abertura (ou a pessoa pediu para não avisar):
            # não repete a cada hora.
            if self.config.get("update_skip") == release.version or self._update_offered == release.version:
                return
        self._update_offered = release.version
        self.offer_update(release, manual)

    def offer_update(self, release, manual):
        app_dir = os.path.dirname(os.path.abspath(__file__))
        can_install = updater.can_install(app_dir) and bool(release.asset_url)
        dlg = UpdateDialog(self, release, can_install)
        try:
            dlg.ShowModal()
            choice = dlg.choice
        finally:
            dlg.Destroy()
        if choice == "install":
            self.download_update(release, app_dir)
        elif choice == "page":
            webbrowser.open(release.url)
        elif not manual:
            ask = wx.MessageDialog(self, f"Você não instalou a versão {release.version} agora.\n\n"
                                   "Talvez mais tarde: o app avisa de novo na próxima vez que você abrir.\n"
                                   "Não me avise mais sobre essa versão: só volta a avisar quando sair outra. "
                                   "Em Ajuda, Verificar atualizações, você ainda pode instalar quando quiser.",
                                   formatting.APP_NAME, wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION)
            ask.SetYesNoLabels("&Não me avise mais sobre essa versão", "&Talvez mais tarde")
            try:
                if ask.ShowModal() == wx.ID_YES:
                    self.config["update_skip"] = release.version
                    self.save_config()
            finally:
                ask.Destroy()

    def download_update(self, release, app_dir):
        if self.state != "Pronto" or any(s.busy for s in self.sessions_open()):
            self.announce("Espere a resposta terminar, ou interrompa, antes de atualizar.")
            return
        self.announce(f"Baixando a versão {release.version}…")
        last = [-1]

        def progress(done, total):
            percent = done * 100 // total // 25 * 25
            if percent != last[0]:
                last[0] = percent
                wx.CallAfter(self.set_status, f"Baixando a versão {release.version}: {percent}%")

        def work():
            folder = tempfile.mkdtemp(prefix="cca-baixado-")
            try:
                path = updater.download(release, folder, progress)
                wx.CallAfter(self.set_status, "Instalando…")
                updater.install(path, app_dir)
                error = ""
            except Exception as exc:
                error = str(exc) or exc.__class__.__name__
            finally:
                shutil.rmtree(folder, ignore_errors=True)
            wx.CallAfter(self._update_installed, release, app_dir, error)
        threading.Thread(target=work, daemon=True).start()

    def _update_installed(self, release, app_dir, error):
        if error:
            self.announce(f"Não consegui atualizar: {error}")
            if wx.MessageBox(f"Não consegui atualizar: {error}\n\nAbrir a página de download?",
                             formatting.APP_NAME, wx.YES_NO | wx.ICON_WARNING) == wx.YES:
                webbrowser.open(release.url)
            return
        self.config.pop("update_skip", None)
        self.save_config()
        self.announce(f"Versão {release.version} instalada. Abrindo de novo.")
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.Popen(updater.restart_command(app_dir), cwd=app_dir, creationflags=flags, close_fds=True)
        except OSError as exc:
            self.announce(f"Versão {release.version} instalada, mas não consegui reabrir: {exc}. Abra o app de novo.")
            return
        self.Close()

    def show_about(self):
        self.announce(f"{formatting.APP_NAME}, Claude Code Acessível, versão {formatting.VERSION}.")

    def on_close(self, event):
        busy = [s.session_title for s in self.sessions_open() if s.busy]
        if busy and event.CanVeto():
            text = ("Há sessão trabalhando: " if len(busy) == 1 else "Há sessões trabalhando: ") + ", ".join(busy)
            if wx.MessageBox(text + ". Fechar o CCA interrompe. Fechar mesmo assim?", "Fechar o CCA",
                             wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self) != wx.YES:
                event.Veto()
                return
        self.queue_timer.Stop()
        scheduled.keep_awake(False)
        closing = []
        for session in self.sessions_open():
            session.discarded = True
            closing.append(session.worker.shutdown())
        concurrent.futures.wait(closing, timeout=5)
        self.navegador.fechar()
        event.Skip()


def _trazer_para_frente(frame):
    """Põe a janela na frente com o foco; o Windows nega isso a quem veio de outro
    processo, então aperta e solta Alt antes. Assim o leitor de tela a anuncia."""
    try:
        import ctypes
        u = ctypes.windll.user32
        u.keybd_event(0x12, 0, 0, 0)
        u.keybd_event(0x12, 0, 2, 0)
        frame.Raise()
        u.SetForegroundWindow(frame.GetHandle())
    except Exception:
        pass


def main():
    app = wx.App()
    frame = MainFrame()
    list_edge.install(lambda: frame.config.get("sound_list_edge"))
    frame.Show()
    _trazer_para_frente(frame)
    app.MainLoop()


if __name__ == "__main__":
    main()

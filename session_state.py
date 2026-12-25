"""Estado de cada sessão aberta no CCA. Cada uma tem o seu próprio Claude Code
(worker), então várias trabalham ao mesmo tempo; a janela mostra uma por vez.
Nada aqui depende de wx."""

import collections
import os
import time
import uuid

NEW_SESSION_TITLE = "Nova sessão"
READY_STATES = ("Pronto", "Erro")


class Session:
    def __init__(self, cwd, title=NEW_SESSION_TITLE, group=None):
        self.worker = None
        self.session_title = title
        self.session_cwd = cwd
        self.new_group = group or uuid.uuid4().hex  # grupo da fila para a sessão ainda sem id
        self.pending_title = None   # nome dado à sessão nova antes de ela existir
        self.state = "Pronto"
        self.items = []             # [papel, texto]
        self.turn_items = {}        # turno do worker -> índice do item
        self.item_files = {}        # índice do item -> arquivos que o Claude criou ou editou
        self.turn_files = {}        # turno do worker -> esses arquivos, antes do texto chegar
        self.dirty = set()
        self.request = None
        self.context = None         # (tokens, porcentagem) da conversa
        self.context_max = 0
        self.skip_auto = False
        self.reminded_at = 0
        self.compacting = False
        self.new_answer = False
        self.last_spoken_state = None
        # Andamento
        self.working = False        # há resposta sendo feita ou mensagem da fila a caminho
        self.started = None         # time.monotonic() do começo do trabalho atual
        self.finished = None        # idem, do fim (sessão em segundo plano ainda não vista)
        self.error = None
        self.actions = collections.deque(maxlen=15)
        self.queued = None          # mensagem da fila que esta sessão está respondendo
        self.help_reason = None     # o navegador espera você, e a janela ainda não foi mostrada
        self.discarded = False      # eventos que ainda chegarem são ignorados

    def begin(self):
        if not self.working:
            self.working = True
            self.started = time.monotonic()
            self.actions.clear()
        self.finished = self.error = None

    def end(self, error=None):
        self.working = False
        self.finished = time.monotonic()
        self.error = error

    @property
    def busy(self):
        return self.working or self.request is not None

    @property
    def waiting_you(self):
        return self.request is not None or self.help_reason is not None

    def folder_name(self):
        return os.path.basename((self.session_cwd or "").rstrip("\\/")) or self.session_cwd or ""


def duration_text(seconds):
    seconds = int(max(0, seconds))
    if seconds < 60:
        return "menos de um minuto"
    minutes = seconds // 60
    if minutes < 60:
        return "1 minuto" if minutes == 1 else f"{minutes} minutos"
    hours, minutes = divmod(minutes, 60)
    text = "1 hora" if hours == 1 else f"{hours} horas"
    if minutes:
        text += " e " + ("1 minuto" if minutes == 1 else f"{minutes} minutos")
    return text


def activity_text(session, now=None):
    """'Respondendo há 3 minutos. Última ação: Lendo arquivo app.py'."""
    now = time.monotonic() if now is None else now
    if session.working or session.waiting_you:
        if session.request is not None:
            what = "Aguardando sua resposta. Trabalhando"
        elif session.help_reason is not None:
            what = "Precisa de você no navegador. Trabalhando"
        elif session.compacting:
            what = "Compactando a conversa"
        else:
            what = "Respondendo"
        text = f"{what} há {duration_text(now - (session.started or now))}"
        if session.actions:
            text += ". Última ação: " + session.actions[-1]
        return text
    if session.finished is not None:
        ago = duration_text(now - session.finished)
        if session.error:
            return f"Terminou com erro há {ago}: {session.error}"
        return f"Terminou há {ago}"
    return "Parada"


def list_label(session, current=False, now=None):
    """Linha da janela de andamento: o NVDA lê tudo ao passar por ela."""
    here = ", sessão na tela" if current else ""
    return (f"{session.session_title}{here}: {activity_text(session, now)}. "
            f"Pasta {session.folder_name()}")


def details_text(session, now=None):
    lines = [f"Sessão: {session.session_title}",
             f"Pasta: {session.session_cwd}",
             f"Situação: {activity_text(session, now)}"]
    if session.request is not None:
        lines += ["", "Pergunta esperando:", session.request.text]
    if session.help_reason is not None:
        lines += ["", "No navegador: " + session.help_reason]
    lines.append("")
    if session.actions:
        lines.append("Últimas ações, da mais nova para a mais antiga:")
        lines += list(reversed(session.actions))
    else:
        lines.append("Nenhuma ação de ferramenta registrada.")
    return "\n".join(lines)

"""Várias sessões trabalhando ao mesmo tempo. Usa a janela de verdade sem
mostrá-la, com um Claude falso, sem som e com os dados numa pasta temporária."""

import time

import pytest
import wx

import app
import feedback
import session_state
import sessions
from worker import Request


class FalsoWorker:
    """No lugar do AgentWorker: o teste manda os eventos."""

    def __init__(self, emit, **kwargs):
        self.emit = emit
        self.session_id = None
        self.enviadas = []
        self.fechado = False
        self.liberado = False
        self.modelo = None

    def start_session(self, session_id, cwd, resume_at=None):
        self.session_id = session_id

    def send(self, text):
        self.enviadas.append(text)

    def release(self):
        self.liberado = True

    def shutdown(self):
        from concurrent.futures import Future
        self.fechado = True
        done = Future()
        done.set_result(None)
        return done

    def set_model(self, model):
        self.modelo = model

    def answer(self, answer):
        pass

    def interrupt(self):
        pass


def pump(segundos=0.3):
    # Os wx.CallLater só disparam com um laço de eventos ativo.
    laco = wx.GUIEventLoop()
    ativo = wx.EventLoopActivator(laco)
    fim = time.time() + segundos
    while time.time() < fim:
        while laco.Pending():
            laco.Dispatch()
        wx.GetApp().ProcessPendingEvents()
        time.sleep(0.01)
    del ativo


@pytest.fixture(scope="module")
def wx_app():
    a = wx.App.Get() or wx.App()
    yield a


@pytest.fixture
def janela(wx_app, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(app, "AgentWorker", FalsoWorker)
    monkeypatch.setattr(app, "find_cli", lambda: None)
    monkeypatch.setattr(app.scheduled, "keep_awake", lambda on: None)
    monkeypatch.setattr(feedback, "play", lambda *a: None)
    monkeypatch.setattr(feedback, "ensure_sounds", lambda: None)
    monkeypatch.setattr(sessions, "list_user_sessions", lambda *a, **k: [])
    monkeypatch.setattr(sessions, "fetch_title", lambda *a, **k: None)
    monkeypatch.setattr(sessions, "load_history_points",
                        lambda sid, cwd=None: ([["user", "antes"], ["assistant", "feito"]], {}, "u", {}))
    # A janela de pergunta nunca aparece na tela de quem roda os testes.
    monkeypatch.setattr(app.RequestDialog, "Show", lambda self, show=True: True)
    falas = []
    monkeypatch.setattr(feedback.Speaker, "speak", lambda self, text, interrupt=False: falas.append(text))
    frame = app.MainFrame()
    frame.queue_timer.Stop()
    frame.falas = falas
    pump()
    yield frame
    frame.close_request_dialog()
    frame.Destroy()
    pump(0.1)


def evento(sessao, nome, **dados):
    sessao.worker.emit(nome, **dados)
    pump(0.1)


def trabalhando(frame, texto="faça algo", sid="s1"):
    """Sessão nova na pasta A, já respondendo e com id."""
    frame.new_session(r"C:\proj\a")
    frame.send_text(texto)
    sessao = frame.current
    sessao.worker.session_id = sid
    evento(sessao, "session", session_id=sid)
    evento(sessao, "busy", state="Lendo arquivo app.py", step=True)
    return sessao


def test_trocar_de_sessao_nao_interrompe_e_voltar_diz_o_andamento(janela):
    primeira = trabalhando(janela)
    janela.new_session(r"C:\proj\b")
    assert janela.background == [primeira] and not primeira.worker.fechado
    assert janela.GetTitle().startswith("Pronto")

    janela.falas.clear()
    evento(primeira, "busy", state="Editando arquivo worker.py", step=True)
    evento(primeira, "assistant_text", turn=1, text="Mudei o arquivo.")
    assert janela.falas == [] and janela.items == []  # em segundo plano não fala nem mistura

    janela.resume_session("s1", r"C:\proj\a", "faça algo")
    pump(1.0)
    assert janela.current is primeira and not janela.background
    assert [t for _, t in janela.items] == ["faça algo", "Mudei o arquivo."]
    assert janela.conv.GetCount() == 2
    assert janela.GetTitle().startswith("Editando arquivo worker.py")
    assert any(f.startswith("Respondendo há") and "Última ação: Editando arquivo worker.py" in f
               for f in janela.falas)


def test_sessao_em_segundo_plano_avisa_quando_termina(janela):
    primeira = trabalhando(janela)
    janela.new_session(r"C:\proj\b")
    janela.falas.clear()
    evento(primeira, "done", state="Pronto", session_id="s1", error=None)
    assert janela.falas == ["Sessão faça algo terminou."]
    assert not primeira.busy and janela.GetTitle().startswith("Pronto")
    janela._release(primeira)
    assert primeira.worker.liberado
    # Voltar relê o histórico gravado e encerra o processo antigo.
    janela.resume_session("s1", r"C:\proj\a", "faça algo")
    pump()
    assert primeira.discarded and primeira.worker.fechado
    assert [t for _, t in janela.items] == ["antes", "feito"]


def test_pergunta_de_outra_sessao_nao_abre_janela_e_alt_p_leva(janela):
    primeira = trabalhando(janela)
    janela.new_session(r"C:\proj\b")
    janela.falas.clear()
    evento(primeira, "request", request=Request("question", "Qual?", ["Um", "Outro"]))
    assert janela.request_dialog is None and janela.request is None
    assert janela.falas == ["Sessão faça algo precisa de você. Alt+P leva até ela."]
    janela.reopen_request()
    assert janela.current is primeira and janela.request_dialog is not None


def test_sessao_parada_e_encerrada_ao_trocar(janela):
    inicial = janela.current
    janela.new_session(r"C:\proj\b")
    assert inicial.discarded and inicial.worker.fechado and not janela.background
    inicial.worker.emit("assistant_text", turn=1, text="atrasado")
    pump(0.1)
    assert janela.items == []


def test_configuracao_vale_para_todas_e_aviso_de_mesma_pasta(janela):
    primeira = trabalhando(janela)
    janela.new_session(r"C:\proj\a")
    janela.change_model("x", announce=False)
    assert primeira.worker.modelo == "x" and janela.worker.modelo == "x"
    janela.falas.clear()
    janela.send_text("outra coisa")
    assert any("também está trabalhando nesta pasta" in f for f in janela.falas)


def test_fila_envia_na_sessao_dela_sem_tirar_voce_da_tela(janela):
    janela.queue.add(app.scheduled.Item("da fila", "s9", r"C:\proj\c", "Antiga"))
    na_tela = janela.current
    janela.check_queue()
    pump(0.6)
    assert janela.current is na_tela and janela.items == []
    (sessao,) = janela.background
    assert sessao.worker.enviadas == ["da fila"]
    assert [t for _, t in sessao.items] == ["antes", "feito", "da fila"]
    evento(sessao, "done", state="Pronto", session_id="s9", error=None)
    assert not janela.queue.items and sessao.queued is None


def test_fila_dispara_todas_as_sessoes_juntas_e_em_ordem_em_cada_uma(janela):
    Item = app.scheduled.Item
    for texto, sid in (("um", "s1"), ("um depois", "s1"), ("dois", "s2"), ("três", "s3")):
        janela.queue.add(Item(texto, sid, r"C:\proj\c", sid))
    janela.set_limit(time.time() + 3600)
    janela.check_queue()
    assert not janela.background  # ainda no limite
    janela.falas.clear()
    janela.release_limit()
    pump(0.8)
    sessoes = {s.worker.session_id: s for s in janela.background}
    assert {sid: s.worker.enviadas for sid, s in sessoes.items()} == {
        "s1": ["um"], "s2": ["dois"], "s3": ["três"]}
    assert "Enviando mensagens agendadas em 3 sessões, 4 na fila." in janela.falas
    janela.check_queue()  # o relógio não repete o que já saiu
    assert sessoes["s2"].worker.enviadas == ["dois"]
    evento(sessoes["s1"], "done", state="Pronto", session_id="s1", error=None)
    pump(3.3)
    assert sessoes["s1"].worker.enviadas == ["um", "um depois"]
    assert [i.text for i in janela.queue.items] == ["um depois", "dois", "três"]


def test_fila_ainda_no_limite_avisa_uma_vez_so(janela):
    for sid in ("s1", "s2"):
        janela.queue.add(app.scheduled.Item(sid, sid, r"C:\proj\c", sid))
    janela.check_queue()
    pump(0.6)
    janela.falas.clear()
    for sessao in list(janela.background):
        evento(sessao, "done", state="Pronto", session_id=sessao.worker.session_id,
               error="You've hit your limit")
    assert sum("Ainda no limite" in f for f in janela.falas) == 1
    assert len(janela.queue) == 2 and janela.limited()


def test_sessao_ocupada_nao_segura_a_fila_das_outras(janela):
    ocupada = trabalhando(janela)
    janela.queue.add(app.scheduled.Item("espera", "s1", r"C:\proj\a", "faça algo"))
    janela.queue.add(app.scheduled.Item("vai", "s2", r"C:\proj\c", "Outra"))
    janela.check_queue()
    pump(0.6)
    assert ocupada.worker.enviadas == ["faça algo"]
    (outra,) = janela.background
    assert outra.worker.enviadas == ["vai"]


def test_janela_de_andamento(janela):
    primeira = trabalhando(janela)
    janela.new_session(r"C:\proj\b")
    with app.ActivityDialog(janela, [(primeira, False)]) as dialog:
        linha = dialog.list.GetString(0)
        assert linha.startswith("faça algo: Respondendo há menos de um minuto")
        assert "Lendo arquivo app.py" in linha and linha.endswith("Pasta a")
        assert "Lendo arquivo app.py" in dialog.text.GetValue()
        assert dialog.chosen() is primeira


def test_textos_de_tempo():
    assert session_state.duration_text(5) == "menos de um minuto"
    assert session_state.duration_text(65) == "1 minuto"
    assert session_state.duration_text(3 * 60) == "3 minutos"
    assert session_state.duration_text(3600 + 120) == "1 hora e 2 minutos"


def test_duas_sessoes_com_o_worker_de_verdade(janela, monkeypatch):
    """O AgentWorker real, só com o cliente do SDK falso: as duas respondem ao
    mesmo tempo, cada uma na sua conversa, e os processos são encerrados."""
    import asyncio
    import functools

    from claude_agent_sdk import AssistantMessage, TextBlock

    from test_worker import FakeClient, result
    from worker import AgentWorker

    liberar = {}

    async def script(client, prompt):
        liberar[prompt] = asyncio.Event()
        await liberar[prompt].wait()
        client.push(AssistantMessage([TextBlock("feito: " + prompt)], model="m"))
        client.push(result(sid="s-" + prompt))

    FakeClient.instances = []
    FakeClient.script = script
    monkeypatch.setattr(app, "AgentWorker", functools.partial(AgentWorker, client_factory=FakeClient))

    janela.new_session(r"C:\proj\a")
    janela.send_text("um")
    um = janela.current
    pump()
    janela.new_session(r"C:\proj\b")
    janela.send_text("dois")
    dois = janela.current
    pump()
    assert um.working and dois.working and len(FakeClient.instances) == 2

    um.worker._loop.call_soon_threadsafe(liberar["um"].set)
    pump(0.6)
    assert not um.busy and dois.working
    assert [t for _, t in um.items] == ["um", "feito: um"]
    assert [t for _, t in janela.items] == ["dois"]
    assert um.worker.session_id == "s-um"

    dois.worker._loop.call_soon_threadsafe(liberar["dois"].set)
    pump(0.6)
    assert [t for _, t in janela.items] == ["dois", "feito: dois"]
    janela._release(um)
    pump(0.3)
    assert FakeClient.instances[0].disconnected and not FakeClient.instances[1].disconnected
    janela.new_session(r"C:\proj\c")
    pump(0.3)
    assert FakeClient.instances[1].disconnected


def test_enter_nao_marca_de_novo_o_item_da_conversa(janela, monkeypatch):
    # Marcar de novo o mesmo item faz o NVDA lê-lo com o foco na caixa de mensagem.
    janela.current.items = [["user", "antes"], ["assistant", "feito"]]
    janela.conv.Set(["antes", "feito"])
    janela.conv.SetSelection(1)
    marcados = []
    monkeypatch.setattr(janela.conv, "SetSelection", marcados.append)
    janela.send_text("nova")
    assert not marcados and janela.conv.GetSelection() == 1

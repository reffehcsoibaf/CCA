"""O que o CCA fala ao fim de cada turno. Não abre janela: ev_done roda num
objeto de mentira."""

from unittest.mock import MagicMock

import app
from session_state import Session


def janela(new_answer=False, compacting=False):
    falas = []
    fake = MagicMock()
    fake.config = {"speak_steps": True, "speak_answer": True, "sound_done": False, "compact_mode": "remind"}
    sessao = Session(r"C:\proj")
    sessao.items = [["user", "oi"], ["assistant", "Resposta anterior."]]
    sessao.compacting = compacting
    sessao.new_answer = new_answer
    fake.current = sessao
    fake.speaker.speak = lambda text, **k: falas.append(text)
    fake.announce = falas.append
    fake.session_entries = []
    return fake, falas


def terminar(fake):
    app.MainFrame.ev_done(fake, fake.current, "Pronto", None, None)


def test_resposta_nova_e_lida_uma_vez():
    fake, falas = janela(new_answer=True)
    terminar(fake)
    assert falas == ["Pronto. Resposta anterior."]
    terminar(fake)
    assert falas[1:] == ["Pronto"]


def test_compactacao_nao_repete_a_resposta():
    fake, falas = janela(compacting=True, new_answer=True)
    terminar(fake)
    assert "Resposta anterior." not in " ".join(falas)
    assert any(t.startswith("Conversa compactada") for t in falas)


def test_update_text_says_why_it_cannot_install():
    sem_arquivo = app.updater.Release("9999.1.1.0")
    assert "sem o arquivo de atualização" in app.update_text(sem_arquivo, False)
    com_arquivo = app.updater.Release("9999.1.1.0", asset_url="https://x/a.zip")
    assert "pasta .git" in app.update_text(com_arquivo, False)

"""O que o CCA fala ao fim de cada turno. Não abre janela: ev_done roda num
objeto de mentira."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import app


def janela(**extra):
    falas = []
    fake = MagicMock()
    fake.config = {"speak_steps": True, "speak_answer": True, "sound_done": False, "compact_mode": "remind"}
    fake.items = [["user", "oi"], ["assistant", "Resposta anterior."]]
    fake.speaker.speak = lambda text, **k: falas.append(text)
    fake.announce = falas.append
    fake.compacting = False
    fake.new_answer = False
    fake.pending_title = None
    fake.session_entries = []
    for nome, valor in extra.items():
        setattr(fake, nome, valor)
    return fake, falas


def terminar(fake):
    app.MainFrame.ev_done(fake, "Pronto", None, None)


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

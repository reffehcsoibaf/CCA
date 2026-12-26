import wave

import pytest

import feedback


def test_sounds_are_generated(tmp_path):
    feedback.ensure_sounds(str(tmp_path))
    for name in ("atencao", "pronto", "erro"):
        with wave.open(str(tmp_path / f"{name}.wav")) as w:
            assert w.getnframes() > 1000


def test_speaker_without_nvda_is_silent(monkeypatch):
    s = feedback.Speaker()
    monkeypatch.setattr(s, "_output", lambda module, cls: None)
    assert not s.available()
    s.speak("nada")  # não pode falhar


def test_speaker_uses_jaws_when_nvda_is_off(monkeypatch):
    class Fake:
        def __init__(self, active):
            self.active, self.said = active, []

        def is_active(self):
            return self.active

        def speak(self, text, interrupt=False):
            self.said.append(text)

    nvda, jaws = Fake(False), Fake(True)
    s = feedback.Speaker()
    monkeypatch.setattr(s, "_output", lambda module, cls: {"nvda": nvda, "jaws": jaws}.get(module))
    s.speak("Atenção: limite")
    assert jaws.said == ["Atenção: limite"] and not nvda.said


def test_speaker_uses_windows_only_without_nvda_and_jaws(monkeypatch):
    class Fake:
        def __init__(self, active):
            self.active, self.said = active, []

        def is_active(self):
            return self.active

        def speak(self, text, interrupt=False):
            self.said.append(text)

    saidas = {"nvda": Fake(False), "jaws": Fake(False), "windows": Fake(True)}
    s = feedback.Speaker()
    monkeypatch.setattr(s, "_output", lambda module, cls: saidas[module])
    s.speak("Pronto")
    saidas["nvda"].active = True
    s.speak("De novo")
    assert saidas["windows"].said == ["Pronto"] and saidas["nvda"].said == ["De novo"]


def test_windows_notification_on_hidden_window():
    wx = pytest.importorskip("wx")
    import fala_windows
    app = wx.GetApp() or wx.App()
    frame = wx.Frame(None)  # nunca é mostrada
    saida = fala_windows.Saida()
    saida.janela = frame.GetHandle()
    saida.speak("Olá, atenção", interrupt=True)
    saida.speak("Em fila")
    assert list(saida._provedores) == [frame.GetHandle()]
    frame.Destroy()
    app.Yield()
    assert not saida._provedores

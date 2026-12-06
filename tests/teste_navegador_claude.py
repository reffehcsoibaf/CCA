"""Manual (gasta um pouco de uso): o Claude de verdade abre uma página pelo navegador
interno. Rodar na área de trabalho oculta com tests\rodar_oculto.py."""
import io
import os
import sys
import threading
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)

import wx

import navegador
from worker import AgentWorker

TMP = os.path.join(AQUI, "_tmp")
eventos = []
fim = threading.Event()


def emit(nome, **dados):
    eventos.append((nome, dados))
    if nome == "busy" and dados.get("step"):
        print("AÇÃO:", dados["state"])
    if nome == "assistant_text":
        pass
    if nome == "request":
        print("PEDIU PERMISSÃO:", dados["request"].text)
    if nome == "error":
        print("ERRO:", dados["text"])
    if nome == "done":
        fim.set()


def main():
    app = wx.App()
    app.SetExitOnFrameDelete(False)
    wx.Frame(None, title="principal")
    nav = navegador.Navegador(os.path.join(TMP, "perfil"))
    url = "file:///" + os.path.join(TMP, "pagina.html").replace("\\", "/")
    worker = AgentWorker(emit, navegador=nav, permission_mode="default")
    worker.start_session(None, TMP)

    def trabalho():
        worker.send(f"Abra {url} pelo navegador interno do CCA (ferramentas mcp__cca_navegador__) e me diga"
                    " só o título da página e o que está escrito no primeiro título h1. Não use outras ferramentas.")
        fim.wait(150)
        textos = [d["text"] for n, d in eventos if n == "assistant_text"]
        print("RESPOSTA:", textos[-1] if textos else None)
        ok = bool(textos) and "teste" in textos[-1].lower()
        print("RESULTADO:", "OK" if ok else "FALHOU")
        worker.close()
        wx.CallAfter(lambda: (nav.fechar(), app.ExitMainLoop()))

    threading.Thread(target=trabalho, daemon=True).start()
    wx.CallLater(170000, app.ExitMainLoop)
    app.MainLoop()


main()

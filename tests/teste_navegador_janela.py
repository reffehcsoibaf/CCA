"""Teste do navegador interno com janela real (WebView2). Rodar na área de
trabalho oculta: python tests\rodar_oculto.py <python.exe> tests\teste_navegador_janela.py"""
import asyncio
import io
import os
import sys
import threading
import traceback

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

import wx

import navegador

TMP = os.path.join(AQUI, "_tmp")
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)
resultados = []


def confere(nome, condicao, detalhe=""):
    resultados.append((nome, bool(condicao)))
    print(("OK    " if condicao else "FALHOU"), nome, ("" if condicao else "-> " + str(detalhe)))


async def roteiro(nav, app_frame):
    url = "file:///" + os.path.join(TMP, "pagina.html").replace("\\", "/")
    r = await nav.abrir(url)
    confere("abrir devolve título", "Página de teste" in r, r)
    r = await nav.ler_pagina()
    confere("ler_pagina traz o texto", "Texto da página." in r, r)
    r = await nav.listar_elementos()
    print(r)
    confere("listar numera link e campos", "1. [link]" in r and "[campo de senha]" in r and "[lista]" in r, r)
    r = await nav.preencher(2, "Fábio")
    confere("preencher campo", "Preenchi" in r, r)
    r = await nav.listar_elementos()
    confere("valor aparece na lista", "valor: Fábio" in r, r)
    r = await nav.preencher(3, "segredo")
    confere("senha é recusada", "não preencho senhas" in r, r)
    r = await nav.preencher(4, "Verde")
    confere("lista escolhe opção", "Preenchi" in r, r)
    r = await nav.clicar(5)
    confere("botão clica e muda título", "Clicou" in r, r)
    r = await nav.rolar("fim")
    confere("rolar", "Rolei" in r, r)
    r = await nav.clicar(1)
    confere("link navega e espera", "Dois" in r, r)
    r = await nav.ler_pagina()
    confere("segunda página lida", "Segunda página" in r, r)
    # ajuda do usuário: o clique no botão é simulado
    wx.CallAfter(wx.CallLater, 800, lambda: (confere("janela apareceu", nav.janela.IsShown()), nav.terminar_ajuda("pronto")))
    r = await nav.pedir_ajuda("Digite a senha")
    confere("pedir_ajuda volta com pronto", "terminou" in r, r)
    confere("janela oculta depois", not nav.janela.IsShown())
    wx.CallAfter(wx.CallLater, 500, lambda: nav.terminar_ajuda("cancelado"))
    r = await nav.pedir_ajuda("Outra etapa")
    confere("pedir_ajuda cancelado", "cancelou" in r, r)


def main():
    app = wx.App()
    app.SetExitOnFrameDelete(False)
    principal = wx.Frame(None, title="principal")
    eventos = []
    nav = navegador.Navegador(os.path.join(TMP, "perfil"), ao_pedir_ajuda=lambda m, dono: eventos.append(("ajuda", m)),
                              ao_terminar_ajuda=lambda r: eventos.append(("fim", r)), atraso_ajuda=100)

    def trabalho():
        try:
            asyncio.run(roteiro(nav, None))
        except Exception:
            traceback.print_exc()
            resultados.append(("excecao", False))
        finally:
            confere("avisos de ajuda", eventos[:2] == [("ajuda", "Digite a senha"), ("fim", "pronto")], eventos)
            wx.CallAfter(lambda: (nav.fechar(), app.ExitMainLoop()))

    threading.Thread(target=trabalho, daemon=True).start()
    wx.CallLater(120000, app.ExitMainLoop)
    app.MainLoop()
    falhas = [n for n, ok in resultados if not ok]
    print("\nTOTAL", len(resultados), "FALHAS", len(falhas))
    sys.exit(1 if falhas else 0)


main()

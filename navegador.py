"""Navegador interno do CCA: uma janela WebView2 (Edge) que fica oculta e que o
Claude comanda por ferramentas MCP dentro do próprio processo. Assim, "abrir um
site" não depende de abrir o Chrome nem da extensão.

Duas metades:
- `Navegador` vive na thread da interface (wx): cria a janela, roda scripts
  na página, mostra a janela quando o Claude pede a ajuda do usuário.
- `criar_servidor` monta as ferramentas MCP, que rodam no loop asyncio do worker
  e conversam com o `Navegador` por `wx.CallAfter`."""

import asyncio
import concurrent.futures
import json
import os

import wx
import wx.html2

PREFIXO = "mcp__cca_navegador__"
NOME_SERVIDOR = "cca_navegador"
# Ferramentas que não mudam nada no site: liberadas sem perguntar. clicar e
# preencher passam pela pergunta de permissão normal do CCA.
LIBERADAS = [PREFIXO + n for n in ("abrir", "ler_pagina", "listar_elementos", "rolar", "pedir_ajuda")]

LIMITE_TEXTO = 20000
ESPERA_CARGA = 25.0

INSTRUCOES = (
    "O CCA tem um navegador interno. Para abrir sites, ler páginas e preencher formulários,"
    " use as ferramentas mcp__cca_navegador__ (abrir, ler_pagina, listar_elementos, clicar,"
    " preencher, rolar) em vez de pedir ao usuário que abra o Chrome. Ele guarda os logins"
    " entre uma conversa e outra. Quando o usuário precisar digitar algo (login, senha,"
    " captcha, código recebido), chame pedir_ajuda com o motivo em uma frase: a janela do"
    " navegador aparece para ele e a ferramenta só volta quando ele terminar. Nunca peça nem"
    " tente preencher senhas. Antes de uma ação que não dá para desfazer (pagar, finalizar"
    " compra, enviar, excluir), confirme com o usuário."
)

# Biblioteca injetada em cada chamada (a página pode ter navegado desde a anterior).
_JS_BIBLIOTECA = r"""
const __cca = {
  visivel(el) {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  },
  nome(el) {
    let t = el.getAttribute('aria-label') || '';
    if (!t && el.labels && el.labels.length) t = el.labels[0].innerText;
    if (!t && /^(button|submit|reset)$/.test(el.type || '') && el.value) t = el.value;
    if (!t) t = el.innerText || el.getAttribute('placeholder') || el.getAttribute('title')
      || el.getAttribute('alt') || el.getAttribute('name') || '';
    return t.replace(/\s+/g, ' ').trim().slice(0, 120);
  },
  tipo(el) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'a') return 'link';
    if (tag === 'select') return 'lista';
    if (tag === 'textarea') return 'campo de texto';
    if (tag === 'input') {
      if (type === 'password') return 'campo de senha';
      if (type === 'checkbox') return 'caixa de seleção';
      if (type === 'radio') return 'opção';
      if (/^(button|submit|reset|image)$/.test(type)) return 'botão';
      return 'campo de texto';
    }
    if (tag === 'button') return 'botão';
    return el.getAttribute('role') || 'item';
  },
  listar() {
    const sel = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],'
      + '[role=link],[role=checkbox],[role=tab],[role=menuitem],[onclick],[contenteditable=true]';
    const todos = Array.from(document.querySelectorAll(sel)).filter(el => __cca.visivel(el));
    document.querySelectorAll('[data-cca]').forEach(el => el.removeAttribute('data-cca'));
    const saida = [];
    todos.slice(0, 200).forEach((el, i) => {
      el.setAttribute('data-cca', String(i + 1));
      const tipo = __cca.tipo(el);
      let linha = (i + 1) + '. [' + tipo + '] ' + __cca.nome(el);
      if (el.tagName === 'A' && el.href) linha += ' -> ' + el.href.slice(0, 150);
      if (tipo === 'campo de texto' && el.value) linha += ' (valor: ' + el.value.slice(0, 80) + ')';
      if (el.type === 'checkbox' || el.type === 'radio') linha += el.checked ? ' (marcado)' : ' (desmarcado)';
      if (el.tagName === 'SELECT') {
        linha += ' (opções: ' + Array.from(el.options).slice(0, 30).map(o => o.text.trim()).join(' | ')
          + '; atual: ' + (el.selectedOptions[0] ? el.selectedOptions[0].text.trim() : '') + ')';
      }
      if (el.disabled) linha += ' (desativado)';
      saida.push(linha);
    });
    if (todos.length > 200) saida.push('… mais ' + (todos.length - 200) + ' elementos não listados; role a página.');
    return saida.join('\n');
  },
  achar(n) { return document.querySelector('[data-cca="' + n + '"]'); },
};
"""


def _script(corpo):
    """Embrulha o corpo numa função que devolve uma string JSON."""
    return "(function(){" + _JS_BIBLIOTECA + "try{" + corpo + "}catch(e){return JSON.stringify({erro:String(e)});}})()"


def _decodificar(bruto):
    """O RunScript do wx devolve o valor do JS; a gente sempre devolve um JSON
    em string, que às vezes chega entre aspas (dupla codificação)."""
    if bruto is None:
        return {}
    valor = bruto
    for _ in range(2):
        if isinstance(valor, str):
            try:
                valor = json.loads(valor)
            except ValueError:
                break
    return valor if isinstance(valor, dict) else {"texto": valor}


class JanelaNavegador(wx.Frame):
    """A janela do navegador. Fica oculta; só aparece em `pedir_ajuda`."""

    def __init__(self, navegador):
        super().__init__(None, title="Navegador do CCA", size=(1000, 720))
        self.navegador = navegador
        painel = wx.Panel(self)
        self.painel = painel
        sizer = wx.BoxSizer(wx.VERTICAL)
        # Rótulo antes dos botões e do navegador, na ordem real das janelas (NVDA/JAWS).
        self.motivo = wx.StaticText(painel, label="")
        sizer.Add(self.motivo, 0, wx.ALL, 5)
        linha = wx.BoxSizer(wx.HORIZONTAL)
        self.botao_pronto = wx.Button(painel, label="Pronto, continuar")
        self.botao_cancelar = wx.Button(painel, label="Cancelar")
        self.botao_pronto.SetName("Pronto, continuar")
        self.botao_cancelar.SetName("Cancelar")
        linha.Add(self.botao_pronto, 0, wx.RIGHT, 5)
        linha.Add(self.botao_cancelar, 0)
        self.barra = linha
        sizer.Add(linha, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 5)
        self.web = wx.html2.WebView.New(painel, backend=wx.html2.WebViewBackendEdge)
        self.web.SetName("Página")
        sizer.Add(self.web, 1, wx.EXPAND)
        painel.SetSizer(sizer)
        self.sizer = sizer
        self.botao_pronto.Bind(wx.EVT_BUTTON, lambda e: navegador.terminar_ajuda("pronto"))
        self.botao_cancelar.Bind(wx.EVT_BUTTON, lambda e: navegador.terminar_ajuda("cancelado"))
        self.Bind(wx.EVT_CLOSE, self._ao_fechar)
        tabela = wx.AcceleratorTable([
            wx.AcceleratorEntry(wx.ACCEL_CTRL, wx.WXK_RETURN, self.botao_pronto.GetId()),
        ])
        self.SetAcceleratorTable(tabela)
        self.web.Bind(wx.html2.EVT_WEBVIEW_NAVIGATING, self._navegando)
        self.web.Bind(wx.html2.EVT_WEBVIEW_LOADED, self._carregou)
        self.web.Bind(wx.html2.EVT_WEBVIEW_ERROR, self._erro)
        self.mostrar_barra(False)

    def mostrar_barra(self, ligado):
        self.motivo.Show(ligado)
        for botao in (self.botao_pronto, self.botao_cancelar):
            botao.Show(ligado)
        self.painel.Layout()

    def _ao_fechar(self, evento):
        # Fechar a janela não a destrói: vale como cancelar a ajuda e some.
        if self.navegador.ajuda_pendente():
            self.navegador.terminar_ajuda("cancelado")
        else:
            self.Hide()

    def _navegando(self, evento):
        self.navegador.navegando = True
        evento.Skip()

    def _carregou(self, evento):
        self.navegador.navegando = False
        evento.Skip()

    def _erro(self, evento):
        self.navegador.navegando = False
        self.navegador.ultimo_erro = f"{evento.GetString()} ({evento.GetURL()})"
        evento.Skip()


class Navegador:
    """Controla a janela. Os métodos `ui_*` rodam na thread da interface; os
    `async` rodam no loop do worker."""

    def __init__(self, pasta_perfil, ao_pedir_ajuda=None, ao_terminar_ajuda=None, atraso_ajuda=1500):
        self.pasta_perfil = pasta_perfil
        self._ao_pedir_ajuda = ao_pedir_ajuda or (lambda motivo, dono: None)
        self._ao_terminar_ajuda = ao_terminar_ajuda or (lambda resultado: None)
        self._atraso_ajuda = atraso_ajuda
        self.janela = None
        self.navegando = False
        self.ultimo_erro = ""
        self._ajuda = None   # concurrent.futures.Future enquanto o usuário ajuda
        self.dono = None     # sessão que está usando o navegador (há um só para todas)

    def reservar(self, dono):
        """True se `dono` pode usar o navegador; ele fica reservado até liberar."""
        if self.dono is None:
            self.dono = dono
        return self.dono is dono

    def liberar(self, dono):
        if self.dono is dono:
            if self.ajuda_pendente():
                self.terminar_ajuda("cancelado")
            self.dono = None

    # ---- ponte thread do worker -> thread da interface ----

    def _na_ui(self, funcao):
        futuro = concurrent.futures.Future()

        def rodar():
            try:
                futuro.set_result(funcao())
            except BaseException as exc:  # noqa: BLE001 - devolvido a quem chamou
                futuro.set_exception(exc)

        wx.CallAfter(rodar)
        return asyncio.wrap_future(futuro)

    # ---- thread da interface ----

    def _garantir(self):
        if self.janela is not None:
            return self.janela
        if not wx.html2.WebView.IsBackendAvailable(wx.html2.WebViewBackendEdge):
            raise RuntimeError("O WebView2 (Edge) não está instalado neste computador.")
        os.makedirs(self.pasta_perfil, exist_ok=True)
        # O perfil (cookies, logins) fica numa pasta do CCA; o WebView2 lê esta variável.
        os.environ["WEBVIEW2_USER_DATA_FOLDER"] = self.pasta_perfil
        self.janela = JanelaNavegador(self)
        return self.janela

    def ui_abrir(self, url):
        janela = self._garantir()
        self.navegando = True
        self.ultimo_erro = ""
        janela.web.LoadURL(url)

    def ui_script(self, corpo):
        janela = self._garantir()
        ok, resultado = janela.web.RunScript(_script(corpo))
        if not ok:
            raise RuntimeError("Não consegui executar o script na página: " + str(resultado))
        return _decodificar(resultado)

    def ui_pagina(self):
        janela = self._garantir()
        return janela.web.GetCurrentTitle(), janela.web.GetCurrentURL()

    def ajuda_pendente(self):
        return self._ajuda is not None and not self._ajuda.done()

    def ui_pedir_ajuda(self, motivo, futuro):
        janela = self._garantir()
        self._ajuda = futuro
        # False: o pedido é de uma sessão que não está na tela; a janela não toma o
        # foco agora e é mostrada quando o usuário for até a sessão (Alt+P).
        mostrar = self._ao_pedir_ajuda(motivo, self.dono) is not False
        janela.motivo.SetLabel(motivo)
        janela.SetTitle("Navegador do CCA: " + motivo)
        janela.mostrar_barra(True)

        def aparecer():
            if futuro.done():
                return
            janela.Show()
            janela.Raise()
            janela.web.SetFocus()

        # Dá tempo de o leitor de telas falar o motivo antes de a janela tomar o foco.
        if mostrar:
            wx.CallLater(self._atraso_ajuda, aparecer)

    def terminar_ajuda(self, resultado):
        futuro, self._ajuda = self._ajuda, None
        janela = self.janela
        if janela is not None:
            janela.mostrar_barra(False)
            janela.SetTitle("Navegador do CCA")
            janela.Hide()
        if futuro is not None and not futuro.done():
            futuro.set_result(resultado)
        self._ao_terminar_ajuda(resultado)

    def fechar(self):
        if self.ajuda_pendente():
            self.terminar_ajuda("cancelado")
        if self.janela is not None:
            self.janela.Destroy()
            self.janela = None

    def mostrar_janela(self):
        """Menu "Mostrar navegador": abre a janela à mão, por exemplo para fazer um login antes."""
        janela = self._garantir()
        janela.Show()
        janela.Raise()
        janela.web.SetFocus()

    # ---- loop do worker ----

    async def abrir(self, url):
        if "://" not in url:
            url = "https://" + url
        await self._na_ui(lambda: self.ui_abrir(url))
        await self._esperar_carga()
        return await self.resumo()

    async def _esperar_carga(self, limite=ESPERA_CARGA):
        """Espera a página terminar de carregar e dá um instante para scripts da página."""
        passos = int(limite / 0.2)
        for _ in range(passos):
            if not self.navegando:
                break
            await asyncio.sleep(0.2)
        await asyncio.sleep(0.6)

    async def resumo(self):
        titulo, url = await self._na_ui(self.ui_pagina)
        texto = f"Página: {titulo or '(sem título)'}\nEndereço: {url}"
        if self.ultimo_erro:
            texto += f"\nErro ao carregar: {self.ultimo_erro}"
        return texto

    async def ler_pagina(self, inicio=0):
        dados = await self._na_ui(lambda: self.ui_script(
            "return JSON.stringify({texto: document.body ? document.body.innerText : ''});"))
        if dados.get("erro"):
            return "Erro na página: " + dados["erro"]
        texto = str(dados.get("texto") or "")
        inicio = max(0, int(inicio or 0))
        trecho = texto[inicio:inicio + LIMITE_TEXTO]
        saida = await self.resumo() + "\n\n" + (trecho or "(a página não tem texto)")
        if inicio + LIMITE_TEXTO < len(texto):
            saida += f"\n\n[Texto cortado: {len(texto)} caracteres no total. Chame ler_pagina com inicio={inicio + LIMITE_TEXTO} para continuar.]"
        return saida

    async def listar_elementos(self):
        dados = await self._na_ui(lambda: self.ui_script("return JSON.stringify({texto: __cca.listar()});"))
        if dados.get("erro"):
            return "Erro na página: " + dados["erro"]
        return (await self.resumo()) + "\n\n" + (dados.get("texto") or "(nenhum elemento interativo visível)")

    async def clicar(self, numero):
        n = int(numero)
        dados = await self._na_ui(lambda: self.ui_script(
            f"const el = __cca.achar({n}); if (!el) return JSON.stringify({{erro: 'Elemento {n} não encontrado; chame listar_elementos de novo.'}});"
            "const nome = __cca.nome(el); el.scrollIntoView({block: 'center'}); el.click();"
            "return JSON.stringify({texto: nome});"))
        if dados.get("erro"):
            return dados["erro"]
        await asyncio.sleep(0.8)   # tempo de uma navegação começar
        await self._esperar_carga()
        return f"Cliquei em: {dados.get('texto') or n}\n" + await self.resumo()

    async def preencher(self, numero, texto):
        n = int(numero)
        valor = json.dumps(str(texto))
        dados = await self._na_ui(lambda: self.ui_script(
            f"const el = __cca.achar({n}); if (!el) return JSON.stringify({{erro: 'Elemento {n} não encontrado; chame listar_elementos de novo.'}});"
            "const tipo = (el.getAttribute('type') || '').toLowerCase();"
            "if (tipo === 'password') return JSON.stringify({erro: 'Campo de senha: não preencho senhas. Use pedir_ajuda para o usuário digitar.'});"
            f"const valor = {valor};"
            "el.scrollIntoView({block: 'center'}); el.focus();"
            "if (el.tagName === 'SELECT') {"
            "  const op = Array.from(el.options).find(o => o.text.trim() === valor || o.value === valor);"
            "  if (!op) return JSON.stringify({erro: 'Opção não encontrada: ' + valor});"
            "  el.value = op.value;"
            "} else if (tipo === 'checkbox' || tipo === 'radio') {"
            "  const quer = !/^(false|0|nao|não|desmarcado)$/i.test(valor);"
            "  if (el.checked !== quer) el.click();"
            "} else if (el.isContentEditable) {"
            "  el.innerText = valor;"
            "} else {"
            "  const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;"
            "  Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, valor);"
            "}"
            "el.dispatchEvent(new Event('input', {bubbles: true}));"
            "el.dispatchEvent(new Event('change', {bubbles: true}));"
            "return JSON.stringify({texto: __cca.nome(el)});"))
        if dados.get("erro"):
            return dados["erro"]
        return f"Preenchi: {dados.get('texto') or n}"

    async def rolar(self, direcao="baixo"):
        destino = {"baixo": "window.innerHeight * 0.85", "cima": "-window.innerHeight * 0.85",
                   "inicio": None, "fim": None}.get(direcao, "window.innerHeight * 0.85")
        if direcao == "inicio":
            corpo = "window.scrollTo(0, 0);"
        elif direcao == "fim":
            corpo = "window.scrollTo(0, document.documentElement.scrollHeight);"
        else:
            corpo = f"window.scrollBy(0, {destino});"
        await self._na_ui(lambda: self.ui_script(
            corpo + "return JSON.stringify({texto: String(Math.round(window.scrollY))});"))
        await asyncio.sleep(0.3)
        return "Rolei a página (" + direcao + ")."

    async def pedir_ajuda(self, motivo):
        futuro = concurrent.futures.Future()
        await self._na_ui(lambda: self.ui_pedir_ajuda(motivo, futuro))
        resultado = await asyncio.wrap_future(futuro)
        await self._esperar_carga(5)
        if resultado == "pronto":
            return "O usuário terminou.\n" + await self.resumo()
        return "O usuário cancelou: ele não vai fazer essa etapa. Não insista."


def criar_servidor(navegador, dono=None):
    """Servidor MCP do SDK com as ferramentas do navegador interno."""
    from claude_agent_sdk import create_sdk_mcp_server, tool

    def resposta(texto):
        return {"content": [{"type": "text", "text": texto}]}

    def erro(exc):
        return {"content": [{"type": "text", "text": f"Erro no navegador interno: {exc}"}], "is_error": True}

    def ocupado():
        if navegador.reservar(dono):
            return None
        return {"content": [{"type": "text", "text": "O navegador interno está em uso por outra sessão do CCA."
                             " Siga sem ele ou avise o usuário e tente depois."}], "is_error": True}

    @tool("abrir", "Abre um endereço no navegador interno e espera a página carregar.", {"url": str})
    async def abrir(args):
        if recusa := ocupado():
            return recusa
        try:
            return resposta(await navegador.abrir(args["url"]))
        except Exception as exc:  # noqa: BLE001
            return erro(exc)

    @tool("ler_pagina", "Lê o texto da página atual do navegador interno. Para páginas longas,"
          " use 'inicio' (posição do caractere) para continuar de onde parou.", {"inicio": int})
    async def ler_pagina(args):
        if recusa := ocupado():
            return recusa
        try:
            return resposta(await navegador.ler_pagina(args.get("inicio", 0)))
        except Exception as exc:  # noqa: BLE001
            return erro(exc)

    @tool("listar_elementos", "Lista links, botões e campos visíveis da página, cada um com um número"
          " para usar em clicar e preencher. Os números mudam a cada chamada.", {})
    async def listar_elementos(args):
        if recusa := ocupado():
            return recusa
        try:
            return resposta(await navegador.listar_elementos())
        except Exception as exc:  # noqa: BLE001
            return erro(exc)

    @tool("clicar", "Clica no elemento de número N da última listar_elementos e espera a página.",
          {"numero": int})
    async def clicar(args):
        if recusa := ocupado():
            return recusa
        try:
            return resposta(await navegador.clicar(args["numero"]))
        except Exception as exc:  # noqa: BLE001
            return erro(exc)

    @tool("preencher", "Preenche o campo de número N (da última listar_elementos). Em listas, passe o texto"
          " da opção; em caixas de seleção, 'sim' ou 'não'. Não preenche senhas.",
          {"numero": int, "texto": str})
    async def preencher(args):
        if recusa := ocupado():
            return recusa
        try:
            return resposta(await navegador.preencher(args["numero"], args["texto"]))
        except Exception as exc:  # noqa: BLE001
            return erro(exc)

    @tool("rolar", "Rola a página: 'baixo', 'cima', 'inicio' ou 'fim'.", {"direcao": str})
    async def rolar(args):
        if recusa := ocupado():
            return recusa
        try:
            return resposta(await navegador.rolar(args.get("direcao", "baixo")))
        except Exception as exc:  # noqa: BLE001
            return erro(exc)

    @tool("pedir_ajuda", "Mostra a janela do navegador ao usuário para ele fazer algo que só ele pode"
          " (login, senha, captcha, código). Diga o motivo em uma frase. Só volta quando ele terminar.",
          {"motivo": str})
    async def pedir_ajuda(args):
        if recusa := ocupado():
            return recusa
        try:
            return resposta(await navegador.pedir_ajuda(args["motivo"]))
        except Exception as exc:  # noqa: BLE001
            return erro(exc)

    return create_sdk_mcp_server(
        name=NOME_SERVIDOR, version="1.0.0",
        tools=[abrir, ler_pagina, listar_elementos, clicar, preencher, rolar, pedir_ajuda])

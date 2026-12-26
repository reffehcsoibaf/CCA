"""Fala pela acessibilidade do Windows (UI Automation), para o Narrador.

O Narrador não tem uma biblioteca de fala como o NVDA e o JAWS: o app dispara um aviso
(UiaRaiseNotificationEvent) e o leitor de telas que estiver escutando fala o texto. O aviso
precisa partir de um provedor do próprio app (o provedor genérico da janela aceita a chamada,
mas o aviso não chega a ninguém); por isso há aqui um IRawElementProviderSimple mínimo, em ctypes,
que a janela entrega quando o Windows pergunta por ele (WM_GETOBJECT). Sem essa entrega, o
UiaRaiseNotificationEvent falha com violação de acesso quando há um leitor escutando.
"""
import ctypes
import os
from ctypes import wintypes

_OUTROS = 4                    # NotificationKind_Other
_IMPORTANTE_SO_ESTA = 1        # interrompe: ImportantMostRecent
_EM_FILA = 2                   # NotificationProcessing_All
_E_NOINTERFACE = -2147467262   # 0x80004002
_WM_GETOBJECT = 0x3D
_WM_NCDESTROY = 0x82
_RAIZ_UIA = -25                # UiaRootObjectId
_LRESULT = ctypes.c_ssize_t
_SUBCLASSPROC = ctypes.WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                   wintypes.LPARAM, ctypes.c_size_t, ctypes.c_size_t)
_INTERFACES = (  # IUnknown e IRawElementProviderSimple, na ordem de bytes do GUID
    bytes.fromhex("0000000000000000c000000000000046"),
    bytes.fromhex("d168ddd6fd86324386669abedea2d24c"),
)


class Saida:
    """Mesma interface das saídas do accessible_output2: is_active e speak."""

    def __init__(self):
        self.janela = None     # janela principal, usada quando o app não tem janela ativa
        self._provedores = {}  # janela: (ponteiro, referências)
        self._antigos = []     # de janelas fechadas; o Windows ainda pode usar o objeto
        self._uia = ctypes.OleDLL("UIAutomationCore")
        self._ole = ctypes.WinDLL("oleaut32")
        self._user = ctypes.WinDLL("user32")
        self._user.GetActiveWindow.restype = wintypes.HWND
        self._user.GetForegroundWindow.restype = wintypes.HWND
        self._ole.SysAllocString.restype = ctypes.c_void_p
        self._ole.SysAllocString.argtypes = [wintypes.LPCWSTR]
        self._ole.SysFreeString.argtypes = [ctypes.c_void_p]
        self._uia.UiaHostProviderFromHwnd.argtypes = [wintypes.HWND, ctypes.c_void_p]
        self._uia.UiaRaiseNotificationEvent.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
        self._uia.UiaReturnRawElementProvider.restype = _LRESULT
        self._uia.UiaReturnRawElementProvider.argtypes = [
            wintypes.HWND, wintypes.WPARAM, wintypes.LPARAM, ctypes.c_void_p]
        self._comctl = ctypes.WinDLL("comctl32")
        self._comctl.SetWindowSubclass.argtypes = [
            wintypes.HWND, _SUBCLASSPROC, ctypes.c_size_t, ctypes.c_size_t]
        self._comctl.RemoveWindowSubclass.argtypes = [wintypes.HWND, _SUBCLASSPROC, ctypes.c_size_t]
        self._comctl.DefSubclassProc.restype = _LRESULT
        self._comctl.DefSubclassProc.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self._tratador = _SUBCLASSPROC(self._mensagem)

    def is_active(self):
        """Há alguém escutando os avisos de acessibilidade (o Narrador, por exemplo)."""
        return bool(self._uia["UiaClientsAreListening"]())

    def _janela_atual(self):
        # Um diálogo aberto é a janela ativa: o aviso sai dele.
        return self._user.GetActiveWindow() or self.janela

    def _mensagem(self, hwnd, msg, wparam, lparam, ident, dados):
        if hwnd in self._provedores:
            if msg == _WM_GETOBJECT and ctypes.c_int32(lparam & 0xFFFFFFFF).value == _RAIZ_UIA:
                return self._uia.UiaReturnRawElementProvider(
                    hwnd, wparam, lparam, self._provedores[hwnd][0])
            if msg == _WM_NCDESTROY:
                self._uia.UiaReturnRawElementProvider(hwnd, 0, 0, None)
                self._comctl.RemoveWindowSubclass(hwnd, self._tratador, 1)
                self._antigos.append(self._provedores.pop(hwnd))
        return self._comctl.DefSubclassProc(hwnd, msg, wparam, lparam)

    def _provedor(self, hwnd):
        """Ponteiro do provedor da janela, ou None se ela não puder entregá-lo (só a linha
        de execução dona da janela consegue)."""
        if hwnd not in self._provedores:
            provedor = _criar_provedor(self._uia, hwnd)
            if not self._comctl.SetWindowSubclass(hwnd, self._tratador, 1, 0):
                return None
            self._provedores[hwnd] = provedor
        return self._provedores[hwnd][0]

    def speak(self, text, interrupt=False):
        hwnd = self._janela_atual()
        provedor = self._provedor(hwnd) if hwnd else None
        if not provedor:
            return
        texto = self._ole.SysAllocString(text)
        ident = self._ole.SysAllocString("CCA-%d" % os.getpid())
        try:
            self._uia.UiaRaiseNotificationEvent(
                provedor, _OUTROS, _IMPORTANTE_SO_ESTA if interrupt else _EM_FILA, texto, ident)
        finally:
            self._ole.SysFreeString(texto)
            self._ole.SysFreeString(ident)


def _criar_provedor(uia, hwnd):
    """Objeto COM com a tabela de métodos montada à mão. Devolve (ponteiro, referências), que
    ficam guardados até o app fechar, porque o Windows pode continuar usando o objeto."""
    HRESULT, PTR = ctypes.c_long, ctypes.c_void_p
    ULONG = ctypes.c_ulong

    def consultar(this, iid, saida):
        ok = ctypes.string_at(iid, 16) in _INTERFACES
        ctypes.cast(saida, ctypes.POINTER(PTR))[0] = this if ok else None
        return 0 if ok else _E_NOINTERFACE

    def referencia(this):
        return 1

    def opcoes(this, saida):
        ctypes.cast(saida, ctypes.POINTER(ctypes.c_int))[0] = 2  # ProviderOptions_ServerSideProvider (1 é o lado do cliente)
        return 0

    def padrao(this, ident, saida):
        ctypes.cast(saida, ctypes.POINTER(PTR))[0] = None
        return 0

    def propriedade(this, ident, saida):
        ctypes.memset(saida, 0, 8 + 2 * ctypes.sizeof(PTR))  # VARIANT vazio
        return 0

    def hospedeiro(this, saida):
        return uia["UiaHostProviderFromHwnd"](wintypes.HWND(hwnd), PTR(saida))

    metodos = [
        ctypes.WINFUNCTYPE(HRESULT, PTR, PTR, PTR)(consultar),
        ctypes.WINFUNCTYPE(ULONG, PTR)(referencia),
        ctypes.WINFUNCTYPE(ULONG, PTR)(referencia),
        ctypes.WINFUNCTYPE(HRESULT, PTR, PTR)(opcoes),
        ctypes.WINFUNCTYPE(HRESULT, PTR, ctypes.c_int, PTR)(padrao),
        ctypes.WINFUNCTYPE(HRESULT, PTR, ctypes.c_int, PTR)(propriedade),
        ctypes.WINFUNCTYPE(HRESULT, PTR, PTR)(hospedeiro),
    ]
    tabela = (PTR * len(metodos))(*[ctypes.cast(m, PTR) for m in metodos])
    objeto = PTR(ctypes.addressof(tabela))
    return ctypes.addressof(objeto), (metodos, tabela, objeto)

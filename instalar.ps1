# Janela de instalacao do CCA (chamada pelo abrir.cmd quando falta o Python ou os pacotes).
# Modo 'python': baixa uma copia do Python so para o CCA (sem administrador, sem mexer no PATH)
#                e instala nela o wxPython, o claude-agent-sdk e o accessible_output2.
# Modo 'pacotes': instala esses pacotes no Python informado em -PythonExe.
# Codigo de saida: 0 = instalado, 1 = a pessoa cancelou, 2 = deu erro.
param(
    [ValidateSet('python', 'pacotes')][string]$Modo = 'python',
    [string]$PythonExe = '',
    [string]$Pasta = (Join-Path $env:LOCALAPPDATA 'CCA'),
    [switch]$Automatico,
    [string]$UrlPython = 'https://www.python.org/ftp/python/3.13.5/python-3.13.5-embed-amd64.zip',
    [string]$HashPython = '7d2650fd9d1b9d002d4a315d5f354247fd6a44f30517c7ef577b08f57a0fb6d9'
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
Add-Type -Namespace CCA -Name Janela -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool SetForegroundWindow(System.IntPtr h);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern void keybd_event(byte v, byte s, uint f, System.UIntPtr e);
'@
# Traz a janela para a frente e com o foco (o Windows nega isso a quem foi aberto por um console;
# apertar e soltar Alt antes libera). Assim o leitor de tela anuncia a janela sozinho.
function TrazerParaFrente {
    try {
        [CCA.Janela]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero)
        [CCA.Janela]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
        $form.Activate()
        [void][CCA.Janela]::SetForegroundWindow($form.Handle)
    } catch { }
}

$pastaPython = Join-Path $Pasta 'python'
$log = Join-Path $Pasta 'instalacao.log'
New-Item -ItemType Directory -Force -Path $Pasta | Out-Null
$script:cancelado = $false
$script:nvdaTipo = $null
$script:processo = $null
$script:pronto = $false
$script:instalando = $false
$script:falhou = $false
$script:ultimoTamanho = -1

if ($Modo -eq 'python') {
    $texto = "O CCA precisa do Python 3.10 ou mais novo, e este computador não tem. " +
        "Posso baixar e instalar uma cópia do Python só para o CCA, na pasta $pastaPython, " +
        "com o wxPython, o claude-agent-sdk e o accessible_output2. " +
        "Não precisa ser administrador e não altera o resto do sistema. " +
        "Precisa de internet; o download é de cerca de 200 MB e leva alguns minutos. " +
        "Pressione Instalar para começar."
} else {
    $texto = "O Python em $PythonExe não tem o wxPython ou o claude-agent-sdk, que o CCA usa. " +
        "Posso instalá-los agora. Precisa de internet; o download é de cerca de 200 MB e leva alguns minutos. " +
        "Pressione Instalar para começar."
}

# Janela: o rotulo vem primeiro (leitor de tela le na ordem de criacao), depois o andamento e os botoes.
$form = New-Object System.Windows.Forms.Form
$form.Text = 'Instalar o CCA'
$form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.MinimizeBox = $false
$form.ClientSize = New-Object System.Drawing.Size(580, 380)
$form.Font = New-Object System.Drawing.Font('Segoe UI', 10)
$form.ShowInTaskbar = $true

$rotulo = New-Object System.Windows.Forms.Label
$rotulo.Text = $texto
$rotulo.Location = New-Object System.Drawing.Point(12, 12)
$rotulo.Size = New-Object System.Drawing.Size(556, 120)
$rotulo.AccessibleName = 'Explicação'
$form.Controls.Add($rotulo)

$barra = New-Object System.Windows.Forms.ProgressBar
$barra.Minimum = 0
$barra.Maximum = 100
$barra.Location = New-Object System.Drawing.Point(12, 138)
$barra.Size = New-Object System.Drawing.Size(556, 22)
$barra.AccessibleName = 'Progresso da instalação'
$form.Controls.Add($barra)

$rotuloAndamento = New-Object System.Windows.Forms.Label
$rotuloAndamento.Text = '&Andamento:'
$rotuloAndamento.Location = New-Object System.Drawing.Point(12, 170)
$rotuloAndamento.Size = New-Object System.Drawing.Size(556, 22)
$form.Controls.Add($rotuloAndamento)

$andamento = New-Object System.Windows.Forms.TextBox
$andamento.Multiline = $true
$andamento.ReadOnly = $true
$andamento.ScrollBars = 'Vertical'
$andamento.Location = New-Object System.Drawing.Point(12, 194)
$andamento.Size = New-Object System.Drawing.Size(556, 130)
$andamento.AccessibleName = 'Andamento'
$form.Controls.Add($andamento)

$botaoInstalar = New-Object System.Windows.Forms.Button
$botaoInstalar.Text = '&Instalar'
$botaoInstalar.Location = New-Object System.Drawing.Point(352, 335)
$botaoInstalar.Size = New-Object System.Drawing.Size(100, 32)
$form.Controls.Add($botaoInstalar)

$botaoCancelar = New-Object System.Windows.Forms.Button
$botaoCancelar.Text = '&Cancelar'
$botaoCancelar.Location = New-Object System.Drawing.Point(468, 335)
$botaoCancelar.Size = New-Object System.Drawing.Size(100, 32)
$form.Controls.Add($botaoCancelar)

$form.AcceptButton = $botaoInstalar
$form.CancelButton = $botaoCancelar

# Fala direto pelo leitor de tela (NVDA pela DLL de controle, JAWS pelo COM), porque a
# notificacao de UIA nao e falada por todos. O texto tambem fica na caixa e no log.
$script:jaws = $null
function Falar([string]$texto) {
    if ($env:CCA_SEM_FALA) { return }   # testes: nao fala no leitor de tela
    try {
        $dll = if ([Environment]::Is64BitProcess) { 'nvdaControllerClient64.dll' } else { 'nvdaControllerClient32.dll' }
        $caminho = Join-Path $PSScriptRoot "lib\$dll"
        if (-not $script:nvdaTipo -and (Test-Path $caminho)) {
            $script:nvdaTipo = Add-Type -PassThru -Name ("Nvda" + [guid]::NewGuid().ToString('N')) -Namespace CCA -MemberDefinition (
                '[System.Runtime.InteropServices.DllImport(@"' + $caminho + '", CharSet=System.Runtime.InteropServices.CharSet.Unicode)] public static extern int nvdaController_speakText(string t);' +
                '[System.Runtime.InteropServices.DllImport(@"' + $caminho + '")] public static extern int nvdaController_testIfRunning();' +
                '[System.Runtime.InteropServices.DllImport(@"' + $caminho + '")] public static extern int nvdaController_cancelSpeech();')
        }
        if ($script:nvdaTipo -and $script:nvdaTipo::nvdaController_testIfRunning() -eq 0) {
            [void]$script:nvdaTipo::nvdaController_cancelSpeech()
            [void]$script:nvdaTipo::nvdaController_speakText($texto)
            return
        }
    } catch { }
    try {
        if (-not $script:jaws -and (Get-Process -Name jfw -ErrorAction SilentlyContinue)) {
            $script:jaws = New-Object -ComObject FreedomSci.JawsApi
        }
        if ($script:jaws) { [void]$script:jaws.SayString($texto, $true) }
    } catch { }
}

# Barra de progresso: so avanca. O leitor de tela anuncia a porcentagem (NVDA: bipes ou fala,
# conforme Configuracoes > Apresentacao de objetos > Saida da barra de progresso).
function Progresso([double]$valor) {
    $v = [int][math]::Min(100, [math]::Max(0, [math]::Round($valor)))
    if ($v -gt $barra.Value) {
        $antes = $barra.Value
        $barra.Value = $v
        # Bipe curto cuja altura sobe com a porcentagem (como o NVDA faz nas barras de progresso).
        if (-not $env:CCA_SEM_FALA) { try { [Console]::Beep([int](110 * [math]::Pow(2, $v / 25.0)), 40) } catch { } }
        # Fala a cada 10%, para quem usa leitor de tela nao ficar no silencio.
        if ([math]::Floor($v / 10) -gt [math]::Floor($antes / 10) -and $v -lt 100) { Falar "$($v) por cento." }
    }
}

function Dizer([string]$mensagem) {
    if ($script:cancelado) { throw 'cancelado' }
    # So as etapas sao faladas (linhas de detalhe comecam com espaco e ficam so na caixa).
    if ($mensagem -notmatch '^\s') {
        if ($barra.Value -gt 0 -and $barra.Value -lt 100) { Falar "$mensagem $($barra.Value) por cento." } else { Falar $mensagem }
    }
    $andamento.AppendText($mensagem + "`r`n")
    Add-Content -Path $log -Value ("{0:HH:mm:ss} {1}" -f (Get-Date), $mensagem) -Encoding UTF8
    try {
        $andamento.AccessibilityObject.RaiseAutomationNotification(
            [System.Windows.Forms.Automation.AutomationNotificationKind]::Other,
            [System.Windows.Forms.Automation.AutomationNotificationProcessing]::All,
            $mensagem) | Out-Null
    } catch { }
    [System.Windows.Forms.Application]::DoEvents()
}

function Esperar($processo, [scriptblock]$aoPassar) {
    $script:processo = $processo
    $handle = $processo.Handle   # guarda o handle para o ExitCode funcionar
    $ultimo = Get-Date
    while (-not $processo.HasExited) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 150
        if ($script:cancelado) {
            try { & taskkill.exe /T /F /PID $processo.Id | Out-Null } catch { }
            throw 'cancelado'
        }
        if ($aoPassar -and ((Get-Date) - $ultimo).TotalSeconds -ge 4) {
            $ultimo = Get-Date
            & $aoPassar
        }
    }
    $processo.WaitForExit()
    $script:processo = $null
    return $processo.ExitCode
}

function Baixar([string]$url, [string]$destino, [string]$nome, [double]$de, [double]$ate, [double]$esperado) {
    Dizer "Baixando $nome..."
    $p = Start-Process -FilePath 'curl.exe' -ArgumentList @('-L', '--fail', '--silent', '--show-error', '-o', "`"$destino`"", $url) `
        -WindowStyle Hidden -PassThru -RedirectStandardError "$destino.err"
    $script:ultimoTamanho = -1
    $codigo = Esperar $p {
        if (Test-Path $destino) {
            $mb = [math]::Floor((Get-Item $destino).Length / 1MB)
            Progresso ($de + ($ate - $de) * [math]::Min(1, (Get-Item $destino).Length / $esperado))
            if ($mb -ne $script:ultimoTamanho) { $script:ultimoTamanho = $mb; Dizer "  $mb MB baixados" }
        }
    }
    if ($codigo -ne 0) {
        $erro = ''
        if (Test-Path "$destino.err") { $erro = (Get-Content "$destino.err" -Raw) }
        throw "Não consegui baixar $nome (curl saiu com $codigo). $erro"
    }
    Remove-Item "$destino.err" -ErrorAction SilentlyContinue
}

function RodarPip([string]$python, [string[]]$pacotes, [string]$descricao, [double]$de, [double]$ate) {
    Dizer $descricao
    $saida = Join-Path $Pasta 'pip.txt'
    $erro = Join-Path $Pasta 'pip-erro.txt'
    $argumentos = @('-m', 'pip', 'install', '--disable-pip-version-check', '--no-warn-script-location', '--progress-bar', 'off') + $pacotes
    $p = Start-Process -FilePath $python -ArgumentList $argumentos -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $saida -RedirectStandardError $erro
    $vistas = @{}
    $inicioPip = Get-Date
    $codigo = Esperar $p {
        # O pip nao informa a porcentagem: avanca pelas linhas vistas e, no minimo, pelo tempo decorrido.
        $porTempo = 0.9 * (1 - [math]::Exp(-((Get-Date) - $inicioPip).TotalSeconds / 120))
        Progresso ($de + ($ate - $de) * [math]::Max($porTempo, [math]::Min(0.95, $vistas.Count / 12)))
        if (Test-Path $saida) {
            foreach ($linha in (Get-Content $saida -ErrorAction SilentlyContinue)) {
                if ($linha -match '^(Collecting|Downloading|Installing collected|Successfully)' -and -not $vistas.ContainsKey($linha)) {
                    $vistas[$linha] = $true
                    Progresso ($de + ($ate - $de) * [math]::Min(0.95, $vistas.Count / 12))
                    $curta = if ($linha.Length -gt 90) { $linha.Substring(0, 90) } else { $linha }
                    Dizer "  $curta"
                }
            }
        }
    }
    if ($codigo -ne 0) {
        $detalhe = ''
        if (Test-Path $erro) { $detalhe = (Get-Content $erro -Tail 6 -ErrorAction SilentlyContinue) -join ' ' }
        throw "O pip falhou (código $codigo). $detalhe"
    }
}

function Instalar {
    if ($Modo -eq 'python') {
        $zip = Join-Path $Pasta 'python-embutido.zip'
        Baixar $UrlPython $zip 'o Python (cerca de 11 MB)' 0 8 11400000
        $hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
        if ($hash -ne $HashPython) { throw 'O arquivo do Python baixado não confere com o esperado (SHA-256). Tente de novo mais tarde.' }
        Progresso 8
        Dizer 'Extraindo o Python...'
        if (Test-Path $pastaPython) {
            if ((Split-Path $pastaPython -Leaf) -ne 'python') { throw 'Pasta inesperada.' }
            Remove-Item $pastaPython -Recurse -Force
        }
        Expand-Archive -Path $zip -DestinationPath $pastaPython -Force
        Remove-Item $zip -ErrorAction SilentlyContinue
        $pth = Get-ChildItem -Path $pastaPython -Filter '*._pth' | Select-Object -First 1
        if (-not $pth) { throw 'Não achei o arquivo ._pth do Python embutido.' }
        $zipNome = $pth.Name -replace '\._pth$', '.zip'
        Set-Content -Path $pth.FullName -Value @($zipNome, '.', 'import site') -Encoding ASCII
        $python = Join-Path $pastaPython 'python.exe'
        $getpip = Join-Path $Pasta 'get-pip.py'
        Progresso 12
        Baixar 'https://bootstrap.pypa.io/get-pip.py' $getpip 'o instalador do pip' 12 14 2300000
        Progresso 14
        Dizer 'Instalando o pip...'
        $p = Start-Process -FilePath $python -ArgumentList @("`"$getpip`"", '--no-warn-script-location') -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $Pasta 'getpip.txt') -RedirectStandardError (Join-Path $Pasta 'getpip-erro.txt')
        $codigo = Esperar $p $null
        Remove-Item $getpip -ErrorAction SilentlyContinue
        if ($codigo -ne 0) { throw "Não consegui instalar o pip (código $codigo)." }
        $inicioPip = 20
    } else {
        $python = $PythonExe
        $inicioPip = 3
    }
    Progresso $inicioPip
    RodarPip $python @('wxPython', 'claude-agent-sdk') 'Instalando o wxPython e o claude-agent-sdk (a parte mais demorada)...' $inicioPip 93
    try {
        RodarPip $python @('accessible_output2') 'Instalando o accessible_output2 (fala do leitor de tela)...' 93 97
    } catch {
        if ("$_" -eq 'cancelado') { throw }
        Dizer 'Não consegui instalar o accessible_output2. O CCA abre, mas sem a fala automática. Dá para instalar depois.'
    }
    Progresso 97
    Dizer 'Conferindo a instalação...'
    $p = Start-Process -FilePath $python -ArgumentList @('-c', '"import wx, claude_agent_sdk"') -WindowStyle Hidden -PassThru
    if ((Esperar $p $null) -ne 0) { throw 'A instalação terminou, mas o wxPython ou o claude-agent-sdk não abriram.' }
}

function Comecar {
    $botaoInstalar.Enabled = $false
    $script:instalando = $true
    $andamento.Focus() | Out-Null
    try {
        Instalar
        $script:pronto = $true
        $barra.Value = 100
        Dizer 'Pronto. A instalação terminou.'
        [System.Media.SystemSounds]::Asterisk.Play()
        Falar 'Pressione Enter para abrir o CCA.'
        Start-Sleep -Milliseconds 2500
        $script:instalando = $false
        if ($Automatico) { $form.Close(); return }
        $botaoInstalar.Text = '&Abrir o CCA'
        $botaoInstalar.Enabled = $true
        $botaoCancelar.Text = '&Fechar'
        $botaoInstalar.Focus() | Out-Null
    } catch {
        $script:instalando = $false
        if ("$_" -eq 'cancelado') { $form.Close(); return }
        $script:cancelado = $false
        Dizer ("Erro: " + $_.Exception.Message)
        Dizer "Os detalhes estão em $log"
        if ($Automatico) { $script:falhou = $true; $form.Close(); return }
        [System.Media.SystemSounds]::Hand.Play()
        $botaoInstalar.Text = '&Tentar de novo'
        $botaoInstalar.Enabled = $true
        $botaoCancelar.Text = '&Fechar'
        $botaoInstalar.Focus() | Out-Null
    }
}

$botaoInstalar.Add_Click({
    if ($script:pronto) { $form.Close() } else { Comecar }
})
$botaoCancelar.Add_Click({
    $script:cancelado = $true
    if (-not $script:instalando) { $form.Close() }
})
$form.Add_FormClosing({
    param($remetente, $e)
    if ($script:instalando) { $script:cancelado = $true; $e.Cancel = $true }
    elseif (-not $script:pronto -and -not $script:falhou) { $script:cancelado = $true }
})
if ($Automatico) {
    $form.Add_Shown({ TrazerParaFrente; Comecar })
} else {
    $form.Add_Shown({ TrazerParaFrente; $botaoInstalar.Focus() | Out-Null })
}

[void]$form.ShowDialog()
if ($script:pronto) { exit 0 }
if ($script:falhou) { exit 2 }
exit 1

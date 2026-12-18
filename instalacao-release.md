<!-- instalacao -->
## Como instalar e abrir

O CCA (Claude Code Acessível) é uma janela leve para usar o Claude Code com leitor de tela. Precisa de Windows e de uma conta Claude. O Python é instalado pelo próprio app, se faltar.

1. Baixe o arquivo **CCA-Setup.exe** e execute. Ele extrai o CCA em `%LOCALAPPDATA%\CCA\app`, sem janela, e abre o CCA. Como o arquivo não é assinado, o Windows pode avisar ("O Windows protegeu o computador"): use "Mais informações" e depois "Executar assim mesmo".
2. Se o computador não tiver o Python 3.10 ou mais novo, ou se faltarem o wxPython e o claude-agent-sdk, abre a janela "Instalar o CCA". Pressione o botão Instalar: ela baixa e instala tudo sozinha (precisa de internet, cerca de 200 MB, alguns minutos, sem administrador) e abre o CCA no fim. Se você já tiver o Python, pode instalá-lo você mesmo, em python.org, marcando "Add Python to PATH".
3. Na primeira vez, use o menu Conta, Entrar na conta Claude. O login é o oficial da Anthropic; o app nunca vê sua senha.

Para abrir de novo depois, use o `abrir.cmd` da pasta `%LOCALAPPDATA%\CCA\app`. Para atualizar, use em Ajuda, Verificar atualizações: o arquivo `CCA-{versao}-atualizacao.zip` é só para o atualizador do app; você não precisa baixá-lo.

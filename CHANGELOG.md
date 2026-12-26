# Registro de mudanças

Versões no formato `ano.mês.dia.dígito` (o dígito começa em 0 e sobe se houver mais de uma versão no mesmo dia), o mesmo padrão do TeleZapp. Mais novas primeiro.

Cada versão é publicada como release no GitHub, sempre marcada como Latest. A tag e o título da release são o próprio número. O número também fica em `VERSION` no `formatting.py` e aparece no título da janela.

## 2026.12.26.1

A fila de mensagens agendadas agora dispara em todas as sessões ao mesmo tempo quando o limite volta. Antes saía uma mensagem de cada vez no app inteiro, e as outras sessões esperavam a primeira terminar de responder. Dentro de cada sessão as mensagens continuam saindo em ordem, e uma sessão ocupada ou esperando permissão não segura as demais.

Corrigido: ao dar Enter, o leitor de telas não lê mais uma mensagem antiga da conversa. Isso acontecia quando havia um item marcado na lista; agora, depois do Enter, ele fala só as ações.

Corrigido: quando a versão nova está publicada sem o arquivo de atualização, a janela agora diz isso, em vez de informar que a sua cópia é de desenvolvimento.

## 2026.12.26.0

A fala automática agora funciona também com o Narrador do Windows. Sem o NVDA nem o JAWS rodando, as etapas, as perguntas, o "Pronto" e os demais avisos saem pelo aviso de acessibilidade do Windows, que o Narrador fala. Não precisa instalar nem configurar nada.

O Narrador costuma falar esses avisos só com o CCA em primeiro plano; com outra janela na frente, os sons de aviso continuam. Com o NVDA ou o JAWS, nada muda.

## 2026.12.25.0

Várias sessões ao mesmo tempo. Trocar de sessão, ou abrir uma nova com Ctrl+N, não interrompe mais a resposta em andamento: cada sessão tem o próprio Claude Code e continua trabalhando em segundo plano. Antes, a troca desconectava e a resposta se perdia.

Ao voltar para uma sessão que está trabalhando, o CCA fala há quanto tempo ela está respondendo e qual foi a última ação, e o título da janela mostra essa ação.

Alt+R abre o andamento das sessões: uma lista com as sessões abertas e um campo de detalhes; Enter vai para a sessão escolhida. Alt+P leva até a sessão que está esperando uma permissão ou resposta sua.

As sessões em segundo plano não falam cada passo: avisam quando terminam, quando dão erro ou quando precisam de você. Quando uma delas termina, o processo dela é encerrado, e um comando que o Claude tenha deixado rodando nela para junto.

Também: a fila de mensagens agendadas envia na sessão certa sem tirar você da que está na tela; o navegador interno é usado por uma sessão de cada vez; o CCA avisa quando duas sessões trabalham na mesma pasta e pede confirmação para fechar enquanto alguma está trabalhando. O limite de uso é um só para todas.

## 2026.12.22.0

Corrigido: ao fim da compactação da conversa, o leitor de tela falava de novo a última resposta inteira (com "Ler a resposta inteira" ligado). Agora o CCA só lê uma resposta que acabou de chegar.

Menos mensagens em inglês. Os modelos 5.6 passaram a escrever em inglês, com frequência, a descrição dos comandos que o leitor de tela fala. O CCA agora pede ao Claude, ao abrir a conversa, que escreva em português as descrições, os avisos de andamento, as perguntas e os pedidos a subagentes. As ações das ferramentas ToolSearch, TaskStop e ListAgents também passaram a ser faladas em português.

## 2026.12.21.0

Modelos novos aparecem sozinhos. A lista de modelos vem do Claude Code que acompanha o pacote `claude-agent-sdk`, e o pacote antigo não conhecia o Opus 5.6 nem o Sonnet 5.6 (nem o Fable 5.2); "Atualizar lista de modelos" só repetia o que ele sabia. Agora o `abrir.cmd` atualiza o `claude-agent-sdk` uma vez por dia ao abrir (falha de rede é ignorada), e o CCA refaz a lista de modelos sempre que a versão do pacote muda, avisando os novos.

## 2026.12.19.2

Corrigido: ao abrir pelo `abrir.cmd` (ou pelo CCA-Setup.exe), um terminal ficava aberto depois de fechar o CCA. O arquivo se reabria com `start`, que roda `.cmd` como `cmd /K`; agora usa `cmd /c`, e o console some quando o script termina.

## 2026.12.19.1

Verificação de atualizações mais frequente. O CCA agora procura versão nova a cada abertura (antes, só uma vez por dia) e depois a cada hora com o app aberto. Não interrompe uma resposta em andamento (a checagem seguinte pega) e não repete o aviso da mesma versão na mesma abertura. "Talvez mais tarde" volta a avisar na próxima abertura.

## 2026.12.19.0

Escritas no Supabase pelo CCA. A janela de permissão de uma ferramenta do Supabase agora diz o que o Claude quer fazer: "Escrita no Supabase" ou "Leitura no Supabase", com o projeto, o nome e o SQL. Nas escritas não há "Permitir sempre", para cada uma ser decidida no CCA. Corrigido também o botão Aceitar da confirmação do servidor MCP (por exemplo, SQL com DELETE, DROP ou UPDATE sem WHERE): o Claude Code ignorava a resposta do app e cancelava, e agora a resposta chega ao servidor e o comando executa.

## 2026.12.18.1

Instalador de um arquivo só. A release passa a trazer o `CCA-Setup.exe` (autoextraível do WinRAR) em vez do zip de código-fonte: baixe e execute, sem extrair nada nem escolher entre arquivos. Ele extrai o CCA em `%LOCALAPPDATA%\CCA\app`, sem janela, e abre o `abrir.cmd`, que cuida do Python e dos pacotes como antes. Suas configurações ficam em `%APPDATA%\CCA` e não são tocadas. O `instalar.ps1`, que podia ser aberto por engano, virou `lib\janela-instalacao.ps1`. O `CCA-versão-atualizacao.zip` continua, só para o atualizador do app. O `downloads.cmd` passa a contar o `.exe` como download pela página.

## 2026.12.18.0

Instalação direta. Quando o computador não tem o Python 3.10 ou mais novo, ou faltam o wxPython e o claude-agent-sdk, o `abrir.cmd` abre a janela "Instalar o CCA" com o botão Instalar. Ela baixa uma cópia do Python só para o CCA (em `%LOCALAPPDATA%\CCA`, sem administrador e sem mexer no resto do sistema), confere o SHA-256, instala o pip, o wxPython, o claude-agent-sdk e o accessible_output2 e abre o CCA no fim. Para o leitor de tela: a janela e o CCA vêm para a frente com o foco, as etapas são faladas pelo NVDA ou pelo JAWS, há uma barra de progresso com bipes de tom crescente e "N por cento" a cada 10%, e Cancelar interrompe. O log fica em `instalacao.log`. O terminal do `abrir.cmd` abre minimizado e o CCA também passa a se trazer para a frente ao abrir.

Confirmações dos servidores MCP (por exemplo o Supabase antes de apagar linhas) agora chegam como pergunta, com Aceitar e Recusar, e os campos pedidos são perguntados um a um. Antes o SDK as cancelava sozinho.

Respostas a uma ação sua (recusa, erro, conclusão, como ao mover uma sessão de pasta) passam a ser faladas sempre, mesmo com a fala automática desligada.

## 2026.12.06.0

Navegador interno do CCA. Quando o Claude precisa abrir um site, ele usa uma janela WebView2 (Edge) oculta dentro do próprio app, sem precisar do Chrome aberto nem da extensão. As ferramentas são abrir, ler a página, listar os botões e campos (cada um com um número), clicar, preencher e rolar. Abrir, ler, listar e rolar não pedem permissão; clicar e preencher pedem, como qualquer ação. Os logins ficam guardados numa pasta `navegador` ao lado das configurações. Quando só você pode fazer a etapa (login, senha, captcha, código), o Claude chama `pedir_ajuda`: o app fala o motivo, toca o som de atenção e, depois de um instante, mostra a janela do navegador com o foco na página. Control+Enter ou o botão "Pronto, continuar" devolve o controle ao Claude, e a janela se oculta e o foco volta para a mensagem. Senhas nunca passam pelo Claude. Liga e desliga em Claude, Navegador interno do CCA, e em Configurações; Claude, Mostrar o navegador interno abre a janela para entrar num site antes. A opção do Chrome continua como segunda via.

## 2026.11.27.0

Compactar a conversa agora tem três modos em Configurações: Desativado, Lembrar e Automático. A caixa com a quantidade de tokens (100, 200, 300 ou 500 mil) só aparece em Lembrar e Automático e fica oculta em Desativado. Em Lembrar, o app avisa ao passar da quantidade, como antes. Em Automático, quando a conversa passa da quantidade e o Claude está parado, o app compacta sozinho, uma vez por estouro. Quem tinha "Nunca" fica em Desativado.

## 2026.11.23.0

Fala automática também pelo JAWS. Antes o app só falava pelo NVDA: com o JAWS ele ficava mudo (etapas, "Pronto", perguntas, avisos de limite e de compactar). Agora o leitor ativo é escolhido a cada fala, NVDA ou JAWS. Os textos das Configurações dizem "leitor de telas" em vez de "NVDA". Com o Narrador a fala automática continua muda.

## 2026.11.14.1

Correção dos rótulos da tela principal para o NVDA: "Sessões por pasta", "Conversa" e "Mensagem" não eram anunciados direito ao chegar em cada campo. O rótulo agora é criado logo antes do campo, na ordem real das janelas do Windows, e cada campo também recebe o seu nome.

## 2026.11.14.0

Nova ordem da tela principal: de cima para baixo, Sessões por pasta, Conversa (a lista de mensagens) e Mensagem (a caixa para escrever). O Tab acompanha essa ordem, e Alt+1, Alt+2 e Alt+3 continuam levando a cada uma. O foco inicial continua na caixa de mensagem.

Som de limite de lista, como no TeleZapp: um toque curto quando você aperta seta para cima no primeiro item ou seta para baixo no último de qualquer lista (conversa, fila, sessões, links e as demais janelas). Pode ser desligado em Configurações, Som no início ou fim de uma lista.

Formatação dita em vez de símbolos, como no TeleZapp: na lista da conversa, na janela da mensagem (Enter) e na resposta falada, "**texto**" vira "negrito: texto", "*texto*" e "_texto_" viram "itálico: texto", "~~texto~~" vira "tachado: texto", "# Título" vira "título: Título", "- item" vira "item: item" e o código vira "código: ...". Trechos longos dizem onde acabam ("fim do negrito"). Endereços, nomes_com_sublinhado, contas como 2*3 e o conteúdo do código não são mexidos. O texto guardado e o que se copia continuam originais.

Fila presa depois de um reset do limite: quando o limite acabava, tudo ia para a fila até o horário de renovação previsto, mesmo que o limite voltasse antes, porque nada era enviado e o Claude Code nunca avisava que tinha liberado. Agora, no limite, o app consulta o /usage a cada 10 minutos (não gasta uso) e, se nenhum limite estiver em 100%, libera o Enter e envia a fila. Alt+L também libera ao ver o limite livre. Novo comando Claude, Enviar a fila agora (Ctrl+Shift+F), e botão Enviar agora na janela da fila. Um erro de limite sem horário não tira mais a mensagem da fila: ela fica e o app tenta de novo em 10 minutos.

Ordem da fila: Alt+Seta para cima e para baixo mudam a ordem na janela da fila (Alt+F) e nas mensagens agendadas da conversa, com a nova posição falada. O menu de contexto das agendadas ganhou Subir na fila e Descer na fila.

Mais etapas faladas pelo NVDA: cada comando é falado pela descrição que o Claude dá (por exemplo "Abrir a PR", "Mesclar no main"), e não só "Executando comando". Ações iguais seguidas, que antes eram caladas, agora são faladas. Pesquisas, buscas no código e páginas abertas dizem o que estão procurando. As ações dos subagentes são faladas com "Subagente:" na frente, e "Pensando" avisa quando o Claude começa a pensar.

Navegar pelo Chrome: nova opção em Claude, Navegar pelo Chrome (e em Configurações), que liga a extensão Claude in Chrome, a mesma do aplicativo Claude. O Claude passa a abrir páginas, ler, clicar e preencher no Chrome que você já tem aberto, e o resultado volta para a conversa. Cada ação pede a sua confirmação, com a frase em português (por exemplo "Abrindo no Chrome https://…"), e as etapas são faladas pelo NVDA. Vale a partir da próxima mensagem, mantendo a conversa. Exige o Chrome aberto, com a extensão entrada na sua conta.

## 2026.11.10.0

Primeira versão no GitHub. Registro da evolução do app a partir daqui.

Atualização pelo app: ao abrir (no máximo uma vez por dia) e em Ajuda, Verificar atualizações, o app consulta as releases do GitHub. Se há versão nova, abre uma janela com as novidades desde a sua versão e pergunta se quer instalar. Instalar baixa o zip de atualização, confere o SHA-256, troca os arquivos do programa e abre de novo. Sessões, preferências e fila ficam em outra pasta e não são afetadas. Cópia de desenvolvimento (com pasta .git) só oferece a página de download. Em Ajuda, Sobre, versão, o app fala a versão em uso.

Medição de alcance: cada release tem dois zips iguais, CCA-versão.zip (baixado pela página) e CCA-versão-atualizacao.zip (baixado só pelo atualizador). downloads.cmd mostra a contagem de downloads do GitHub por versão, separando os dois. publicar.cmd monta os zips e publica a release sempre como Latest.

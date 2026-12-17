# PS_AUTOMAÇÃO

Automação (Python + Selenium) que pesquisa candidatos na pasta **Relatórios Unimed** do SharePoint e baixa os relatórios de plano de saúde sem duplicar arquivos.

![tela](assets/screenshot.png)

## Como gerar o .exe (uma vez)

1. Instale o **Python 3.10+** (python.org). Marcar **"Add Python to PATH"** é recomendado, mas não obrigatório: os scripts também usam o launcher `py`.
   - Ambiente validado nesta máquina: **Python 3.14.7 (64-bit)** + **Chrome 158**. As versões das dependências estão travadas em `requirements.txt`.
2. *(Para gerar o instalador)* instale o **Inno Setup 6**: https://jrsoftware.org/isdl.php — a instalação "somente para mim" serve, o `build.bat` procura o compilador em `%LOCALAPPDATA%\Programs`, `Program Files` e `Program Files (x86)`.
3. Dê dois cliques em **`build.bat`**.
   - Executável: `dist\PS_AUTOMACAO.exe` (roda direto, sem instalar)
   - Instalador: `installer_output\PS_AUTOMACAO_Setup.exe` (cria atalho no Menu Iniciar/Área de Trabalho, sem precisar de administrador)

> Para testar sem gerar o exe: `run_dev.bat`.

## Instalar na máquina de outra pessoa

Mande **um arquivo só**: `installer_output\PS_AUTOMACAO_Setup.exe` (~38 MB). Ela dá dois cliques e o instalador faz o resto:

- instala em `%LOCALAPPDATA%\Programs\PS_AUTOMACAO` — **não pede senha de administrador**;
- cria o atalho **PS_AUTOMAÇÃO** na Área de Trabalho (sempre, mesmo quando a Área de Trabalho está no OneDrive) e no Menu Iniciar;
- aparece em **Adicionar ou remover programas** para desinstalar depois;
- instalar por cima atualiza a versão, fechando o app se estiver aberto.

O que a máquina dela precisa ter:

- **Windows 10/11 64-bit** e o **Google Chrome** instalado (a automação dirige o Chrome);
- **internet** na 1ª execução, porque o Selenium baixa o ChromeDriver sozinho;
- acesso ao SharePoint com a conta Microsoft 365 dela.

> O instalador não é assinado digitalmente, então o Windows pode mostrar a tela azul do **SmartScreen**. É só clicar em **Mais informações → Executar assim mesmo**. O mesmo vale para o `PS_AUTOMACAO.exe` avulso.

> Na 1ª execução, deixe **Mostrar navegador** ligado para concluir o login/MFA. A sessão fica salva no perfil próprio do Chrome, em `%LOCALAPPDATA%\PS_AUTOMACAO\chrome_profile`.

## Uso

1. Preencha **e-mail e senha** Microsoft 365 (a senha fica no Gerenciador de Credenciais do Windows, se marcado "Lembrar").
   - Ou ligue **"Já estou conectado (não pedir credenciais)"**: o app reaproveita a sessão já salva no perfil do Chrome e nunca digita e-mail/senha. Os campos de credencial ficam desabilitados. Se a sessão tiver expirado, o app avisa no log e espera você concluir o login na janela do Chrome (deixe **Mostrar navegador** ligado).
2. Cole os nomes completos, **um por linha**.
3. **Mostrar navegador**: deixe ligado na 1ª execução para concluir o MFA. O login fica salvo em um perfil próprio do Chrome, então nas próximas execuções dá para rodar oculto.
4. *(Opcional)* **Ignorar já baixados**: desconsidera o histórico e os arquivos que já estão na pasta, para rebaixar relatórios obtidos em processamentos anteriores. Dentro da mesma execução o app continua baixando cada arquivo uma única vez.
5. Clique em **▶ Iniciar**. Acompanhe pelo log; **■ Parar** interrompe a qualquer momento.

> A janela se ajusta à tela: em monitores de 1366x768 ela entra em modo compacto para que os botões **Iniciar/Parar** fiquem sempre visíveis.

## Resultados

As três pílulas do topo (**Localizados**, **Baixados**, **Não encontrados**) são clicáveis. Ao clicar, a lista correspondente aparece no próprio painel de nomes, uma linha por item:

| Pílula | Formato de cada linha |
| --- | --- |
| Localizados | `{nome} - {arquivo em que ele está}` |
| Baixados | `{arquivo salvo} - {nomes que ele cobre}` |
| Não encontrados | `{nome}` |

Como tudo depois de `" - "` é ignorado na leitura, dá para clicar em **Não encontrados** e já apertar **▶ Iniciar** para rodar só os que faltaram. **↩ Voltar aos nomes** devolve o texto que estava digitado antes.

Ao fim da execução abre a **tela de resumo**, com uma aba por grupo (baixados, localizados, não encontrados e, se a execução foi interrompida, não processados), botão **Copiar** em cada aba e o atalho **↻ Rodar de novo os que faltaram**, que carrega os pendentes de volta no painel de nomes.

## Lógica

Para cada nome:
1. **Confere primeiro os arquivos já baixados** (nesta execução e os que já estão na pasta). Se o nome já está em algum deles → não pesquisa.
2. Senão, digita o nome em `//*[@id="sbcId"]/form/input` e clica em `//*[@id="sbcId"]/form/span[6]/button`.
3. Lê os resultados (`html-list_*` / `virtualized-list_*`). Sem resultado → marca "não encontrado" e segue (sem nova checagem).
4. Escolhe o arquivo que começa com `unimed_129_movimentacao_AAAAMMDD` (se houver vários, o de **data mais recente**).
5. Se esse arquivo de origem já foi baixado antes, não baixa de novo (a menos que **Ignorar já baixados** esteja ligado — e, mesmo assim, uma vez por execução).
6. Baixa, salva como `PLANO_DE_SAUDE_DD-MM-AAAA.ext` (data do nome do arquivo) e **lê o conteúdo**: todos os outros nomes da lista que estiverem nele já são marcados como localizados.

Destino padrão: `C:\Users\<usuário>\Downloads\PLANOS DE SAUDE` (alterável em ⚙ Configurações).

## Observações

- O Windows não aceita `/` em nome de arquivo, por isso a data usa `-` (`PLANO_DE_SAUDE_15-10-2024.xlsx`). O separador pode ser trocado nas configurações.
- O download é feito pela API do próprio SharePoint, usando a sessão aberta no Chrome. Se falhar, usa o botão **Baixar** da interface.
- O Selenium baixa o ChromeDriver automaticamente na 1ª execução (precisa de internet; um proxy corporativo pode bloquear).
- Comparação de nomes ignora acentos e maiúsculas/minúsculas. Nas planilhas, a célula precisa ser o nome (ou começar com ele), para que "MARIA SOUZA" não seja confundida com "ANA MARIA SOUZA LIMA".
- Logs diários: `%LOCALAPPDATA%\PS_AUTOMACAO\logs`. Configurações: `%APPDATA%\PS_AUTOMACAO\config.json`.
- Um índice oculto `.ps_index.json` na pasta de destino guarda qual arquivo do SharePoint gerou cada arquivo salvo, para evitar duplicados entre execuções. **Ignorar já baixados** ignora esse índice na leitura, mas continua atualizando-o.
- Mesmo com **Ignorar já baixados**, arquivos de conteúdo idêntico não são duplicados na pasta: o app reaproveita o arquivo existente e marca a linha com `[já existia na pasta]`.

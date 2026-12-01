# App Windows do Omni Day Trade: especificação testável

Legenda: DIÁRIO = decisão registrada do dono. TÉCNICO = escolha de engenharia, ajustável.
Fontes: diário de decisões do dono (06 a 08/11), backlog "bandeja do sistema" de 08/11. Estado: especificação. Nada instalado, nada testado em Windows. Cada item tem um "Prova" que dá para verificar por leitura/teste local (L) ou só no PC real do host (R).

## Requisitos
| # | Requisito | Prova |
|---|---|---|
| 1 | Início só manual (duplo clique). Nenhuma pasta Startup, chave Run (HKCU/HKLM), tarefa agendada de logon ou serviço automático. | L: teste varre o código/empacotamento por winreg, Startup, schtasks, sc create (existe em test_e_launcher). R: inspeção das rotas após reiniciar e fazer logon; o app não sobe. |
| 2 | Uma instância só; segunda tentativa avisa e sai (exit 4, escolha TÉCNICA). | L: coberto. R: dois duplos cliques. |
| 3 | Ícone na bandeja só conta como pronto se Shell_NotifyIcon(NIM_ADD) deu certo (tray_ok). Falha: janela não esconde, mostra erro, deixa sair (exit 6, TÉCNICO). | L: coberto com stub (v3). R: forçar falha real. |
| 4 | X esconde a janela e mantém processo e ícone; Abrir restaura a MESMA sessão (sem segundo motor/coletor). | L: coberto no controller. R: com a UI real. |
| 5 | Sair (10 s é escolha TÉCNICA): para novos trabalhos, espera até 10 s, solta a trava, remove o ícone ao concluir; encerra recursos efêmeros e PRESERVA dados duráveis (histórico, ledger, backups, segredos). Worker que não para vira clean_exit=False (exit 5, TÉCNICO), nunca "sucesso". Sem reinício automático. | L: coberto. R: nenhum processo próprio sobra; processos compartilhados intactos. |
| 6 | DIÁRIO: teto = no máximo metade dos recursos do PC (i3-7100, 8 GB); ~300 MB RAM e <5% CPU são METAS do agente, não o teto. TÉCNICO: prioridade abaixo do normal; guarda interna que pausa/encerra ao passar do teto. Medição inclui o processo do app e TODOS os subprocessos/filhos (soma da árvore de processos). | L: só a lógica do guarda com medidor injetado (falta escrever); stub NÃO mede RAM/CPU real. R: medir a árvore de processos com janela visível e oculta, em período definido pelo dev A, contra o teto e as metas. |
| 7 | Só DEMO. REAL fica visível, mas mostra "beta/demo, indisponível". Ambiente real bloqueado antes de iniciar (exit 2, TÉCNICO). | L: coberto (demo_guard). |
| 8 | Stream Deriv (DIÁRIO: uma conexão sempre aberta com assinatura, sem polling). Uma conexão WebSocket multiplexada; uma assinatura ativa por símbolo/parâmetro, sem duplicar. Queda (TÉCNICO): reconecta com backoff crescente e teto (referência: Supervisor, 10 s a 600 s), reassina cada símbolo UMA vez, sem laço apertado; após o limite de falhas, trava e avisa. Fechar a janela não derruba o stream; Sair fecha a conexão. | L: teste com socket falso e 2+ símbolos: queda, falhas seguidas, reconexão; conexões abertas = 1 e assinaturas ativas = 1 por símbolo. R: derrubar a rede por alguns minutos e ver reconexão; checar contagem de conexões. |
| 9 | DIÁRIO: não vasculhar nada interno da empresa nem a rede. TÉCNICO: escrita só em allowlist própria (pasta de dados do app); não ler dados alheios (pastas de outras pessoas, servidor da rede). Ler arquivos do sistema que o Windows/runtime exigem é inevitável e permitido. | L: teste de caminhos da allowlist de escrita. R: monitor de acessos a arquivos/rede durante a execução, procurando leitura fora do necessário. |

## Provas no PC real do host: NÃO AUTORIZADAS por esta especificação
Esta especificação não autoriza nenhuma ação no PC do host, instalação, bandeja ou rede lá. Pré-condições: (a) gate de ecossistema completo comprovado; (b) aviso prévio ao dono, porque a UI segue congelada; (c) liberação dele para o uso do Chrome Remote Desktop para esse fim; (d) só o necessário ao Omni Day Trade, sem navegar internamente. Lista para quando tudo isso existir:
1. Reiniciar o Windows e fazer logon: o app NÃO inicia. Conferir Startup (usuário e comum), Run/RunOnce, Agendador, serviços.
2. Duplo clique: ícone aparece; clique esquerdo abre; menu Abrir/Sair.
3. X: some a janela, ícone fica, mesmo PID, RAM estável; Abrir restaura.
4. Falha de ícone forçada: janela continua visível, erro mostrado, Sair funciona.
5. Sair: ícone some, processo e filhos somem, trava removida, nada de reinício; histórico, ledger, backups e segredos intactos.
6. CPU/RAM da árvore de processos por período, janela oculta e visível, com planilhas abertas; abaixo do teto de metade do PC; comparar com as metas.
7. Queda e volta da rede: reconexão com backoff, 1 conexão, 1 assinatura por símbolo.
8. Acessos de arquivo/rede só os necessários; nenhuma varredura.

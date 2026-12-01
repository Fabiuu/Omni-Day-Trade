# Launcher Windows (frente E): o que falta testar na host

Estado: código + testes unitários locais (Linux, worker injetado). NÃO testado em Windows/Codespace. Nada instalado.

## Já coberto por teste local
- REAL/vazio/desconhecido bloqueado antes de iniciar (exit 2).
- Instância única (exit 4); trava velha de processo morto é limpa.
- X só esconde se o ícone existe; sem ícone, janela fica visível.
- Sair: para o worker, solta a trava, idempotente, chamadas concorrentes seguras, sem reinício automático.
- Worker travado: Sair devolve clean_exit=False (exit 5), nunca sucesso.
- Worker que falha guarda só a classe do erro.
- Nenhum código de registro/Startup/tarefa agendada no launcher.

## Falta no Windows real (só quando dono liberar; nenhuma instalação agora)
1. win_tray.py: ícone aparece, clique esquerdo abre, menu Abrir/Sair, ícone some ao sair (ctypes, só checado por sintaxe).
2. _pid_alive e SetPriorityClass(BELOW_NORMAL) no Windows.
3. X da janela real (UI ainda congelada): ligar on_window_close; abrir restaura a mesma sessão.
4. Tray impossível de criar (NIM_ADD falha): on_ready(False), janela não esconde, exit 6. Coberto com stub; falta forçar falha real no Windows.
5. Reiniciar/fazer logon NÃO inicia o programa: inspecionar pasta Startup, chaves Run (HKCU/HKLM), Agendador de Tarefas, serviços.
6. Medir CPU/RAM com janela oculta e visível, contra o contrato de recursos (máx. metade do PC); sem novos percentuais inventados.
7. Após Sair: nenhum processo próprio sobrando; processos compartilhados intactos.
8. Pasta de dados fica dentro da pasta do projeto; não abrir nada fora dela (regra do PC da empresa).

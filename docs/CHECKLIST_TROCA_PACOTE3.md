# Checklist da troca para o pacote 3 (wip22 c79d461291095274b8a6ab563ea63c6a9c967b14)

Quando: segunda a noite, ou depois do soak do af949326. Domingo roda SO o af949326. Executor: Driver (Windows). Nada de REAL; DEMO apenas.

## A. Antes de instalar
1. Soak/DRY do af949326 encerrado e registrado; DONO deu a ordem da troca.
2. Pacote recebido com sha256 conferido (pacote sem pyc). Pacote 62233300 e af949326 intactos (nao apagar; e o caminho de volta).
3. Backup do work_root atual feito (run_backup_daily; senha so em OMNI_BACKUP_PASS no processo).
4. Gate Windows do Driver no pacote 3 verde (so depois do DRY).
5. Pasta nova separada para o pacote 3; nao sobrescrever a do af949326.

## B. Rede e exposicao (bind so loopback)
1. Painel de producao 24/7 e /api/saude: uvicorn/painel com `--host 127.0.0.1` explicito (padrao do painel_readonly_main ja e 127.0.0.1).
2. Se existir Next local: HOSTNAME=127.0.0.1 (ou -H 127.0.0.1). `next start`/server.js escutam em 0.0.0.0 por padrao.
3. ODT_HEALTH_HOST NAO definido (endpoint legado fica em 127.0.0.1).
4. Conferir apos subir: `netstat -ano | findstr :PORTA` com endereco local 127.0.0.1, nunca 0.0.0.0 nem IP da LAN. (O python.exe do venv pode ser um shim com filho: olhar o PID dono do listener.)
5. Acesso remoto so por tunel ou CRD. Nada exposto na LAN.

## C. Ambiente e flags
1. ODT_WORK_ROOT = work_root REAL do motor, definido na tarefa do coletor e no painel/saude. Conferir que e o mesmo caminho.
2. ODT_ANTI_OVERFIT fica OFF no pacote 3 (decisão registrada: a fase 1 do anti_overfit e so leitura no painel, o pacote 3 rodar sem ele nao perde nada operacional). NAO definir ODT_ANTI_OVERFIT no ambiente do pacote 3. Ele entra no pacote 4 pelo wrapper scripts/boot/motor_anti_overfit.cmd (a tarefa do motor chama o .cmd, que liga a flag so no processo e chama o launcher); no pacote 5 vai para _PERFIL_ENV_FIXA e o wrapper sai. Com a flag OFF, a linha "Anti-overfit" NAO aparece em O QUE APRENDEU (isso e o esperado no pacote 3). ODT_APRENDIZADO_NUMERICO=1 segue no perfil fixo do launcher.
   (Vale so a partir do pacote 4, com a flag ligada pelo wrapper:) PROVA DE BOOT no painel: O QUE APRENDEU mostra a linha "Anti-overfit (...)" SOMENTE se o status publicado tem o bloco anti_overfit, que so existe com a flag =1 no processo do runner. Flag ligada sem encolhimentos = linha com "nao agiu em nenhum peso"; flag DESLIGADA = a linha nao aparece (medido: flag=0 sem a chave, flag=1 com lista vazia ou com encolhimentos). Ou seja, o painel DISTINGUE ligada de desligada pela presenca da linha. LACUNA: se o calculo falhar por excecao (o codigo engole o erro e omite o bloco), a linha tambem some, igual a "desligada"; e a linha so aparece quando ha pesos de aprendizado numerico (ODT_APRENDIZADO_NUMERICO=1 e dados em agents-memory). Linha ausente com flag definida = investigar, nao assumir desligada.
3. ODT_BACKUP_LOGS nao definir (OFF) salvo ordem.
4. Nenhuma flag nova no perfil do launcher sem decisão registrada. Nao apagar as credenciais de dados externos de mercado (fora do escopo).
5. Segredos: nada em arquivo, log ou chat.

## D. Instalar e subir (ordem)
1. Instalar o pacote 3 na pasta nova; venv conforme o pacote.
2. Recriar/ajustar as tarefas: news e painel 24/7 (tarefas proprias), backup diario. Launcher nao sobe irmao se o servico proprio esta vivo: confirmar que nao ha duplicidade.
3. Subir motor DEMO. Confirmar estado DEMO e que REAL continua so por clique humano.
4. Subir painel; abrir por CRD e conferir tela (placar/breakeven, recusas no rodape, O QUE APRENDEU com titulo).

5. BOOT SECO: listar as ODT_* EFETIVAS e conferir contra o MANIFESTO (secao 1). O launcher herda o ambiente inteiro da maquina (env = dict(os.environ) + perfil fixo): uma ODT_* esquecida na maquina vaza para o motor. Hoje o launcher/motor NAO loga as ODT_* efetivas (busca no codigo: nenhuma listagem do env; nao conferi logs de producao). Portanto, ANTES do boot o Driver lista: (1) `Get-ChildItem Env:ODT_*` na sessao/maquina (variaveis de usuario e de sistema), (2) o env da tarefa agendada do motor (acao/definicao da tarefa), (3) o resultado esperado = manifesto + _PERFIL_ENV_FIXA do launcher. Qualquer ODT_* fora disso = remover ou justificar antes de subir. Apos subir, conferir o efeito observavel: O QUE APRENDEU com a linha Anti-overfit. A falta de log das ODT_* efetivas vai para o Quadro do pacote 4.

## E. Coletor publico (somente depois do DRY, sob ordem)
1. Pin do pacote INSTALADO: rodar `scripts/coletor_launch.py --gera-pins` NAO (so em desenvolvimento); no instalado, conferir que o launcher aceita o pin (arquivo coleta_publica* e schemas batem com engine/ops/coleta_publica_pins.json). Pin falhou = nao subir, avisar o Dev.
2. Chamada: `<raiz>\.venv\Scripts\python.exe -I -B <pacote>\scripts\coletor_launch.py --root <raiz> --hours 12`. --root obrigatorio.
3. ODT_WORK_ROOT definido na tarefa do coletor (item C1).
4. Validar "mercado fechado": com o coletor VIVO em CALENDAR_WAIT fora do horario de mercado, /saude mostra a fonte 'coletor' OK ("mercado fechado"), nao FALHA. Com mercado aberto, tick novo deve aparecer; sem tick com mercado aberto = FALHA esperada.
5. Matar o processo do coletor de proposito (teste): fonte vira PARADO/FALHA; reiniciar: o run orfao fica INTERRUPTED com horario do ultimo tick.

## F. Verificacoes apos subir
1. /saude: fontes ack_espelho, coletor (se ligado) e demais; nenhuma FALHA inesperada.
2. ACK do espelho: sem pendencia acumulando (ATENCAO >5 min, FALHA >30 min).
3. /api/recusas responde (somente leitura).
4. Backup: rodar um backup de teste; .attempt grava PID + inicio; sem bloqueio.
5. Rede: teste 1/min (TCP 443 ws.derivws.com + DNS) rodando.
6. Logs sem erro novo; git/arquivos do pacote sem pyc.

## G. Volta atras
Parar tarefas novas, voltar para a pasta do af949326, restaurar tarefas anteriores, repor o backup se o work_root foi alterado. Registrar o motivo.

# Spec item 33 — checklist pos-reboot (painel)

Checklist somente leitura no PC de teste, depois de um reboot
agendado por quem opera o motor. Nada aqui altera configuracao,
inicia servico na mao ou muda modo; qualquer ajuste e decisao do
dono, fora deste checklist.

Conferir, nesta ordem:

1. Inicio automatico: o servico subiu sozinho apos o reboot, sem
   intervencao manual, e segue ativo.
2. Modo: o painel mostra o ultimo modo usado antes do reboot.
   Modo persistido ausente ou corrompido = DEMO (fail-safe).
   O sistema nunca troca de modo sozinho.
3. Alerta: o painel/log registra que houve reinicio; se voltou em
   modo real, esse aviso fica visivel.
4. Painel: abre e mostra estado do feed (atual ou erro honesto,
   nunca dado inventado nem tela travada sem aviso).
5. Acesso remoto privado: alcancavel para leitura, sem expor o
   painel fora da rede privada.
6. Registro: anotar resultado de cada item (ok/falha) com horario
   relativo, sem identificadores de conta ou de contrato.

Aceite (dado/quando/entao):

- Dado reboot concluido, quando o checklist roda, entao cada item
  acima tem resultado registrado, sem nenhum ajuste feito.
- Dado modo persistido corrompido, quando o sistema volta, entao
  ele volta em DEMO e o alerta de reinicio aparece.
- Dado qualquer item reprovado, quando o checklist termina, entao
  a falha fica registrada e a correcao espera decisao do dono.

## Aceite (dado/quando/entao)

- Dado reboot do PC, quando o painel abre, entao mostra o modo
  atual e o estado do feed sem inventar dado.
- Dado estado ausente ou corrompido, quando o motor volta, entao
  cai para DEMO com alerta visivel de reinicio.

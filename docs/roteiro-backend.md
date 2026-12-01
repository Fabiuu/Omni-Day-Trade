# Roteiro até baixar, instalar e usar o Omni Day Trade

Atualizado em 06/11/2026, 15:54 -03. Esta é a ordem de liberação, não uma
promessa de que os testes ou deploy já passaram. Meta desejada: instalação
na semana de 09/11, sujeita às validações abaixo.

## O que falta, em ordem

1. **T38 - fechar a suíte de testes.** Investigar o travamento no teste da
   API, corrigir falhas e obter resultado completo reproduzível. Testes
   individuais aprovados não substituem a suíte completa.
2. **T41 - terminar e validar a ponte PC <-> nuvem.** Código em revisão:
   autenticação, outbox, reconexão, candles, ordens demo, reconciliação e
   saúde. Validar parada/retomada e bloqueio de ordens com ponte offline.
   O rascunho ainda não foi aprovado nem integrado.
3. **T56 + integração real dos modelos - ANTES do deploy.** Auditar e
   de Favor/Contra e dos analistas pertinentes, sem inventar métricas para
   agentes numéricos. Execução externa ao PC; resultados com origem,
   ativo, granularidade, horizonte, data dos dados e geração. Usar somente
   resultado fresco, registrar ausência/erro/expiração e impedir uso de
   informação futura. Ritmo máximo SEGURO condicionado a quotas medidas,
   não chamadas irrestritas. Testes ponta a ponta precisam provar que
   alterar o resultado altera o contexto/voto e aparece no journal.
   Definir política de segurança para indisponibilidade antes de operar.
4. **T42 - publicar e validar a nuvem e o painel.** Destino planejado:
   Render gratuito + Turso gratuito. Configurar banco, segredos, acesso
   privado ao painel e canal WSS; testar migração, backup/restauração,
   suspensão/reconexão e uso dentro dos limites grátis. Fazer o teste único
   de alcance da Deriv pela nuvem. O serviço gratuito pode suspender:
   não prometer disponibilidade contínua nem depender só de um pinger.
5. **T47 / M3 - gerar o pacote Windows da ponte.** Produzir .exe para abrir
   com duplo clique, SEM auto-start, com instruções de configuração,
   encerramento, atualização e recuperação. Validar em Windows compatível,
   sem exigir Python instalado; medir RAM/CPU e verificar que segredos não
   entram no pacote. Entregar link de download e identificação do build.
6. **Instalação acompanhada e teste real Deriv DEMO no PC.** Configurar
   somente o projeto; verificar conta virtual antes de qualquer operação,
   ticks/candles, ponte/painel, desconexão/retomada, parada e journal.
   Qualquer ordem de teste depende de autorização e limites demo definidos.
   Falha nesse teste volta para correção antes de declarar pronto.
7. **Liberação para uso.** Confirmar o checklist ponta a ponta, acesso do
   celular, limites de risco e instruções de operação. O PC precisa estar
   ligado com a ponte aberta para o caminho local funcionar. Somente após
   isso declarar o sistema pronto para o uso validado em demo.

## O que depende do dono

- Informar Windows (versão e arquitetura), RAM e CPU do PC para escolher e
  validar o pacote; confirmar que pode executar o projeto nesse PC.
- Estar no PC no teste/instalação e abrir manualmente o .exe. Nenhuma
  instalação será feita agora, antes do fechamento do back end.
- Disponibilizar credenciais demo e dos serviços necessários exclusivamente
  pelo canal seguro apropriado; nunca por chat, código, commit ou logs.
- Definir limites de risco demo e aprovar o escopo de eventual ordem de teste.
- Se as horas grátis do Codespace acabarem, dar NOVO sinal antes de qualquer
  migração. Oracle é apenas plano: não mover nada sem esse sinal, nem
  solicitar dados de cartão.

## Já integrado e pendências opcionais

- T37: parada/retomada persistida; T39: retenção; T40: spec da ponte;
  T43: adaptador Turso; T44: backup/rotação; T45: reconexão/backoff.
  Isso não significa deploy ou validação ponta a ponta concluídos.
  são centrais para o produto desejado e sua integração real passa a ser
  requisito de liberação, não apenas opcional. Código isolado não basta.
- Spec de alertas push (T50) e runbook (T54) existem; não confundir spec com
  recurso push implementado, nem incluí-lo como requisito básico sem decisão.

## Regras de liberação

Demo apenas, sem dinheiro real e sem martingale. Grátis apenas. Nunca
instalar auto-start. No PC empresa, somente Omni Day Trade: não acessar pastas,
rede, arquivos ou dispositivos da empresa fora do projeto. Nenhum merge
com testes vermelhos; commit por passo e documentação atualizada. Datas
acima são metas, não confirmação de entrega. Não inventar novas tarefas
para manter a fila ocupada depois de concluir o escopo.

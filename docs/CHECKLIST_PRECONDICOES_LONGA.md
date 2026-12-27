# Checklist de pré-condições — longa DEMO

A longa só roda com todos os itens marcados. Qualquer item
aberto = não inicia, sem mudar a janela pra compensar.

## Parada segura

- [ ] Lock de pausa no pai implementado (depois de rate_limited
      e #439), com check-then-act atômico e persistência por
      sessão lógica.
- [ ] Aceitação provada no pacote corrigido: pausa com
      pendentes → 0 sub-episódios novos, drenagem a 0 na mesma
      sessão, 0 ordens após o timestamp da pausa, STOP só
      depois de drenar.
- [ ] Dono remarcou a janela após a prova. Sem remarcação,
      não roda.

## Pacote

- [ ] Pacote gerado do commit final, hash SHA-256 registrado e
      conferido no PC antes de iniciar.
- [ ] Build reproduzível conferido (mesmo SHA Linux/Windows).
- [ ] Pacote sem credencial; token só do cofre do PC, leitura
      opaca, nunca exibido/logado.
- [ ] Runtime e dependências fixados conferidos; espaço em
      disco e RAM do PC checados antes.

## Janela e PC

- [ ] Janela inteira (2×210 min) dentro do forex aberto;
      início até o limite combinado, senão não inicia.
- [ ] PC acessível pela rota liberada; se inacessível no dia,
      avisar o dono antes de remarcar.
- [ ] Uma pasta só do Omni, nada na Área de Trabalho, temporários
      e logs limpos após cada etapa preservando a prova.
- [ ] Instalado 1.0.0: versão/hash registrados antes, pausado só
      na janela, reaberto e conferido ativo ao fim.
- [ ] Nada dos sistemas do trabalho tocado; cofre e 1.0.0 nunca apagados.

## Prova DEMO e abortos

- [ ] Conta virtual pela API + WS DEMO autenticado antes de
      qualquer ordem, e reconfirmado a cada reconexão.
- [ ] Sem loginid em log/artefato, nem mascarado.
- [ ] Abortos combinados: RAM ≥ 95% ou 2 min sem WS DEMO;
      da primeira queda, ordem nova só após reconfirmar DEMO.
- [ ] Evidência sanitizada: agregados/extratos, sem journal
      bruto, sem contract id, sem segredo.

Só DEMO, free tier, sem cortar teste.

# Spec item 31 — painel leve no PC de teste

O painel roda junto do motor num PC de 8 GB. Regras de leveza:

- Nenhuma aba nova faz polling agressivo: refresh sob demanda ou no
  maximo a cada 30s, e somente com a aba aberta.
- Listas limitadas (ex.: ultimas 50 operacoes), sem render loop.
- Estado vazio/erro honesto em toda fonte; nunca inventar dado.
- Sem biblioteca pesada nova no front sem justificativa de tamanho.

## Aceite

- Abas novas seguem o padrao acima com teste de render; CI full
  green com JUnit B=0.

## Metas mensuraveis (PC de 8 GB)

- RAM do processo do painel: abaixo de 300 MB em regime.
- CPU ociosa com painel aberto e sem interacao: abaixo de 2%.
- Tempo de carga da tela principal: abaixo de 2 s na rede local.
- Como medir: gerenciador de tarefas (RAM/CPU por processo) e
  cronometro de carga com cache limpo, 3 repeticoes, mediana.
- Nenhuma funcionalidade do painel e cortada para atingir meta;
  se estourar, otimiza render/polling, nunca remove recurso.

## Regime estavel

- Metas valem em regime estavel, apos o warmup.
- Pico de ~900 MB nos primeiros 15 min do primeiro uso e aceito
  e nao reprova nada.
- RAM nao e gate da versao final: e meta de medicao.
- CPU ociosa abaixo de 2% e carga abaixo de 2 s seguem valendo.

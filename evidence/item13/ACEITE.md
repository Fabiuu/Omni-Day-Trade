# Item 13: aceite offline da latência de decisão até o envio

Modo: DEMO simulado e sem rede externa. Revisão do motor: `85805e0823351b3130b45b0bb06c45cc9d25bbc1` (checkout limpo). Não houve compra na corretora, mudança de configuração ou teste no PC.

## Critério e resultado

**O ensaio histórico passou no critério offline.** Nas seis séries com relógio real na janela de envio e GC normal, o maior p95 residual foi **67,667 ms**, abaixo de **300 ms**. O residual é calculado por amostra: tempo monotônico da decisão à escrita no transporte simulado menos a união das esperas programadas A0, A1 e B, recortadas à mesma janela. O p95 usa interpolação inclusiva entre as 30 medidas de cada série. O ACK simulado foi instrumentado separadamente e não entra nessa métrica.

| Série | Papel | R1 p95 residual (ms) | R2 p95 residual (ms) | R3 p95 residual (ms) | Episódios por rodada |
| --- | --- | ---: | ---: | ---: | ---: |
| Principal | Relógio real na janela, GC normal | 52,471 | 58,508 | 51,792 | 10/10 |
| Detalhada | Mesmo critério, com instrumentação adicional | 53,192 | 67,667 | 50,788 | 10/10 |
| Virtual | Controle de relógio simulado | 33,357 | 30,483 | 42,548 | 10/10 |
| GC desligado | Controle de GC automático desligado, relógio real na janela | 81,233 | 53,300 | 52,188 | 10/10 |

Cada rodada fechou 40/40 episódios, com 120 envios simulados medidos e 120 aquecimentos excluídos. R1–R3: 120/120 episódios, 360 envios medidos e 360 aquecimentos excluídos. Resultado do ensaio: EXIT 0, B=0, zero skips, recusas por atraso e envios fora da janela. Foram auditadas 10.185 esperas nas medidas, sem IDs repetidos dentro de cada série nem diferença por sobreposição. O CSV complementar registra os denominadores e os p95 sem arredondar. Os dois checkpoints 7/7 da R3 pertenciam a séries distintas (detalhada e GC desligado); cada uma terminou com 10/10.

## Comando executado e reprodução

No ambiente original, foi usado o seguinte comando para cada combinação de rodada (1 a 3), série e episódio (0 a 9):

```sh
python serie.py RODADA SERIE EPISODIO
```

Séries aceitas pelo driver: `principal`, `virtual`, `detalhada`, `diagnostico_gc`. Cada chamada usou Python 3.13, `bwrap --unshare-net` com ambiente limpo e saída gravável fora do checkout, e o seguinte recorte pytest (os nomes abaixo representam caminhos locais, não credenciais):

```sh
python -m pytest -q -p no:cacheprovider --junitxml="$JUNIT" \
  "$SONDA::test_perfil_decisao_ate_ack[$EPISODIO]"
```

Os comandos acima documentam a execução histórica e não constituem um procedimento de reprodução independente. O smoke portátil posterior rodou **1 episódio em clone limpo na mesma máquina**. Ele verifica somente esse recorte: não repetiu a matriz de 120 episódios, não fornece um novo p95 e não valida outro ambiente.

Os bytes dos scripts e do `REPRODUCAO` revisado não estão disponíveis nesta consolidação. O manifesto recuperado confere apenas os arquivos históricos `ACEITE.md` e `resumo-series.csv`; não é o manifesto do pacote portátil. A reprodução independente ainda requer uma segunda máquina limpa com Bubblewrap e dependências instaladas separadamente. Nenhum teste foi executado para esta consolidação.

SHA-256 dos scripts conforme o registro histórico (não reconferidos aqui):

- Driver (`serie.py`): `9ddf3d80c77b54ee485017b7fa56e3e9d640e6af4d7c3f9cfdbda123d5664b1e`
- Sonda (`probe_item13_quadro.py`): `61e56c3e4921c8c26d0d8252f19800bdb2353f3dd72b2300f488277ce18c4dc8`

## Comparação com o vermelho original

A [issue #336](https://github.com/Fabiuu/Omni-Day-Trade/issues/336) preserva o EXIT 1 da sonda anterior no mesmo SHA: três envios simulados, p50 bruto de 372,747 ms e p95 bruto de 440,183 ms. A asserção original incidia sobre p50 bruto. O controle virtual das três rodadas teve p95 bruto de 418,367 / 160,552 / 397,122 ms, e p95 residual de 33,357 / 30,483 / 42,548 ms. O p95 residual das séries com relógio real na janela foi o critério de aprovação. Comparar o bruto antigo com o residual novo como redução de latência do motor seria incorreto.

## Fora do aceite

O ensaio separado com AUDCAD em primeiro não entra nas contagens. O aceite offline não prova latência da corretora, comportamento no PC ou em produção. O item 2 fica pendente exclusivamente do PC do titular; não há substituto simulado.

# Coleta sintética de STOP (item 8)

Use só para diagnóstico em DEMO sintético. O plugin é opt-in, não muda o
runner nem seleciona, adiciona ou reordena testes. O teste `dois-elegiveis`
continua sendo o alvo da investigação; os três casos de STOP também podem
ser usados para conferir o coletor.

A partir da raiz do repo, com as dependências de teste instaladas:

```bash
out=$(mktemp -d)
PYTEST_BLOCK_EXTERNAL_SOCKET=1 PYTHONHASHSEED=0 python -m pytest \
  -o addopts= -p randomly --randomly-seed=104729 --randomly-dont-reorganize \
  -p diagnostics.item8_stop_timeline --item8-stop-dir "$out" \
  tests/test_item8_demo_cadencia.py -k 'dois-elegiveis or resumo_stop'
```

A seed fixa 104729 é exigida pelo coletor. Para repetir uma coleta,
mantenha a sequência de nodeids e aponte a opção para outro diretório. O coletor recusa sobrescrever
um extrato; na coleta paralela cada cenário escreve em um arquivo próprio.
Se o teste falhar normalmente, o extrato parcial ainda é escrito sem
substituir a falha original. Uma
interrupção abrupta do processo pode impedir a escrita.

- Os offsets são milissegundos do relógio injetado em relação à primeira
  borda E, não horários absolutos e não tempos do host.
- A e B são as duas primeiras ordens com recibo confirmado. O instante é
  colhido quando a persistência com leitura de volta retorna com sucesso.
  As contagens incluem todos os recibos distintos observados.
- STOP é a primeira leitura positiva da sentinela no runner, não o horário
  programado nem o horário de retorno do comando de parada. As contagens
  no STOP registram o que já havia persistido nessa leitura, mesmo que dois
  eventos compartilhem o mesmo tick. A validação só exige os intervalos
  das bordas e a ordem relativa dos eventos; não compara ticks exatos
  nem usa o relógio do Windows ou de outro host.
- A liquidação é medida após a aplicação durável, sem recontar replay.
  `null` significa que a coleta não observou aquele evento.
- Publique só os JSONs do diretório de extrato, nunca o log bruto, SQLite
  ou journal. Os arquivos contêm apenas aliases, tempos relativos e
  contagens. Uma nova coleta não recupera eventos de uma rodada passada.

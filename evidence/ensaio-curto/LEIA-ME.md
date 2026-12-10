# Ensaio curto offline do Omni

Execute a partir de um checkout limpo, com as dependências de teste já instaladas, Python 3.13 e `bwrap`. O harness não acessa a corretora, não usa credenciais e não altera o checkout, o motor ou os limites. Os testes usam doubles e o processo fica em um namespace sem rede externa.

```sh
python harness.py --repo /caminho/do/checkout \
  --python /caminho/da/venv/bin/python --out /tmp/ensaio-novo
```

- O item 19 roda primeiro, em dois processos separados, salvando os arquivos canônicos, SHA256 e JUnit. O digest é comparado ao pin da fixture.
- Cada item executado tem seu JSON (`itemNN.json`). `passou: null` indica não medido, não sucesso. O item 2 é da frente de painel (Muse) e depende da sessão. Para executar só alguns itens use, por exemplo, `--items 19 13`.
- O harness para no primeiro item vermelho, erro de execução, skip ou falta de evidência. Em caso de timeout, o lote não é aprovado. Não há reexecução automática.
- `--trace13 0 1 2 3 4 5 6 7 8 9` roda a sonda de diagnóstico em 10 bordas, com 3 envios simulados em cada. O cronômetro monotônico real vai da entrada na função que persiste a decisão até o início da escrita de BUY no transporte fake. A abertura e o corte do candle são simulados.
- Evidência anexada: item 19 verde, 22/22 testes em cada processo; item 13 acima do limite de p50 offline (p50 422,623 ms, p95 506,325 ms, 30 envios). O restante não tem aceite completo. Nenhum resultado offline libera o PC nem comprova desempenho na corretora.

A comparação `--passo-a0a1 0.001` e `--passo-a0a1 0.0005` está em `item13-passo.json`. Os testes essenciais de todos os itens estão resumidos em `resultado/resumo.json`; o lote não está aprovado.

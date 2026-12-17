# Sonda DEMO offline do item 13, v1.2.0

Reconstruída a partir de `5fd9116`, que preserva a sonda bruta da [#336](https://github.com/Fabiuu/Omni-Day-Trade/issues/336). Esta versão não é uma cópia dos scripts históricos do Quadro. Não usa PC, conta, corretora ou dados reais. O teste roda o runner com transporte e respostas simulados.

## v1.2.0

- Alinha a série ao contrato vigente sem teto numérico por borda: os
  quatro pares de pernas disjuntas da fixture enviam na mesma janela,
  então cada episódio tem quatro envios de aquecimento e quatro medidos.
  Janela de medição e p95 ≤ 300 ms não mudam.

## v1.1.0

- Fixa `NUMBA_CACHE_DIR` antes do 1o import do numba no processo, para o
  cache em disco do JIT ser usado de fato: sem ele, o cache caía no
  `__pycache__` do pacote (só leitura no sandbox) e cada episódio
  recompilava do zero, deixando a thread de pré-aquecimento compilando no
  fechamento do loop (timeout de 60 s com o corpo já retornado). O
  pré-aquecimento continua; a janela de medição, o p95 ≤ 300 ms e o
  timeout de 60 s não mudam.
- Gancho de diagnóstico aos 55 s (antes do timeout): despeja as tarefas
  asyncio pendentes com pilha e o faulthandler despeja as threads. O
  gancho usa o módulo que o pytest de fato coletou e registra o
  agendamento e o disparo. Só loga, em stderr (o harness parseia o stdout
  como JSON); não toca a medição, o JSON nem o JUnit.

## Critério

- 10 episódios, em processos separados, com quatro envios de aquecimento seguidos de quatro envios medidos por episódio. Exclui os 40 aquecimentos. Não aceita série parcial.
- Usa o relógio monotônico do processo na janela da borda; fora dela, o tempo do cenário é virtual. Do início da persistência da decisão até o início da escrita no transporte simulado, deduz a união das esperas programadas A0/A1/B, identificadas e recortadas à mesma janela. Não deduz ACK nem espera por turno de outro contrato.
- Reporta mediana e p95 inclusivo residuais. O limite do p95 é 300 ms. O p50 é descritivo, não um segundo gate. A fixture verifica quatro envios distintos dentro da janela esperada e ausência de recusas por atraso.
- Série normal 0→9 e série inversa 9→0. Se o p95 de uma variar mais de 20% em relação à normal, investigar ordem e aquecimento antes de aceitar. A ordem varia a execução dos episódios; não muda a prioridade dos pares dentro do cenário.

## Executar

Em clone limpo, com Python 3.13 e as dependências de teste do repositório, em Linux com Bubblewrap. Os diretórios de saída devem ficar fora do checkout. Cada chamada escreve o JSON e o JUnit de um episódio; não sobrescreva evidência existente.

```bash
root=$(pwd -P)
py="$root/.venv/bin/python"
base=$(mktemp -d)
mkdir "$base/normal" "$base/inversa"
for ordem in normal inversa; do
  out="$base/$ordem"
  if [ "$ordem" = normal ]; then ids=$(seq 0 9); else ids=$(seq 9 -1 0); fi
  for n in $ids; do
    ep=$(printf '%02d' "$n")
    bwrap --unshare-net --die-with-parent --ro-bind / / --bind "$out" "$out" \
      --proc /proc --dev /dev --clearenv --setenv PATH /usr/bin:/bin \
      --setenv HOME "$out" --setenv TMPDIR "$out" \
      --setenv PYTHONDONTWRITEBYTECODE 1 --setenv PYTEST_BLOCK_EXTERNAL_SOCKET 1 \
      --setenv SONDA_ITEM13_SAIDA "$out" --chdir "$root" \
      "$py" -m pytest -q -p no:randomly -p no:cacheprovider \
      --basetemp "$out/pytest-$ep" --junitxml "$out/episodio-$ep.xml" \
      "scripts/rodar_sonda_item13_v1.py::test_serie_item13_v1[$n]" \
      > "$out/episodio-$ep.log" 2>&1 || exit $?
  done
  "$py" -m scripts.sonda_item13_v1 "$out" || exit $?
done
```

O smoke da suíte fica em `tests/test_sonda_item13_v1.py`; ele roda um episódio simulado e testa união de esperas, recorte, descarte de aquecimento e rejeição de séries incompletas. Uma amostra de `painel_ok` do Windows dry é prova de boot, não parte desta medição de latência.

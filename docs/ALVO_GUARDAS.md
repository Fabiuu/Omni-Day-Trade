# Alvo unico 'guardas'

Lista versionada: `tests/guardas.txt` (um arquivo de teste por linha, sem comentarios,
porque o pytest le `@arquivo` literalmente). Rode ANTES de qualquer "pronto":

    python -m pytest @tests/guardas.txt -p no:cacheprovider -o addopts= -m "not slow" \
      --deselect tests/test_guarda_lock_unico.py::test_lock_de_arquivo_so_nas_excecoes_conhecidas \
      --deselect tests/test_v22x37zz4_marcas_payout_log.py::test_chamadas_no_runner_sao_so_expressao_apos_a_sonda

Os 2 deselects ja constam, com motivo, em `tests/gate_deselect_ambos_os.txt` e
`tests/windows_gate_deselect.txt`. Cobre: sem_cripto, mapa/checa_modulos, locks
(unico, coletor), duplicatas, segredo/backup_senha_nunca_vaza, bind, layout, grid,
arquivos rastreados, AST de fallbacks. `tests/test_guardas_lista_completa.py` falha se
um teste de guarda novo (por nome) nao estiver na lista. Guarda nova entra na lista no
mesmo commit. Nao escolher guardas a mao.

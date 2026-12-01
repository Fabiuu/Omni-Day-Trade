from pathlib import Path

import scripts.aceite_1_live_demo as m

SRC = Path(m.__file__).read_text(encoding='utf-8')


def _allow_ast():
    import ast
    tree = ast.parse(SRC)
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == 'log_cycle':
            for c in ast.walk(n):
                if isinstance(c, ast.Tuple) and len(c.elts) > 50:
                    return {e.value for e in c.elts
                            if isinstance(e, ast.Constant)}
    raise AssertionError('allowlist nao encontrado')


def test_resumo_final_so_com_flag_e_antes_do_marcar_borda():
    i = SRC.index("_resumo_emite(log_cycle, entry_s, outcome,")
    ctx = SRC[i - 300:i + 700]
    assert "os.environ.get('ODT_RESUMO_FINAL') == '1'" in ctx
    assert "_RESUMO_CTL['pend'] == entry_s" in ctx
    assert ctx.index('_resumo_emite(') < ctx.index('_entries_puladas.add(entry_s)')


def test_saida_antecipada_fecha_na_janela_seguinte():
    i = SRC.index("'saida_antecipada')")
    ctx = SRC[i - 600:i + 300]
    assert "phase='window_open'" in SRC[i - 900:i]
    assert "_RESUMO_CTL['pend'] != entry_s" in ctx


def test_emite_uma_vez_e_limpa_pendencia():
    m._RESUMO_ESTADO.clear()
    m._RESUMO_ESTADO['frxAUDCAD'] = {'gate_reason': 'x', 'quorum': 5}
    m._RESUMO_CTL['pend'] = 100
    achados = []
    m._resumo_emite(lambda **kw: achados.append(kw), 100, 'saida_antecipada')
    assert m._RESUMO_CTL['pend'] is None and len(achados) == 1
    k = achados[0]
    assert k['gate_reason'] == 'resumo_ciclo' and k['entry_s'] == 100
    assert k['pares']['frxAUDCAD']['quorum'] == 5
    assert k['desfecho'] == 'saida_antecipada' and k['traded'] is False
    m._RESUMO_ESTADO.clear()


def test_estado_por_par_guarda_quorum_so_com_flag():
    i = SRC.index('_RESUMO_ESTADO[str(safe')
    ctx = SRC[i - 300:i + 300]
    assert "ODT_RESUMO_FINAL" in ctx
    for k in ("'quorum'", "'quorum_dir'", "'gate_reason'", "'direction'"):
        assert k in ctx


def test_campos_no_allowlist():
    a = _allow_ast()
    for k in ('pares', 'traded', 'desfecho', 'pipe_cancelado',
              'fallback_tentado'):
        assert k in a


def test_parada_fecha_pendente_uma_vez_sem_janela_nova():
    m._RESUMO_ESTADO.clear()
    m._RESUMO_ESTADO['frxEURUSD'] = {'gate_reason': 'halt', 'quorum': 3}
    m._RESUMO_CTL['pend'] = 200
    achados = []
    log = lambda **kw: achados.append(kw)
    assert m._resumo_fecha_parada(log, 'stopped_by_owner') is True
    assert m._resumo_fecha_parada(log, 'stopped_by_owner') is False
    assert len(achados) == 1
    assert achados[0]['entry_s'] == 200
    assert achados[0]['desfecho'] == 'stopped_by_owner'
    assert achados[0]['pares']['frxEURUSD']['quorum'] == 3
    assert m._RESUMO_CTL['pend'] is None
    m._RESUMO_ESTADO.clear()


def test_parada_sem_pendente_nao_emite_e_falha_de_log_conta():
    m._RESUMO_CTL['pend'] = None
    assert m._resumo_fecha_parada(lambda **k: 1 / 0, 'x') is False
    m._RESUMO_CTL['pend'] = 7
    antes = m._RESUMO_CTL['falhas']
    assert m._resumo_fecha_parada(lambda **k: 1 / 0, 'x') is False
    assert m._RESUMO_CTL['falhas'] == antes + 1
    assert m._RESUMO_CTL['pend'] is None


def test_finally_do_run_chama_fechamento_sob_flag():
    i = SRC.index("_resumo_fecha_parada(\n")
    assert "ODT_RESUMO_FINAL" in SRC[i - 200:i]


def _fresh(tmp_path):
    m._RESUMO_CTL.update(pend=None, root=str(tmp_path), recuperado=False)
    m._RESUMO_ESTADO.clear()


def test_kill_deixa_arquivo_e_proximo_boot_grava_interrompido(tmp_path):
    _fresh(tmp_path)
    assert m._resumo_persiste(300) is True          # janela abriu, depois kill
    arq = tmp_path / m._RESUMO_ORFAO
    assert arq.exists()
    # "novo processo": estado em memoria zerado
    _fresh(tmp_path)
    achados = []
    assert m._resumo_recupera(str(tmp_path),
                              lambda **kw: achados.append(kw)) is True
    assert len(achados) == 1
    k = achados[0]
    assert k['gate_reason'] == 'resumo_ciclo' and k['entry_s'] == 300
    assert k['desfecho'] == 'interrompido' and k['recuperado_no_boot'] is True
    assert not arq.exists()
    # segunda chamada no mesmo processo nao repete
    assert m._resumo_recupera(str(tmp_path), lambda **kw: achados.append(kw)) is False
    assert len(achados) == 1


def test_fim_normal_limpa_arquivo_e_boot_nao_recupera(tmp_path):
    _fresh(tmp_path)
    m._resumo_persiste(400)
    m._RESUMO_CTL['pend'] = 400
    m._resumo_emite(lambda **kw: None, 400, 'settled')
    assert not (tmp_path / m._RESUMO_ORFAO).exists()
    _fresh(tmp_path)
    achados = []
    assert m._resumo_recupera(str(tmp_path), lambda **kw: achados.append(kw)) is False
    assert achados == []


def test_arquivo_corrompido_conta_e_nao_derruba(tmp_path):
    _fresh(tmp_path)
    (tmp_path / m._RESUMO_ORFAO).write_text('{lixo')
    antes = m._RESUMO_CTL['falhas']
    assert m._resumo_recupera(str(tmp_path), lambda **kw: 1 / 0) is False
    assert m._RESUMO_CTL['falhas'] == antes + 1
    assert not (tmp_path / m._RESUMO_ORFAO).exists()


def test_janela_persiste_e_recupera_sob_flag():
    i = SRC.index("_resumo_recupera(work_root, log_cycle)")
    assert "ODT_RESUMO_FINAL" in SRC[i - 200:i]
    assert SRC[i:i + 900].count('_resumo_persiste(entry_s)') == 2

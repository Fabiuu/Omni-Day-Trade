import json

from test_launcher_demo_continuo import (
    Relogio,
    SpawnFalso,
    _cfg,
    _loop,
    _para_apos,
)


def _cycle_log_gate(work, gate):
    (work / 'cycle-log.jsonl').write_text(
        json.dumps({'gate_reason': gate}) + '\n', encoding='utf-8'
    )


def _eventos(work, nome):
    linhas = (work / 'launcher-continuo.jsonl').read_text(
        encoding='utf-8'
    ).splitlines()
    registros = [json.loads(linha) for linha in linhas]
    return [r for r in registros if r.get('evento') == nome]


def test_rede_falhando_20x_nao_gera_halt_e_backoff_chega_ao_teto(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_gate(work, 'session_failed_rede')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1] * 20 + [0])
    d, _ = _loop(cfg, rel, spawn, sentinela=_para_apos(21, spawn, work))
    assert d == 'stop'
    assert len(spawn.chamadas) == 21
    esperas = [e['espera_s'] for e in _eventos(work, 'sem_rede')]
    assert esperas == [30.0, 60.0, 120.0, 240.0] + [300.0] * 16
    assert not (work / 'HALT_SISTEMA').exists()
    assert _eventos(work, 'crash') == []



def test_rede_volta_retoma_e_limpa_o_aviso_de_estado(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_gate(work, 'session_failed_rede')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1, 1, 0])
    d, _ = _loop(cfg, rel, spawn, sentinela=_para_apos(3, spawn, work))
    assert d == 'stop'
    assert len(spawn.chamadas) == 3
    assert [e['espera_s'] for e in _eventos(work, 'sem_rede')] == [30.0, 60.0]
    estado = json.loads(
        (work / 'launcher-continuo-estado.json').read_text(encoding='utf-8')
    )
    assert 'rede' not in estado
    assert estado['ultimo_terminal'] == spawn.chamadas[-1][0]


def test_auth_falhando_gera_halt_com_motivo_apos_o_limite(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_gate(work, 'session_failed_auth')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1] * 6)
    d, motivo = _loop(cfg, rel, spawn)
    assert (d, motivo) == ('halt', 'rate_limited')
    assert len(spawn.chamadas) == 6
    assert _eventos(work, 'sem_rede') == []
    crashes = _eventos(work, 'crash')
    assert crashes and all(
        c['motivo'] == 'gate_reason=session_failed_auth' for c in crashes
    )
    assert (work / 'HALT_SISTEMA').exists()


def test_backoff_reinicia_apos_episodio_bom(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_gate(work, 'session_failed_rede')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1, 1, 0, 1, 0])
    d, _ = _loop(cfg, rel, spawn, sentinela=_para_apos(5, spawn, work))
    assert d == 'stop'
    assert len(spawn.chamadas) == 5
    esperas = [e['espera_s'] for e in _eventos(work, 'sem_rede')]
    assert esperas == [30.0, 60.0, 30.0]


def test_estado_mostra_sem_rede_durante_a_espera(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_gate(work, 'session_failed_rede')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1, 0])
    vistos = []

    def dormir(segundos):
        caminho = work / 'launcher-continuo-estado.json'
        if segundos >= 10.0 and caminho.exists():
            estado = json.loads(caminho.read_text(encoding='utf-8'))
            vistos.append(estado.get('rede'))
        rel.dormir(segundos)

    d, _ = _loop(
        cfg, rel, spawn, dormir=dormir, sentinela=_para_apos(2, spawn, work)
    )
    assert d == 'stop'
    assert 'sem rede, tentando de novo' in vistos


def test_halt_durante_a_espera_sai_em_ate_10s_sem_novo_spawn(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_gate(work, 'session_failed_rede')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1, 0])
    dormidas = []

    def dormir(segundos):
        dormidas.append(segundos)
        if len(dormidas) == 2:
            (work / 'HALT_SISTEMA').write_text('{}', encoding='utf-8')
        rel.dormir(segundos)

    d, _ = _loop(cfg, rel, spawn, dormir=dormir)
    assert d == 'stop'
    assert len(spawn.chamadas) == 1
    assert dormidas[0] == 10.0 and dormidas[1] == 10.0
    assert len(dormidas) == 2


def test_rede_desde_gravado_na_espera_e_limpo_ao_voltar(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_gate(work, 'session_failed_rede')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1, 1, 0])
    desdes = []

    def dormir(segundos):
        caminho = work / 'launcher-continuo-estado.json'
        if caminho.exists():
            estado = json.loads(caminho.read_text(encoding='utf-8'))
            if 'rede_desde' in estado:
                desdes.append(estado['rede_desde'])
        rel.dormir(segundos)

    d, _ = _loop(
        cfg, rel, spawn, dormir=dormir, sentinela=_para_apos(3, spawn, work)
    )
    assert d == 'stop'
    assert desdes and len(set(desdes)) == 1
    assert 1_000_000.0 <= desdes[0] <= 1_003_600.0
    final = json.loads(
        (work / 'launcher-continuo-estado.json').read_text(encoding='utf-8')
    )
    assert 'rede_desde' not in final


def test_sem_rede_longa_avisa_uma_vez_apos_30_min_sem_halt(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_gate(work, 'session_failed_rede')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1] * 20 + [0])
    d, _ = _loop(cfg, rel, spawn, sentinela=_para_apos(21, spawn, work))
    assert d == 'stop'
    longas = _eventos(work, 'sem_rede_longa')
    assert len(longas) == 1
    assert longas[0]['segundos'] >= 1800.0
    assert not (work / 'HALT_SISTEMA').exists()


def test_sem_rede_curta_nao_avisa_sem_rede_longa(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_gate(work, 'session_failed_rede')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1, 1, 0])
    d, _ = _loop(cfg, rel, spawn, sentinela=_para_apos(3, spawn, work))
    assert d == 'stop'
    assert _eventos(work, 'sem_rede_longa') == []


def test_linha_antiga_de_rede_de_outro_run_id_nao_vira_loop_infinito(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    (work / 'cycle-log.jsonl').write_text(
        json.dumps({'run_id': 'ep-1-a1-l1',
                    'gate_reason': 'session_failed_rede'}) + '\n',
        encoding='utf-8',
    )
    rel = Relogio(1_000_000.0)
    chamadas = []

    def spawn(cfg_, borda):
        chamadas.append(borda)
        return type('RC', (), {'returncode': 1,
                               'odt_run_id': 'ep-2-a1-l2'})()

    d, motivo = _loop(cfg, rel, spawn)
    assert (d, motivo) == ('halt', 'crash_sem_motivo')
    assert len(chamadas) == 1
    assert _eventos(work, 'sem_rede') == []
    assert (work / 'HALT_SISTEMA').exists()

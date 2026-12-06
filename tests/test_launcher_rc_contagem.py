"""TDD: saida_rc_contagem deve acumular returncodes por loop_continuo."""

import json
import os

from tests.test_launcher_demo_continuo import (
    Relogio,
    SpawnFalso,
    _cfg,
    _cycle_log_com_motivo,
    _loop,
    _para_apos,
)


def _eventos(work):
    texto = (work / 'launcher-continuo.jsonl').read_text(encoding='utf-8')
    return [json.loads(linha) for linha in texto.splitlines()]


def _saidas(eventos):
    return [evento for evento in eventos
            if evento['evento'] == 'saida']


def _contagens(eventos):
    return [evento for evento in eventos
            if evento['evento'] == 'saida_rc_contagem']


def _commits_episodio(eventos):
    return [evento for evento in eventos
            if evento['evento'] == 'runner_commit_episodio']


def test_rc0_um_episodio_registra_contagem_inicial(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[0])

    _loop(cfg, rel, spawn, sentinela=_para_apos(1, spawn, work))

    eventos = _eventos(work)
    contagens = _contagens(eventos)
    assert contagens == [{
        'evento': 'saida_rc_contagem',
        'episodio': 1,
        'returncode': 0,
        'contagem_rc': {'0': 1},
        'resumo': 'rc0=1',
        'pid': os.getpid(),
        'ts': round(1_000_000.0, 3),
    }]


def test_rc0_nao_cria_chave_outros(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[0])

    _loop(cfg, rel, spawn, sentinela=_para_apos(1, spawn, work))

    contagem = _contagens(_eventos(work))[0]
    assert contagem['contagem_rc'] == {'0': 1}
    assert 'outros' not in contagem['contagem_rc']
    assert contagem['resumo'] == 'rc0=1'


def test_rc6_rc6_rc0_acumula_contagens_no_mesmo_loop(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_com_motivo(work)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[6, 6, 0])

    _loop(cfg, rel, spawn, sentinela=_para_apos(3, spawn, work))

    contagens = _contagens(_eventos(work))
    assert [evento['contagem_rc'] for evento in contagens] == [
        {'6': 1},
        {'6': 2},
        {'0': 1, '6': 2},
    ]
    assert [evento['resumo'] for evento in contagens] == [
        'rc6=1',
        'rc6=2',
        'rc0=1 rc6=2',
    ]


def test_saida_original_precede_contagem_e_mantem_chaves(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_com_motivo(work)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[6, 0])

    _loop(cfg, rel, spawn, sentinela=_para_apos(2, spawn, work))

    eventos = _eventos(work)
    saidas = _saidas(eventos)
    contagens = _contagens(eventos)
    assert len(saidas) == len(contagens) == 2
    for indice, saida in enumerate(saidas):
        assert set(saida) == {'evento', 'episodio', 'borda_alvo',
                              'returncode'}
        contagem = contagens[indice]
        assert contagem['episodio'] == saida['episodio']
        assert contagem['returncode'] == saida['returncode']
        assert eventos.index(saida) < eventos.index(contagem)
        seguinte = eventos[eventos.index(saida) + 1]
        assert seguinte == contagem


def test_rc4_stop_dono_conta_antes_de_parar(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[4])

    destino, detalhe = _loop(cfg, rel, spawn)

    assert (destino, detalhe) == ('stop', 'stopped_by_owner')
    contagens = _contagens(_eventos(work))
    assert contagens == [{
        'evento': 'saida_rc_contagem',
        'episodio': 1,
        'returncode': 4,
        'contagem_rc': {'4': 1},
        'resumo': 'rc4=1',
        'pid': os.getpid(),
        'ts': round(1_000_000.0, 3),
    }]


def test_rc1_e_rc8_tem_chaves_conhecidas(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_com_motivo(work)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1, 8])

    _loop(cfg, rel, spawn, sentinela=_para_apos(2, spawn, work))

    contagens = _contagens(_eventos(work))
    assert [(evento['contagem_rc'], evento['resumo'])
            for evento in contagens] == [
        ({'1': 1}, 'rc1=1'),
        ({'1': 1, '8': 1}, 'rc1=1 rc8=1'),
    ]


def test_rc_none_conta_em_outros(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[None])

    _loop(cfg, rel, spawn, sentinela=_para_apos(1, spawn, work))

    contagem = _contagens(_eventos(work))[0]
    assert contagem['returncode'] is None
    assert contagem['contagem_rc'] == {'outros': 1}
    assert contagem['resumo'] == 'outros=1'


def test_rc_137_conta_em_outros(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[137])

    _loop(cfg, rel, spawn, sentinela=_para_apos(1, spawn, work))

    contagem = _contagens(_eventos(work))[0]
    assert contagem['returncode'] == 137
    assert contagem['contagem_rc'] == {'outros': 1}
    assert contagem['resumo'] == 'outros=1'


def test_rc137_e_rc6_agrupam_outros_e_conhecido(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_com_motivo(work)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[137, 6])

    _loop(cfg, rel, spawn, sentinela=_para_apos(2, spawn, work))

    contagens = _contagens(_eventos(work))
    assert [evento['contagem_rc'] for evento in contagens] == [
        {'outros': 1},
        {'6': 1, 'outros': 1},
    ]
    assert [evento['resumo'] for evento in contagens] == [
        'outros=1',
        'rc6=1 outros=1',
    ]


def test_runner_commit_episodio_antes_de_cada_saida(tmp_path):
    (tmp_path / '.git').mkdir()
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_com_motivo(work)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[6, 0])

    _loop(cfg, rel, spawn, sentinela=_para_apos(2, spawn, work),
          git_head=lambda _root: cfg.runner_commit)

    eventos = _eventos(work)
    commits = _commits_episodio(eventos)
    saidas = _saidas(eventos)
    assert len(commits) == len(saidas) == 2
    declarado = cfg.runner_commit[:12]
    for episodio, (commit, saida) in enumerate(
            zip(commits, saidas), start=1):
        assert set(commit) == {
            'evento', 'episodio', 'declarado', 'atual', 'diverge',
            'pid', 'ts'}
        assert {chave: valor for chave, valor in commit.items()
                if chave != 'ts'} == {
            'evento': 'runner_commit_episodio',
            'episodio': episodio,
            'declarado': declarado,
            'atual': declarado,
            'diverge': False,
            'pid': os.getpid(),
        }
        assert isinstance(commit['ts'], float)
        assert episodio == saida['episodio']
        assert eventos.index(commit) < eventos.index(saida)


def test_runner_commit_divergente_para_antes_do_spawn(tmp_path):
    (tmp_path / '.git').mkdir()
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[0])

    destino, detalhe = _loop(
        cfg, rel, spawn, git_head=lambda _root: 'b' * 40)

    assert (destino, detalhe) == ('runner_commit_diverge', [])
    assert spawn.chamadas == []
    eventos = _eventos(work)
    assert not _saidas(eventos)
    assert not _commits_episodio(eventos)
    assert {'evento': 'runner_commit_diverge'} in eventos


def test_runner_commit_episodio_nunca_diverge_no_caminho_normal(tmp_path):
    (tmp_path / '.git').mkdir()
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_com_motivo(work)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[6, 0])

    _loop(cfg, rel, spawn, sentinela=_para_apos(2, spawn, work),
          git_head=lambda _root: cfg.runner_commit)

    eventos = _eventos(work)
    assert all(evento['evento'] != 'runner_commit_diverge'
               for evento in eventos)
    assert all(
        evento['evento'] != 'runner_commit_episodio'
        or evento['diverge'] is False
        for evento in eventos
    )


def test_runner_commit_muda_no_meio_para_antes_do_spawn(tmp_path):
    (tmp_path / '.git').mkdir()
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[0, 0])

    destino, detalhe = _loop(
        cfg, rel, spawn,
        sentinela=_para_apos(2, spawn, work),
        git_head=lambda _root: (cfg.runner_commit
                                if not spawn.chamadas else 'b' * 40),
    )

    assert (destino, detalhe) == ('runner_commit_diverge', [])
    assert len(spawn.chamadas) == 1
    eventos = _eventos(work)
    commits = _commits_episodio(eventos)
    saidas = _saidas(eventos)
    assert len(commits) == 2
    assert len(saidas) == 1
    assert commits[0]['diverge'] is False
    assert commits[1]['diverge'] is True
    assert commits[1]['atual'] == ('b' * 40)[:12]
    indice_ultimo_commit = eventos.index(commits[-1])
    assert {'evento': 'runner_commit_diverge'} in eventos[
        indice_ultimo_commit + 1:]
    assert [saida['episodio'] for saida in saidas] == [1]
    assert all(evento['evento'] != 'saida' or evento['episodio'] == 1
               for evento in eventos)


def test_runner_commit_erro_de_leitura_no_meio_para(tmp_path):
    (tmp_path / '.git').mkdir()
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[0, 0])

    def git_head(_root):
        if not spawn.chamadas:
            return cfg.runner_commit
        raise RuntimeError('head indisponivel')

    destino, detalhe = _loop(
        cfg, rel, spawn,
        sentinela=_para_apos(2, spawn, work),
        git_head=git_head,
    )

    assert (destino, detalhe) == ('runner_commit_diverge', [])
    assert len(spawn.chamadas) == 1
    commits = _commits_episodio(_eventos(work))
    assert len(commits) == 2
    assert commits[-1]['atual'] is None
    assert commits[-1]['diverge'] is True


def test_eventos_novos_carimbam_pid_e_ts(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_com_motivo(work)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[6, 0])

    _loop(cfg, rel, spawn, sentinela=_para_apos(2, spawn, work))

    eventos = _eventos(work)
    carimbados = [evento for evento in eventos
                  if evento['evento'] in {
                      'saida_rc_contagem', 'runner_commit_episodio'}]
    assert carimbados
    for evento in carimbados:
        assert evento['pid'] == os.getpid()
        assert isinstance(evento['ts'], float)
    carimbos = [evento['ts'] for evento in carimbados]
    assert carimbos == sorted(carimbos)
    assert all(
        evento['evento'] != 'runner_commit_episodio'
        or evento['diverge'] is False
        for evento in eventos
    )


def test_contagem_nao_vaza_entre_loops(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_com_motivo(work)
    rel = Relogio(1_000_000.0)
    primeiro = SpawnFalso(rel, rcs=[6, 0])

    _loop(cfg, rel, primeiro,
          sentinela=_para_apos(2, primeiro, work))
    (work / 'STOP_DONO').unlink()
    segundo = SpawnFalso(rel, rcs=[0])

    _loop(cfg, rel, segundo,
          sentinela=_para_apos(1, segundo, work))

    contagens = _contagens(_eventos(work))
    bases = [
        {
            'evento': 'saida_rc_contagem',
            'episodio': 1,
            'returncode': 6,
            'contagem_rc': {'6': 1},
            'resumo': 'rc6=1',
        },
        {
            'evento': 'saida_rc_contagem',
            'episodio': 2,
            'returncode': 0,
            'contagem_rc': {'0': 1, '6': 1},
            'resumo': 'rc0=1 rc6=1',
        },
        {
            'evento': 'saida_rc_contagem',
            'episodio': 1,
            'returncode': 0,
            'contagem_rc': {'0': 1},
            'resumo': 'rc0=1',
        },
    ]
    assert len(contagens) == len(bases) == 3
    for contagem, base in zip(contagens, bases):
        assert {chave: valor for chave, valor in contagem.items()
                if chave != 'ts'} == {**base, 'pid': os.getpid()}
        assert isinstance(contagem['ts'], float)
    carimbos = [contagem['ts'] for contagem in contagens]
    assert carimbos == sorted(carimbos)


def test_runner_commit_episodio_atual_vem_do_git_head(tmp_path):
    (tmp_path / '.git').mkdir()
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[0])

    _loop(cfg, rel, spawn, sentinela=_para_apos(1, spawn, work),
          git_head=lambda _root: cfg.runner_commit)

    commits = _commits_episodio(_eventos(work))
    assert len(commits) == 1
    assert commits[0]['atual'] == cfg.runner_commit[:12]

"""v22x37zz18: PAUSA_NORMAL vale tambem quando o episodio anterior termina
depois de esperar_ate (janela pre-borda ja aberta). Antes, o gate ficava so
dentro do while de espera e o spawn saia imediato."""
from tests.test_launcher_demo_continuo import (Relogio, SpawnFalso, _cfg,
                                               _loop)
from scripts.launcher_demo_continuo import sentinela_presente


def test_pausa_com_janela_ja_aberta_nao_spawna_ate_retomar(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    pausa = work / 'PAUSA_NORMAL'
    pausa.touch()
    # 1_000_000 % 900 = 100: a proxima borda e 1_000_800 e a janela
    # (alvo-900 = 999_900) JA esta aberta: esperar_ate < agora.
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    ciclos = {'n': 0}

    def sentinela(_w):
        if spawn.chamadas:
            (work / 'STOP_DONO').touch()
        else:
            ciclos['n'] += 1
            if ciclos['n'] == 6:
                pausa.unlink()  # RETOMAR
        return sentinela_presente(str(work))

    d, det = _loop(cfg, rel, spawn, sentinela=sentinela)
    assert (d, det) == ('stop', 'STOP_DONO')
    assert len(spawn.chamadas) >= 1
    # Nenhum spawn enquanto a pausa existiu: o 1o spawn so ocorre depois
    # de varias dormidas de 5 s do gate de pausa.
    assert ciclos['n'] >= 6
    assert len(rel.sleeps) >= 5
    assert rel.t[0] > 1_000_000.0 + 20


def test_pausa_nunca_spawna_enquanto_existir(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    (work / 'PAUSA_NORMAL').touch()
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    n = {'i': 0}

    def sentinela(_w):
        n['i'] += 1
        if n['i'] > 30:
            (work / 'STOP_DONO').touch()
        return sentinela_presente(str(work))

    d, det = _loop(cfg, rel, spawn, sentinela=sentinela)
    assert (d, det) == ('stop', 'STOP_DONO')
    assert spawn.chamadas == []

import time

from engine.data import stooq_fng as sf


def test_falha_fecha_breaker_e_nao_repete_fetch(tmp_path):
    chamadas = []

    def pendura(url):
        chamadas.append(url)
        time.sleep(0.05)
        return None

    inicio = time.monotonic()
    assert sf.stooq_fechamentos(tmp_path, 'frxEURUSD', agora=1000.0,
                                fetch_fn=pendura) is None
    for simbolo in ('frxGBPUSD', 'frxUSDJPY', 'frxAUDUSD'):
        assert sf.stooq_fechamentos(tmp_path, simbolo, agora=1001.0,
                                    fetch_fn=pendura) is None
    assert len(chamadas) == 2  # 2a falha fecha; resto nem busca
    assert time.monotonic() - inicio < 0.2


def test_breaker_expira_e_cache_positivo_continua(tmp_path):
    csv = b'Date,Open,High,Low,Close,Volume\n2026-01-01,1,1,1,1.1,0\n'
    assert sf.stooq_fechamentos(tmp_path, 'frxEURUSD', agora=1000.0,
                                fetch_fn=lambda u: None) is None
    assert sf.stooq_fechamentos(tmp_path, 'frxAUDUSD', agora=1000.0,
                                fetch_fn=lambda u: None) is None
    # dentro dos 30 min: nem com fetch bom busca de novo
    assert sf.stooq_fechamentos(tmp_path, 'frxGBPUSD', agora=1100.0,
                                fetch_fn=lambda u: csv) is None
    # expirado: busca e grava cache
    assert sf.stooq_fechamentos(tmp_path, 'frxGBPUSD', agora=3000.0,
                                fetch_fn=lambda u: csv) == [1.1]

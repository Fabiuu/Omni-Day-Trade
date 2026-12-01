"""update1 (passo 3, Quadro 30/11): telemetria Atlas no payload do
relay - ajuste pos-direcao do journal + ts_epoch da linha, sanitizado;
ausente/invalido = None (a UI mostra 'aguardando', NUNCA inventa)."""
import json

from engine.application.forex_demo_relay import montar_status

VOTOS = {'favor': {'action': 'CALL', 'confidence': 0.8}}

ATLAS_REAL = {'agent': 'analyst_context_score', 'available': True,
              'adjustment': -0.05, 'adjusted_confidence': 0.65,
              'reason': 'usd_proxy_alinhado', 'calibrated': False,
              'rationale': 'texto interno que NUNCA trafega'}

ATLAS_LEGADO = {'agent': 'analyst_context_score', 'available': True,
                'adjustment': 0.0, 'adjusted_confidence': None,
                'reason': 'ajuste_nao_aplicado_neste_caminho'}


def _semeia(tmp_path, linha):
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps(linha) + '\n', encoding='utf-8')


def test_atlas_real_no_payload_com_ts_da_linha(tmp_path):
    _semeia(tmp_path, {'symbol': 'frxEURUSD', 'votes': VOTOS,
                       'atlas': ATLAS_REAL, 'ts_epoch': 111})
    atlas = montar_status(tmp_path, utc=lambda: 12 * 3600)['atlas']
    assert atlas['available'] is True
    assert atlas['adjustment'] == -0.05
    assert atlas['adjusted_confidence'] == 0.65
    assert atlas['reason'] == 'usd_proxy_alinhado'
    assert atlas['calibrated'] is False
    assert atlas['ts_epoch'] == 111
    # rationale/texto interno NUNCA trafega
    assert 'rationale' not in atlas
    assert set(atlas) == {'available', 'adjustment', 'adjusted_confidence',
                          'reason', 'calibrated', 'ts_epoch'}


def test_atlas_legado_zero_preservado(tmp_path):
    # ciclo sem direcao: ajuste 0.0 real e telemetria valida
    _semeia(tmp_path, {'symbol': 'frxEURUSD', 'votes': VOTOS,
                       'atlas': ATLAS_LEGADO, 'ts_epoch': 222})
    atlas = montar_status(tmp_path, utc=lambda: 12 * 3600)['atlas']
    assert atlas['adjustment'] == 0.0
    assert atlas['adjusted_confidence'] is None
    assert atlas['reason'] == 'ajuste_nao_aplicado_neste_caminho'
    assert atlas['ts_epoch'] == 222


def test_sem_atlas_na_linha_e_none(tmp_path):
    _semeia(tmp_path, {'symbol': 'frxEURUSD', 'votes': VOTOS,
                       'ts_epoch': 333})
    assert montar_status(tmp_path, utc=lambda: 12 * 3600)['atlas'] is None


def test_atlas_invalido_nunca_levanta_nem_inventa(tmp_path):
    _semeia(tmp_path, {'symbol': 'frxEURUSD', 'votes': VOTOS,
                       'atlas': 'lixo', 'ts_epoch': 444})
    assert montar_status(tmp_path, utc=lambda: 12 * 3600)['atlas'] is None
    _semeia(tmp_path, {'symbol': 'frxEURUSD', 'votes': VOTOS,
                       'atlas': {'available': 'sim', 'adjustment': 'x',
                                 'adjusted_confidence': True,
                                 'reason': 42, 'calibrated': 'sim',
                                 'ts_epoch': 'ontem'},
                       'ts_epoch': 555})
    atlas = montar_status(tmp_path, utc=lambda: 12 * 3600)['atlas']
    assert atlas == {'available': False, 'adjustment': None,
                     'adjusted_confidence': None, 'reason': None,
                     'calibrated': False, 'ts_epoch': 555}


def test_reason_sanitizado_e_limitado(tmp_path):
    sujo = 'motivo com\nquebra e ' + 'x' * 200
    _semeia(tmp_path, {'symbol': 'frxEURUSD', 'votes': VOTOS,
                       'atlas': dict(ATLAS_REAL, reason=sujo),
                       'ts_epoch': 666})
    atlas = montar_status(tmp_path, utc=lambda: 12 * 3600)['atlas']
    assert type(atlas['reason']) is str
    assert len(atlas['reason']) <= 64
    assert '\n' not in atlas['reason']

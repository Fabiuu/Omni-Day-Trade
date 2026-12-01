"""Registro do anti_overfit no bloco 'o que aprendeu' do relay (somente leitura)."""
from engine.application.forex_demo_relay import montar_status
from test_v22x36f_numeric_learning import _rec, _loja


def _semeia(tmp_path, n_antigos, n_novos, res_novos):
    regs = [_rec(1000 + i, 'CALL', 'win', settled=1800000000 + i) for i in range(n_antigos)]
    regs += [_rec(5000 + i, 'CALL', res_novos, settled=1800200000 + i) for i in range(n_novos)]
    _loja(tmp_path, regs)


def test_registro_lista_feature_w_antes_depois_z(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    monkeypatch.setenv('ODT_ANTI_OVERFIT', '1')
    _semeia(tmp_path, 60, 50, 'loss')
    bloco = montar_status(tmp_path, utc=lambda: 12 * 3600)['aprendizado']
    enc = bloco['anti_overfit']['encolhidos']
    assert enc and {'feature', 'w_antes', 'w_depois', 'z'} == set(enc[0])
    e = next(x for x in enc if x['feature'] == 'ema_cross')
    assert e['z'] < -1.64
    assert min(e['w_antes'], 1.0) <= e['w_depois'] <= max(e['w_antes'], 1.0)
    assert bloco['features']['ema_cross'] == e['w_antes']  # painel mostra o peso do aprendizado, sem alterar


def test_lista_vazia_quando_nao_agiu(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    monkeypatch.setenv('ODT_ANTI_OVERFIT', '1')
    _semeia(tmp_path, 60, 50, 'win')
    bloco = montar_status(tmp_path, utc=lambda: 12 * 3600)['aprendizado']
    assert bloco['anti_overfit'] == {'encolhidos': []}


def test_flag_off_sem_chave(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    monkeypatch.delenv('ODT_ANTI_OVERFIT', raising=False)
    _semeia(tmp_path, 60, 50, 'loss')
    bloco = montar_status(tmp_path, utc=lambda: 12 * 3600)['aprendizado']
    assert 'anti_overfit' not in bloco


def test_work_root_como_str_tambem_traz_aprendizado_e_anti_overfit(tmp_path, monkeypatch):
    # o painel passa forex_root como str (env); antes o bloco sumia em silencio
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    monkeypatch.setenv('ODT_ANTI_OVERFIT', '1')
    _semeia(tmp_path, 60, 50, 'loss')
    com_path = montar_status(tmp_path, utc=lambda: 12 * 3600)['aprendizado']
    com_str = montar_status(str(tmp_path), utc=lambda: 12 * 3600)['aprendizado']
    assert com_str is not None and com_str == com_path

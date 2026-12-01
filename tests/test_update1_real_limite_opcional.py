"""Guardas do ajuste 15:03/15:05: limite diario REAL OPCIONAL.
Stake e pin obrigatorios; limite vazio ativa com aviso; limite presente
invalido RECUSA (nunca tratado como vazio)."""
import pytest

from engine.ops import real_config, real_guard


def test_ativar_sem_limite_grava_marcador(tmp_path):
    cfg = real_config.ativar(1.0, None, 'pin123', root=tmp_path, now=100)
    assert cfg['real_ativo'] is True
    assert cfg['real_limite_diario'] is None
    assert cfg['sem_limite_diario'] is True
    lida = real_config.carregar(tmp_path)
    assert lida['sem_limite_diario'] is True
    assert real_config.ativo_e_valido(lida) is True


def test_ativar_com_limite_regressao(tmp_path):
    cfg = real_config.ativar(1.0, 10.0, 'pin123', root=tmp_path, now=100)
    assert cfg['sem_limite_diario'] is False
    assert real_config.ativo_e_valido(cfg) is True


def test_limite_invalido_recusa_com_motivo(tmp_path):
    for ruim in (0, -5, float('nan'), float('inf'), 'abc', True):
        with pytest.raises(real_config.AtivacaoRecusada) as exc:
            real_config.ativar(1.0, ruim, 'pin123', root=tmp_path)
        assert str(exc.value) == 'limite_invalido'
    assert real_config.carregar(tmp_path)['real_ativo'] is False


def test_stake_ou_pin_invalidos_seguem_recusando(tmp_path):
    for stake, pin in ((None, 'pin123'), (0, 'pin123'), (1.0, ''),
                       (1.0, None), ('x', 'pin123')):
        with pytest.raises(real_config.AtivacaoRecusada) as exc:
            real_config.ativar(stake, None, pin, root=tmp_path)
        assert str(exc.value) == 'parametros_invalidos'


def test_guard_sem_limite_nao_bloqueia(tmp_path):
    cfg = real_config.ativar(1.0, None, 'pin123', root=tmp_path, now=100)
    real_config.registrar_clique(root=tmp_path)
    real_guard.assert_dentro_do_limite(cfg, 10**6)  # perda enorme: sem clamp


def test_guard_com_limite_bloqueia_regressao(tmp_path):
    cfg = real_config.ativar(1.0, 10.0, 'pin123', root=tmp_path, now=100)
    real_guard.assert_dentro_do_limite(cfg, 5.0)
    with pytest.raises(real_guard.RealGuardBlocked):
        real_guard.assert_dentro_do_limite(cfg, 10.0)


def test_guard_limite_presente_invalido_fail_closed():
    cfg = {'real_limite_diario': -3}
    with pytest.raises(real_guard.RealGuardBlocked):
        real_guard.assert_dentro_do_limite(cfg, 0.0)


def test_config_antiga_sem_marcador_le_false(tmp_path):
    import json
    p = tmp_path / 'config' / 'real.json'
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({'real_ativo': True, 'real_stake': 1.0,
                             'real_limite_diario': 10.0,
                             'real_account_pin': 'pin123',
                             'ativado_em': 1}), encoding='utf-8')
    cfg = real_config.carregar(tmp_path)
    assert cfg['sem_limite_diario'] is False
    assert real_config.ativo_e_valido(cfg) is True

"""Preflight fail-closed do payload instalado (#347).

Causa: analysis/ ficou fora do payload e o app INSTALOU quebrado — so
falhou na rota do medidor (500) quando a sonda chamou. Agora o
build_payload grava app/PACOTES_ESPERADOS.txt com o que copiou e o
bootstrap confere: faltando qualquer pacote, o app NAO sobe e diz os
nomes. Teste negativo pedido pelo dono: payload sem um modulo tem que
falhar com mensagem clara, nao instalar quebrado.
"""
import json

import pytest

import engine.application.omni_app_bootstrap as boot


def _install(tmp_path, modulos, presentes=(), empacotado=False):
    app = tmp_path / 'app'
    app.mkdir(parents=True)
    if modulos is not None:
        (app / 'PACOTES_ESPERADOS.txt').write_text(
            '\n'.join(modulos) + '\n', encoding='utf-8')
    if empacotado:
        # payload instalado carrega COMMIT na raiz do install_dir
        (tmp_path / 'COMMIT').write_text('a' * 40, encoding='utf-8')
    for m in presentes:
        (app / m).mkdir(parents=True)
    return tmp_path


def test_sem_lista_nao_confere_nada(tmp_path):
    _install(tmp_path, None)
    assert boot._modulos_esperados(tmp_path) == []
    boot._confere_modulos_payload(tmp_path)  # nao levanta


def test_empacotado_antigo_sem_lista_nao_bloqueia(tmp_path):
    # instalacao ANTERIOR a lista (COMMIT sem PACOTES_ESPERADOS.txt,
    # como o 356cad03 do PC): update por cima nao pode ser bloqueado
    # pelo preflight — sem lista nao ha o que conferir.
    _install(tmp_path, None, presentes=['engine'], empacotado=True)
    boot._confere_modulos_payload(tmp_path)  # nao levanta


def test_payload_completo_passa(tmp_path):
    _install(tmp_path, ['engine', 'analysis'],
             presentes=['engine', 'analysis'])
    boot._confere_modulos_payload(tmp_path)  # nao levanta


def test_negativo_modulo_ausente_falha_com_os_nomes(tmp_path):
    # o caso do #347: lista pede analysis, o payload veio sem ele
    _install(tmp_path, ['engine', 'analysis'], presentes=['engine'])
    with pytest.raises(boot.PayloadIncompleto) as exc:
        boot._confere_modulos_payload(tmp_path)
    assert str(exc.value) == 'analysis'


def test_negativo_main_reporta_json_claro_e_rc1(tmp_path, capsys):
    _install(tmp_path, ['analysis', 'engine', 'scripts'],
             presentes=['engine'])
    rc = boot.main(['--install-dir', str(tmp_path)])
    assert rc == 1
    saida = json.loads(capsys.readouterr().out)
    assert saida == {'payload_incompleto': ['analysis', 'scripts'],
                     'como_corrigir': 'baixe e reinstale o pacote '
                     'completo do Omni Day Trade'}


def test_montar_plano_falha_antes_de_pedir_token(tmp_path):
    _install(tmp_path, ['analysis'], presentes=[])
    with pytest.raises(boot.PayloadIncompleto):
        boot.montar_plano(tmp_path)

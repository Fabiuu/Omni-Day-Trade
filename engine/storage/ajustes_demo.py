"""Interruptores da tela de Ajustes (itens 1/21 + regra 20).

Toggles persistidos em <work_root>/config-local.json pela tela de
Ajustes (POST /config/preferencias do config_local), lidos pelo runner
a cada ciclo (aplicados no proximo ciclo sem reiniciar). Os demo96 so
valem com o perfil DEMO 96; a regra 20 (filtro sombra de confianca
fraca) vale no plano da borda sempre que lida, e o padrao DESLIGADO
faz a confianca fraca comprar.

Padrao de fabrica: TODOS DESLIGADOS (frentes 5/6). Ligar
demo96_sem_entradas_forcadas na engrenagem faz sem quorum nao operar
(vai pra sombra medida); kelly_gate_ativo ligado libera o gate Kelly
do runner (que ainda exige o historico minimo, fail-closed).

Fail-closed: arquivo ausente, JSON invalido ou valor nao-booleano =
padrao de fabrica acima, nunca derruba o ciclo.
"""
import json
import logging
import os
from pathlib import Path

CHAVES = ('demo96_sem_entradas_forcadas', 'demo96_vol_extrema_sombra',
          'regra20_sombra_confianca_fraca', 'kelly_gate_ativo')
# Padrao de fabrica por chave: todos DESLIGADOS (opt-in na engrenagem).
PADRAO = {'demo96_sem_entradas_forcadas': False,
          'demo96_vol_extrema_sombra': False,
          'regra20_sombra_confianca_fraca': False,
          'kelly_gate_ativo': False}
_LOG = logging.getLogger(__name__)


def _avisa_invalido(motivo, chave=None):
    # Diagnostico apenas. OFF desliga avisos, nao altera os toggles.
    if os.environ.get('ODT_FLAG_ITEM21_TOGGLE_DIAG', '1') != '1':
        return
    if chave in CHAVES:
        _LOG.warning('ajustes_demo: %s chave=%s', motivo, chave)
    else:
        _LOG.warning('ajustes_demo: %s', motivo)



def le_toggles(work_root):
    """Le os toggles do config-local.json.

    Ausente/invalido/tipo errado = PADRAO de fabrica (tudo
    desligado), nunca levanta."""
    saida = dict(PADRAO)
    try:
        texto = (Path(work_root) / 'config-local.json').read_text(
            encoding='utf-8')
    except OSError:
        return saida
    except UnicodeError:
        _avisa_invalido('json_invalido')
        return saida
    try:
        corpo = json.loads(texto)
    except ValueError:
        _avisa_invalido('json_invalido')
        return saida
    if type(corpo) is not dict:
        _avisa_invalido('estrutura_invalida')
        return saida
    for chave in CHAVES:
        if type(corpo.get(chave)) is bool:
            saida[chave] = corpo[chave]
        elif chave in corpo:
            _avisa_invalido('booleano_invalido', chave)
    return saida


def diff_toggles(anterior, atual):
    """Mudancas (de, para) por chave, para o journal de quem/quando."""
    return {chave: (anterior[chave], atual[chave])
            for chave in CHAVES if anterior.get(chave) != atual.get(chave)}

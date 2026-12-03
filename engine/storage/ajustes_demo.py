"""Interruptores DEMO 96 da tela de Ajustes (itens 1/21, ordem 03/12).

Dois toggles persistidos em <work_root>/config-local.json pela tela de
Ajustes (POST /config/preferencias do config_local), DESLIGADOS por
padrao, lidos pelo runner a cada ciclo (aplicados no proximo ciclo sem
reiniciar). So valem com o perfil DEMO 96; fora dele sao ignorados.

Fail-closed: arquivo ausente, JSON invalido ou valor nao-booleano =
toggle DESLIGADO (comportamento legado), nunca derruba o ciclo.
"""
import json
from pathlib import Path

CHAVES = ('demo96_sem_entradas_forcadas', 'demo96_vol_extrema_sombra')


def le_toggles(work_root):
    """Le os 2 toggles do config-local.json. Ausente/invalido = OFF."""
    saida = {chave: False for chave in CHAVES}
    try:
        texto = (Path(work_root) / 'config-local.json').read_text(
            encoding='utf-8')
        corpo = json.loads(texto)
    except (OSError, ValueError):
        return saida
    if type(corpo) is not dict:
        return saida
    for chave in CHAVES:
        if type(corpo.get(chave)) is bool:
            saida[chave] = corpo[chave]
    return saida


def diff_toggles(anterior, atual):
    """Mudancas (de, para) por chave, para o journal de quem/quando."""
    return {chave: (anterior[chave], atual[chave])
            for chave in CHAVES if anterior.get(chave) != atual.get(chave)}

# SIMULACAO CONTROLADA do ensaio 2 (Driver 00:54): com o mercado Forex
# FECHADO (runner ao vivo sai market_closed ANTES do gate), este modo
# chama o MESMO gate de producao (tokei_context, engine/agents/
# forex_context_roles.py) com a janela LIDA DO CONFIG e contexto de
# mercado simulado (broker_market_open=True sintetico, sem feed, sem
# conta, sem ordens, sem banco). NUNCA conta como aceite ao vivo: a
# saida carrega modo='SIMULACAO_CONTROLADA' e nada e gravado. O aceite
# real continua sendo o controlador ao vivo (domingo 21:00 BRT).
# Cenarios (Driver, defeito 3 do t2): borda FUTURA usa edge+(before+-1)
# min; borda PASSADA usa edge-(after+-1) min - evento no passado recente
# continua dentro da janela after=30.
# rc: 0 ok, 2 config, 5 reprovado (inclusive 'sem_reason_code').
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.agents.forex_context_roles import tokei_context  # noqa: E402
from engine.data.ff_calendar import FF_CALENDAR_URL, _week  # noqa: E402

GRADE_S = 900


def _ancora_estavel(edge):
    """Os 4 cenarios colocam o evento a ate 31 min do as_of; se algum cai
    FORA da semana (America/New_York) do as_of, o gate responde
    calendar_unknown (fail-closed correto: evento de outra semana nao esta
    no calendario vigente). Nesse caso a ancora vai para a quarta-feira
    15:00 UTC da MESMA semana (alinhada a grade de 900s): os 4 pontos de
    borda testados contra o gate ficam identicos, sem flakiness horaria."""
    inicio, fim = _week(edge)
    antes = (15 * 60 + 60)
    depois = (30 * 60 + 60)
    if inicio <= edge - depois and edge + antes < fim:
        return edge, 'agora'
    semana_meio = int(inicio) + 3 * 86400 + 15 * 3600
    return semana_meio - (semana_meio % GRADE_S), 'meio_da_semana'


def _config_janela():
    src = (Path(__file__).resolve().parent.parent
           / 'engine/agents/forex_role_pipeline.py').read_text(
               encoding='utf-8')
    m = re.search(r'before_min=(\d+),\s*after_min=(\d+)', src)
    if m is None:
        return None
    return int(m.group(1)), int(m.group(2))


def _epoch_cenario(cenario, edge, before, after):
    if cenario == 'bloqueia_antes':
        return edge + (before * 60 - 60)
    if cenario == 'libera_antes':
        return edge + (before * 60 + 60)
    if cenario == 'bloqueia_depois':
        return edge - (after * 60 - 60)
    if cenario == 'libera_depois':
        return edge - (after * 60 + 60)
    raise ValueError(cenario)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cenario', required=True,
                    choices=['bloqueia_antes', 'libera_antes',
                             'bloqueia_depois', 'libera_depois'])
    ap.add_argument('--edge-epoch', type=int, default=None)
    args = ap.parse_args()

    cfg = _config_janela()
    if cfg is None:
        print(json.dumps(dict(modo='SIMULACAO_CONTROLADA',
                              status='config_invalid',
                              detail='janela_ausente_no_config')))
        return 2
    before, after = cfg
    agora = int(__import__('time').time())
    edge = (args.edge_epoch if args.edge_epoch is not None
            else (agora // GRADE_S) * GRADE_S + GRADE_S)
    edge, ancora = _ancora_estavel(edge)
    epoch = _epoch_cenario(args.cenario, edge, before, after)
    evento = dict(title='CPI (YoY)', currency='EUR', impact='High',
                  forecast='1.0%', previous='0.9%',
                  sourceURL=FF_CALENDAR_URL, source='forex_factory',
                  epoch=epoch)
    saida = tokei_context(enabled=True, events=[evento],
                          symbol='frxEURUSD', as_of_epoch=edge,
                          broker_market_open=True,
                          before_min=before, after_min=after)
    esperado = args.cenario.startswith('bloqueia')
    bloqueou = saida.get('block_new_entries') is True
    out = dict(modo='SIMULACAO_CONTROLADA', cenario=args.cenario,
               edge_epoch=edge, evento_epoch=epoch, ancora=ancora,
               janela=dict(before_min=before, after_min=after),
               gate=dict(block_new_entries=bloqueou,
                         reason_code=saida.get('reason_code')),
               esperado_bloqueio=esperado)
    if bloqueou is not esperado:
        out.update(status='reprovado', detail='desfecho_divergente')
    elif bloqueou and not saida.get('reason_code'):
        # decisão registrada: reprova se vier sem reason_code
        out.update(status='reprovado', detail='sem_reason_code')
    else:
        out.update(status='ok')
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    return 0 if out['status'] == 'ok' else 5


if __name__ == '__main__':
    sys.exit(main())

"""Simulacao OFFLINE de 1 dia de consumo de cota (pacote 5).

Usa o MedidorCota REAL com relogio simulado e o mesmo criterio do failover:
cada chamada tenta as rotas do agente em ordem e pula a que o medidor
bloquearia; se todas bloqueiam, o voto do agente FALTA. Soma separada por
modelo (limite por modelo, nao da conta). Sem rede, sem segredo.

O = MEDIDA | DA DOC | HIPOTESE, obrigatorio por entrada.
Entrada (JSON, --cfg): TODOS os numeros vem do Driver/soak; os padroes do
arquivo de exemplo NAO sao medidos.
 {"ciclos_por_dia": N, "janela_s": 86400,
  "candidatos_por_ciclo": [n_ciclo_0, ...] ou inteiro,
  "origem": {"ciclos_por_dia": O, "candidatos_por_ciclo": O},
  "agentes": {"nome": {"origem": {"tokens_por_chamada": O,
                                   "chamadas_por_candidato": O}, "rotas": ["modelo_a", "modelo_b"],
                       "tokens_por_chamada": T, "chamadas_por_candidato": C}}}
Os ciclos se espalham uniformemente no dia (hipotese; o soak real e em
rajadas por vela de 15 min). Saida: JSON com req/tokens por modelo,
pico de tokens/min, votos faltando por agente e por motivo.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.agents.medidor_cota import MedidorCota  # noqa: E402


ORIGENS = ('MEDIDA', 'DA DOC', 'HIPOTESE')


def _ok_origem(v):
    return type(v) is str and any(v == o or v.startswith(o + ' (')
                                  for o in ORIGENS)


def _origens(cfg):
    """Cada entrada traz sua origem (MEDIDA, DA DOC ou HIPOTESE); sem
    origem valida = erro (nada de numero sem marca). Ecoada na saida."""
    o = cfg.get('origem')
    if type(o) is not dict:
        raise ValueError("cfg sem 'origem'")
    for k in ('ciclos_por_dia', 'candidatos_por_ciclo'):
        if not _ok_origem(o.get(k)):
            raise ValueError('origem invalida em ' + k)
    for nome, ag in cfg['agentes'].items():
        for k in ('tokens_por_chamada', 'chamadas_por_candidato'):
            if not _ok_origem((ag.get('origem') or {}).get(k)):
                raise ValueError('origem invalida em %s.%s' % (nome, k))
    return {'entrada': o, 'agentes': {n: a['origem']
                                      for n, a in cfg['agentes'].items()}}


def simula(cfg, limites=None):
    origens = _origens(cfg)
    n = int(cfg['ciclos_por_dia'])
    janela = float(cfg.get('janela_s', 86400))
    cand = cfg['candidatos_por_ciclo']
    agentes = cfg['agentes']
    rel = {'t': 1_800_000_000.0}
    from engine.agents.medidor_cota import LIMITES
    lim = dict(LIMITES if limites is None else limites)
    rpm_lim = {}
    rpm_ts = {}      # modelo -> instantes das chamadas na janela de 60 s
    pico_rpm = {}
    for m, v in (cfg.get('limites_extra') or {}).items():
        if not _ok_origem(v.get('origem')):
            raise ValueError('origem invalida em limites_extra.' + m)
        if 'rpm' in v:
            rpm_lim[m] = int(v['rpm'])    # teto por minuto, fora do medidor
        outros = {k: x for k, x in v.items() if k in ('rpd', 'tpd', 'tpm')}
        if outros:
            lim[m] = outros
    top_n = cfg.get('top_n')          # HIPOTESE de design (ODT_LLM_TOP_N)
    poupa = float(cfg.get('cache_fracao_poupada', 0.0) or 0.0)
    falha = cfg.get('falha_modelo') or {}   # modelo -> {'cada_n': k}
    # pacer pelo medidor (HIPOTESE de design, so na simulacao): espera a
    # janela de tpm liberar ate o prazo do ciclo; tempo_modelo = custo em
    # segundos de uma resposta ok e de um timeout por modelo.
    pc = cfg.get('pacer')
    pacer = pc is not None
    prazo = float(pc['prazo_s']) if pacer else 0.0
    if pacer and not (_ok_origem(pc.get('origem'))):
        raise ValueError('origem invalida em pacer')
    tempo = cfg.get('tempo_modelo') or {}
    for m, v in tempo.items():
        if not _ok_origem(v.get('origem')):
            raise ValueError('origem invalida em tempo_modelo.' + m)
    # cache de prompt (HIPOTESE de design): hit sobre a parte fixa do prompt
    # (tokens em cache nao contam no limite de tokens, mas a deducao vem
    # DEPOIS do processamento: o medidor checa com os tokens cheios e
    # registra com o desconto). Sem 'cache_hit' = comportamento anterior.
    ch = float(cfg.get('cache_hit', 0.0) or 0.0)
    cmod = set(cfg.get('cache_modelos') or [])
    if ch and not _ok_origem(cfg.get('cache_origem')):
        raise ValueError('origem invalida em cache_origem')
    n_chamadas_modelo = {}
    ult_comp = {}
    acum_poupa = [0.0]
    sem_limite = sorted({m for a in agentes.values() for m in a['rotas']
                         if m not in lim and m not in rpm_lim})
    so_rpm = sorted(m for m in rpm_lim if m not in lim)
    med = MedidorCota(limites=lim, clock=lambda: rel['t'])
    uso = {}
    faltando = {a: {'total': 0, 'rpd': 0, 'tpd': 0, 'tpm': 0}
                for a in agentes}
    chamadas = {a: 0 for a in agentes}
    pico_min = {}
    primeiro_bloqueio = {}   # modelo -> (t_s, motivo)
    passo = janela / n if n else janela
    for i in range(n):
        rel['t'] = 1_800_000_000.0 + i * passo
        nc = cand[i] if isinstance(cand, list) else int(cand)
        if top_n is not None:
            nc = min(nc, int(top_n))
        for _ in range(nc):
            for nome, ag in agentes.items():
                for _c in range(int(ag['chamadas_por_candidato'])):
                    tk = int(ag['tokens_por_chamada'])
                    jan = ag.get('compartilhada_min')
                    if jan:   # noticias compartilhadas: 1 chamada por janela
                        if rel['t'] - ult_comp.get(nome, -1e18) < jan * 60:
                            continue
                        ult_comp[nome] = rel['t']
                    acum_poupa[0] += poupa   # cache por (par, vela)
                    if acum_poupa[0] >= 1.0:
                        acum_poupa[0] -= 1.0
                        continue
                    t_ini = 1_800_000_000.0 + i * passo   # inicio do ciclo
                    while True:
                        motivo = None
                        feito = False
                        gasto = 0.0
                        so_tpm = True
                        for modelo in ag['rotas']:
                            ok, motivo = med.pode(modelo, tk)
                            if ok and modelo in rpm_lim:
                                ts_m = [x for x in rpm_ts.get(modelo, [])
                                        if rel['t'] - x < 60]
                                rpm_ts[modelo] = ts_m
                                if len(ts_m) >= rpm_lim[modelo]:
                                    ok, motivo = False, 'rpm'
                            if not ok and modelo not in primeiro_bloqueio:
                                primeiro_bloqueio[modelo] = (
                                    round(rel['t'] - 1_800_000_000.0, 1),
                                    motivo)
                            if not ok and motivo not in ('tpm', 'rpm'):
                                so_tpm = False
                            tm = tempo.get(modelo) or {}
                            if ok and modelo in falha:
                                n_chamadas_modelo[modelo] = (
                                    n_chamadas_modelo.get(modelo, 0) + 1)
                                if n_chamadas_modelo[modelo] % int(
                                        falha[modelo]['cada_n']) == 0:
                                    if modelo in lim:   # falha conta na cota
                                        med.registra(modelo, 0)
                                    if modelo in rpm_lim:
                                        rpm_ts.setdefault(modelo, []).append(
                                            rel['t'])
                                    gasto += float(tm.get('timeout_s', 0))
                                    motivo = 'timeout'
                                    continue
                            if ok:
                                gasto += float(tm.get('ok_s', 0))
                                tk_m = tk
                                if ch and modelo in cmod:
                                    tk_m = tk - round(
                                        ch * int(ag.get('cache_fixo_tokens',
                                                        0)))
                                med.registra(modelo, tk_m)
                                if modelo in rpm_lim:
                                    rpm_ts.setdefault(modelo, []).append(
                                        rel['t'])
                                    pico_rpm[modelo] = max(
                                        pico_rpm.get(modelo, 0),
                                        len(rpm_ts[modelo]))
                                u = uso.setdefault(modelo, [0, 0])
                                u[0] += 1
                                u[1] += tk_m
                                pico_min[modelo] = max(
                                    pico_min.get(modelo, 0),
                                    med.uso(modelo)[2])
                                feito = True
                                break
                        if (not feito and pacer and so_tpm
                                and motivo in ('tpm', 'rpm')
                                and rel['t'] + 1 - t_ini <= prazo):
                            rel['t'] += 1   # pacer: espera a janela de 60 s
                            continue
                        break
                    if pacer and feito and (
                            rel['t'] - t_ini + gasto > prazo):
                        feito = False       # respondeu depois do prazo
                        motivo = 'prazo'
                    if feito:
                        chamadas[nome] += 1
                    if not feito:
                        faltando[nome]['total'] += 1
                        if motivo in ('prazo', 'rpm'):
                            faltando[nome].setdefault(motivo, 0)
                        if motivo in faltando[nome]:
                            faltando[nome][motivo] += 1
    return {'ciclos': n, 'origens': origens,
            'por_modelo': {m: {'req': u[0], 'tokens': u[1],
                               'pico_tokens_min': pico_min.get(m, 0)}
                           for m, u in sorted(uso.items())},
            'chamadas_ok_por_agente': chamadas,
            'pacer': pc,
            'votos_faltando_por_agente': faltando,
            'modelos_sem_limite_conhecido': sem_limite,
            'modelos_so_com_rpm': so_rpm,
            'pico_rpm_por_modelo': pico_rpm,
            'primeiro_bloqueio_por_modelo': primeiro_bloqueio,
            'nota': 'simulacao; limites: ver medidor_cota.LIMITES'}


def linha_cenario(nome, r):
    """Uma linha: pior agente (mais votos faltando) e o modelo que estoura
    primeiro, com o limite (rpd, tpd ou tpm)."""
    f = r['votos_faltando_por_agente']
    pior = max(sorted(f), key=lambda a: f[a]['total']) if f else None
    pb = r['primeiro_bloqueio_por_modelo']
    if pb:
        m1 = min(sorted(pb), key=lambda m: pb[m][0])
        estoura = '%s em %ss (%s)' % (m1, pb[m1][0], pb[m1][1])
    else:
        estoura = 'nenhum'
    falt = f[pior]['total'] if pior else 0
    sl = r.get('modelos_sem_limite_conhecido') or []
    so = r.get('modelos_so_com_rpm') or []
    pk = r.get('pico_rpm_por_modelo') or {}
    return ('%s | pior agente: %s (%d votos faltando) | estoura primeiro: %s'
            ' | sem limite conhecido (lacuna): %s' % (
                nome, pior if falt else 'nenhum', falt, estoura,
                ', '.join(sl) if sl else 'nenhum')
            + (' | so com teto de rpm (RPD/TPM lacuna): %s, pico %s rpm' % (
                ', '.join(so), ', '.join(str(pk.get(m, 0)) for m in so))
               if so else ''))


def roda_cenarios(cfg, limites=None):
    """cfg['cenarios'] = [{'nome':..., chaves de cfg a sobrescrever}]; um
    cenario pode sobrescrever 'origem' (mescla) e agentes inteiros."""
    out = []
    for cen in cfg.get('cenarios') or [{'nome': 'base'}]:
        c = json.loads(json.dumps({k: v for k, v in cfg.items()
                                   if k != 'cenarios'}))
        for k, v in cen.items():
            if k == 'nome':
                continue
            if k == 'origem':
                c['origem'].update(v)
            else:
                c[k] = v
        r = simula(c, limites)
        out.append((cen.get('nome', 'cenario'), r))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--cfg', required=True)
    a = ap.parse_args(argv)
    cfg = json.loads(Path(a.cfg).read_text(encoding='utf-8'))
    res = roda_cenarios(cfg)
    for nome, r in res:
        print(linha_cenario(nome, r))
    print(json.dumps({n: r for n, r in res}, indent=1, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())

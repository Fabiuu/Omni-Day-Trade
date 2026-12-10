"""Isolated real-clock benchmark for arrival at A1; no order execution."""
import argparse
import json
import math
from pathlib import Path
from time import perf_counter, sleep


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    rows = []
    for n in range(20):
        start = perf_counter()
        edge = start + 0.400
        target = edge - 0.350
        coarse = max(0, target - perf_counter() - 0.001)
        if coarse:
            sleep(coarse)
        after_sleep = perf_counter()
        arrival = after_sleep
        while arrival < target:
            arrival = perf_counter()
        rows.append(dict(amostra=n+1, alvo_relativo_a_borda_ms=-350,
                         espera_planejada_ms=(target-start)*1000,
                         espera_real_ms=(arrival-start)*1000,
                         spin_ms=(arrival-after_sleep)*1000,
                         erro_chegada_ms=(arrival-target)*1000))
    error = sorted(r['erro_chegada_ms'] for r in rows)
    vals = dict(amostras=rows, p50_ms=error[math.ceil(.5*len(error))-1],
                p95_ms=error[math.ceil(.95*len(error))-1], max_ms=max(error))
    result = dict(item=13, metrica='erro de chegada ao alvo de A1 no relógio real',
                  valor=vals, criterio='20 chegadas, cada erro <300 ms',
                  passou=len(rows)==20 and min(error)>=0 and max(error)<300,
                  escopo='20 chegadas simulando a espera de uma reserva, sem motor, rede, decisão ou envio. Só aceita este recorte offline.')
    a.out.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({k:v for k,v in vals.items() if k!='amostras'}))
    return 0 if result['passou'] else 1

if __name__=='__main__':
    raise SystemExit(main())

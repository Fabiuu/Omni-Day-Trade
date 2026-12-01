"""Trilha JSONL de escrita atomica e leitura tolerante.

Escrita: uma linha inteira por os.write num descritor O_APPEND, sob lock de
processo, com fsync; linhas de escritores concorrentes nao se misturam e uma
linha nunca fica pela metade no meio de outra. Leitura: ignora so a ULTIMA
linha se estiver incompleta (sem quebra final ou JSON invalido); linhas
quebradas no meio sao contadas, nunca escondidas em silencio.
"""
import json
import os
import threading

_LOCK = threading.Lock()
_STATS = {'lidas': 0, 'ultima_incompleta': 0, 'quebradas_no_meio': 0}


def stats():
    return dict(_STATS)


def append_linha(caminho, obj):
    """Anexa json.dumps(obj, sort_keys=True) + LF em UMA escrita; fsync."""
    dado = (json.dumps(obj, sort_keys=True) + '\n').encode('utf-8')
    with _LOCK:
        fd = os.open(str(caminho), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o666)
        try:
            n = 0
            while n < len(dado):
                n += os.write(fd, dado[n:])
            os.fsync(fd)
        finally:
            os.close(fd)


def le_registros(caminho):
    """Lista de dicts validos. Ultima linha incompleta e ignorada (contada);
    linha invalida no meio e pulada e contada em quebradas_no_meio."""
    try:
        bruto = open(caminho, 'rb').read()
    except OSError:
        return []
    termina_lf = bruto.endswith(b'\n')
    linhas = bruto.decode('utf-8', errors='replace').split('\n')
    if termina_lf:
        linhas.pop()
    out = []
    for i, ln in enumerate(linhas):
        ln = ln.rstrip('\r')
        if not ln.strip():
            continue
        ultima = i == len(linhas) - 1
        try:
            rec = json.loads(ln)
            if type(rec) is not dict:
                raise ValueError('nao_objeto')
        except ValueError:
            _STATS['ultima_incompleta' if ultima else 'quebradas_no_meio'] += 1
            continue
        if ultima and not termina_lf:
            _STATS['ultima_incompleta'] += 1
            continue
        out.append(rec)
        _STATS['lidas'] += 1
    return out

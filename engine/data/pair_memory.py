"""Memoria compartilhada entre pares (v22s3).

Cada ativo/pair carrega seu historico de decisao/trade em disco, em
JSONL por simbolo (um arquivo por pair, append com fsync, tolerante a
linha final corrompida por queda de energia). Sem estado em memoria:
o arquivo e a fonte de verdade e sobrevive a restart.

Eventos registrados pelo runner com o seletor ativo:
  decision   - decisao do ciclo sobre o pair (rank, gate, motivo)
  trade_open / trade_close - abertura/fechamento observados
  vote       - voto de UM agente sobre UM trade (perfis com quorum)
"""
import json
import os
import re

_SAN = re.compile(r'[^A-Za-z0-9_.-]+')


def _arquivo(base_dir, symbol):
    if type(symbol) is not str or not symbol.strip():
        raise ValueError('invalid_symbol')
    nome = _SAN.sub('_', symbol.strip())
    return os.path.join(base_dir, 'pair-%s.jsonl' % nome)


def record(base_dir, symbol, kind, payload, *, ts_epoch):
    """Anexa um evento ao historico do pair. fsync por evento."""
    if type(payload) is not dict:
        raise ValueError('invalid_payload')
    if type(kind) is not str or not kind:
        raise ValueError('invalid_kind')
    path = _arquivo(base_dir, symbol)
    os.makedirs(base_dir, exist_ok=True)
    linha = json.dumps({'ts': float(ts_epoch), 'kind': kind,
                        'payload': payload}, separators=(',', ':'),
                       ensure_ascii=True, sort_keys=True) + '\n'
    with open(path, 'a', encoding='utf-8') as fh:
        fh.write(linha)
        fh.flush()
        os.fsync(fh.fileno())
    return path


def recent(base_dir, symbol, n=50):
    """Le os ultimos n eventos do pair (mais antigo primeiro).

    Linha final corrompida (queda no meio do append) e descartada;
    linhas corrompidas no meio tambem sao puladas - o historico
    nunca derruba o ciclo."""
    path = _arquivo(base_dir, symbol)
    if not os.path.exists(path):
        return []
    eventos = []
    with open(path, encoding='utf-8') as fh:
        for linha in fh:
            linha = linha.strip()
            if not linha:
                continue
            try:
                ev = json.loads(linha)
            except ValueError:
                continue
            if type(ev) is dict and 'kind' in ev:
                eventos.append(ev)
    return eventos[-int(n):] if eventos else []


def count_by_kind(base_dir, symbol, kind):
    """Conta eventos de um tipo no historico do pair (janelas DEMO)."""
    return sum(1 for ev in recent(base_dir, symbol, n=10 ** 9)
               if ev.get('kind') == kind)


def pair_stats(base_dir, symbol):
    """Resumo de UM pair derivado do arquivo (fonte de verdade).

    trade_close carrega payload {'win': bool}; trades = trade_close.
    hit_rate None quando nao ha fechamentos (pouca amostra fica neutra
    no ranker, nunca extremo). NUNCA poda: le o arquivo inteiro."""
    fech = [ev for ev in recent(base_dir, symbol, n=10 ** 9)
            if ev.get('kind') == 'trade_close']
    wins = sum(1 for ev in fech if ev.get('payload', {}).get('win') is True)
    losses = sum(1 for ev in fech if ev.get('payload', {}).get('win') is False)
    trades = wins + losses
    return {'symbol': symbol, 'trades': trades, 'wins': wins,
            'losses': losses,
            'hit_rate': (wins / trades) if trades else None,
            'last_results': [bool(ev['payload']['win']) for ev in fech[-5:]
                             if type(ev.get('payload', {}).get('win')) is bool],
            'votes': count_by_kind(base_dir, symbol, 'vote')}


def build_index(base_dir):
    """Indice agregado de TODOS os pairs (decisão registrada item 2).

    Derivado dos arquivos por par a cada leitura - os arquivos seguem
    como fonte de verdade e nada e podado. Cada agente LE este resumo
    ao decidir, para considerar as operacoes dos outros pares."""
    idx = {}
    if not os.path.isdir(base_dir):
        return idx
    for nome in sorted(os.listdir(base_dir)):
        if not (nome.startswith('pair-') and nome.endswith('.jsonl')):
            continue
        try:
            with open(os.path.join(base_dir, nome), encoding='utf-8') as fh:
                for linha in fh:
                    linha = linha.strip()
                    if not linha:
                        continue
                    try:
                        ev = json.loads(linha)
                    except ValueError:
                        continue
                    if type(ev) is not dict or 'kind' not in ev:
                        continue
                    sym = nome[len('pair-'):-len('.jsonl')]
                    st = idx.setdefault(sym, {'symbol': sym, 'trades': 0,
                                              'wins': 0, 'losses': 0,
                                              'hit_rate': None,
                                              'last_results': [],
                                              'votes': 0})
                    if ev['kind'] == 'trade_close':
                        win = ev.get('payload', {}).get('win')
                        if win is True:
                            st['wins'] += 1
                        elif win is False:
                            st['losses'] += 1
                        if type(win) is bool:
                            st['last_results'].append(win)
                    elif ev['kind'] == 'vote':
                        st['votes'] += 1
        except OSError as exc:
            from engine.data.falha_memoria import registra_falha
            registra_falha('pair_memory_leitura', exc)
            continue
    for st in idx.values():
        st['trades'] = st['wins'] + st['losses']
        st['hit_rate'] = (st['wins'] / st['trades']) if st['trades'] else None
        st['last_results'] = st['last_results'][-5:]
    return idx

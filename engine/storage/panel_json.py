# coding: utf-8
"""Persistencia JSON dos ciclos do painel (decisão registrada, item b:
"JSON em arquivo leve"; decisão registrada: "persistencia JSON com teste de
fechar/reabrir (teste 4)").

ADITIVA e independente do SQLite (_persist_panel_cycle segue igual):
quando o runner roda com --persist-panel-json <caminho>, cada ciclo
avaliado do painel (a MESMA fonte de records/rationales/selection do
journal e do export v22j) tambem vira 1 registro num arquivo JSON
leve:

{"schema": 1, "cycles": [{seq, symbol, epoch, votes, decision}]}

Regras duras:
- escrita ATOMICA (tmp + os.replace + fsync): um crash NUNCA deixa
  JSON parcial - ou o arquivo inteiro antigo, ou o inteiro novo;
- fechar/reabrir (molde do teste 4, restart-memoria): os ciclos
  anteriores sao lidos do disco e preservados; a borda ja persistida
  (symbol, epoch) NUNCA e gravada de novo (espelho do
  _ja_decidiu_borda do SQLite);
- arquivo ausente = estrutura vazia; arquivo CORROMPIDO = erro
  explicito (NUNCA inventa nem descarta dados);
- NUNCA logar excecao de provedor; aqui so entram dados de votos.
"""
from __future__ import annotations

import atexit
import json
import os
import time

SCHEMA = 1


def _estrutura_vazia() -> dict:
    return {"schema": SCHEMA, "cycles": []}


def read_panel_cycles_json(path: str) -> dict:
    """Le o arquivo de ciclos. Ausente = vazio; corrompido = ValueError."""
    if not os.path.exists(path):
        return _estrutura_vazia()
    with open(path, encoding='utf-8') as fh:
        dados = json.load(fh)  # JSONDecodeError (ValueError) propaga
    if (type(dados) is not dict or dados.get('schema') != SCHEMA
            or type(dados.get('cycles')) is not list):
        raise ValueError('panel_json: estrutura invalida em %s' % path)
    return dados


_RC_ABSTAIN_PANEL = ('abstencao_modelo', 'no_fresh_news',
                     'no_news_for_synthetic', 'esperar')


def _registro_ciclo(seq: int, *, symbol, epoch, collected, selection,
                    version) -> dict:
    records = collected.get('records') or {}
    rationales = collected.get('rationales')
    votos = []
    for papel in sorted(records):
        rec = records[papel]
        if type(rec) is not dict:
            continue
        razao = (rationales.get(papel)
                 if type(rationales) is dict and papel in rationales
                 else rec.get('rationale'))
        razao = razao[:200] if type(razao) is str else ''
        acao = rec.get('action')
        if acao is None:
            acao = rec.get('direction')
        conf = rec.get('confidence')
        voto = {
            'agent': str(papel),
            'approve': 1 if acao in ('CALL', 'PUT') else 0,
            'confidence': (float(conf) if type(conf) in (int, float)
                           and not isinstance(conf, bool) else 0.0),
            'rationale': razao,
        }
        # Issue #270 (decisão registrada 09/12): ABSTAIN data-side —
        # campos NOVOS OPCIONAIS marcam a abstencao com rotulo proprio
        # (hoje vira approve=0/conf=0, indistinguivel de recusa). Linhas
        # antigas sem o campo seguem validas; o render fica pro painel.
        _rc = rec.get('reason_code')
        if type(_rc) is str and _rc in _RC_ABSTAIN_PANEL:
            voto['abstain'] = 1
            voto['abstain_reason'] = _rc
        votos.append(voto)
    aprovado = (1 if getattr(selection, 'result', None) in ('CALL', 'PUT')
                else 0)
    return {
        'seq': seq,
        'symbol': symbol,
        'epoch': epoch,
        'votes': votos,
        'decision': {
            'direction': getattr(selection, 'result', None) or 'NONE',
            'approved': aprovado,
            'stake': 0,
            'reasons': [str(version) + ':panel_json_no_order'],
        },
    }


def append_panel_cycle_json(path: str, *, symbol, epoch, collected,
                            selection, version):
    """Acrescenta 1 ciclo e devolve o seq (inteiro >= 1). None quando a
    borda (symbol, epoch) JA existe no arquivo: fechar/reabrir NUNCA
    duplica (espelho do skip_already_decided do SQLite)."""
    dados = read_panel_cycles_json(path)
    for ciclo in dados['cycles']:
        if ciclo.get('symbol') == symbol and ciclo.get('epoch') == epoch:
            return None
    seq = len(dados['cycles']) + 1
    dados['cycles'].append(_registro_ciclo(
        seq, symbol=symbol, epoch=epoch, collected=collected,
        selection=selection, version=version))
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(dados, fh, ensure_ascii=False, sort_keys=True)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    return seq


class PanelJsonWriter:
    """Append com DEBOUNCE (decisão registrada: "escrita atomica (tmp +
    rename) e debounce, pra nao pesar CPU").

    - append() deduplica pela borda (symbol, epoch) contra o DISCO e
      contra o BUFFER pendente; reabertura nunca duplica;
    - a escrita atomica acontece no maximo 1 vez por min_interval_s:
      appends dentro da janela ficam em buffer e entram na proxima
      escrita ou no flush();
    - flush() e registrado no atexit: parada GRACIOSA persiste tudo
      (molde do teste 4). Verdade explicita: um SIGKILL dentro da
      janela perde os ciclos em buffer (o SQLite segue a fonte que
      impede re-decisao; o JSON e o espelho leve).
    """

    def __init__(self, path, min_interval_s=5.0, clock=time.monotonic):
        self._path = path
        self._min_interval_s = float(min_interval_s)
        self._clock = clock
        self._pendentes = []
        self._ultima_escrita = None
        atexit.register(self.flush)

    def append(self, *, symbol, epoch, collected, selection, version):
        """Devolve o seq do ciclo; None quando a borda ja existe
        (disco ou buffer)."""
        dados = read_panel_cycles_json(self._path)
        for ciclo in dados['cycles']:
            if ciclo.get('symbol') == symbol and ciclo.get('epoch') == epoch:
                return None
        for ciclo in self._pendentes:
            if ciclo['symbol'] == symbol and ciclo['epoch'] == epoch:
                return None
        seq = len(dados['cycles']) + len(self._pendentes) + 1
        self._pendentes.append(_registro_ciclo(
            seq, symbol=symbol, epoch=epoch, collected=collected,
            selection=selection, version=version))
        agora = self._clock()
        if (self._ultima_escrita is None
                or agora - self._ultima_escrita >= self._min_interval_s):
            self._escreve(dados)
            return seq
        return seq

    def flush(self):
        if not self._pendentes:
            return
        self._escreve(read_panel_cycles_json(self._path))

    def _escreve(self, dados):
        dados['cycles'].extend(self._pendentes)
        self._pendentes = []
        tmp = self._path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(dados, fh, ensure_ascii=False, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self._path)
        self._ultima_escrita = self._clock()


_ESCRITORES = {}


def append_panel_cycle_json_debounced(path, *, min_interval_s=5.0,
                                      clock=time.monotonic, **kwargs):
    """Acesso com debounce compartilhado por caminho (o runner cria um
    escritor so e reusa nos dois pontos de persistencia)."""
    escritor = _ESCRITORES.get(path)
    if escritor is None or escritor._min_interval_s != float(min_interval_s):
        escritor = PanelJsonWriter(path, min_interval_s=min_interval_s,
                                   clock=clock)
        _ESCRITORES[path] = escritor
    return escritor.append(**kwargs)

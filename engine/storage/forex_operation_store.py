"""Armazenamento de operacoes JSON com particao diaria (rascunho f, NAO ligado ao runner).

Camada por cima de forex_operation_json (mesma normalizacao, mesma escrita
atomica link+fsync, mesma regra de conflito). Novidades:
- layout novo: <raiz>/_dias/<YYYYMMDD>/<conta>/<sha>.json, dia UTC vindo de
  decided_at (nao do relogio de gravacao);
- layout legado plano <raiz>/<conta>/<sha>.json segue legivel;
- indice em memoria montado UMA vez em abrir() (so nomes de arquivo, sem
  ler conteudo); depois load/save nao listam diretorio;
- save_async escreve em thread (to_thread) com lock por operacao e atualiza o
  indice so apos sucesso.
Nada e apagado. Sem str(exc) em lugar nenhum."""
import asyncio
import hashlib
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from engine.storage.forex_operation_json import (
    load_operation, normalize_operation, save_operation)
from engine.ops.linkguard import is_link

_DIA = re.compile(r'^[0-9]{8}$')
_SHA = re.compile(r'^[0-9a-f]{64}\.json$')
_CONTAS = ('DEMO', 'REAL')
_PADRAO = object()  # sentinela: usar extra_symbols do store


def _sha(operation_id):
    return hashlib.sha256(operation_id.encode('utf-8')).hexdigest()


def dia_utc(decided_at):
    """decided_at em segundos (ou ms se >= 1e11) -> 'YYYYMMDD' UTC."""
    seg = decided_at / 1000.0 if decided_at >= 100_000_000_000 else float(decided_at)
    return datetime.fromtimestamp(seg, tz=timezone.utc).strftime('%Y%m%d')


class OperationStore:
    def __init__(self, directory, *, extra_symbols=None):
        self.root = Path(directory)
        self.extra_symbols = extra_symbols
        self._indice = {}      # (conta, sha) -> diretorio-raiz p/ load_operation
        self._locks = {}
        self.aberto = False

    def abrir(self):
        """Unica varredura de diretorio: so nomes de arquivo."""
        if is_link(self.root):
            raise ValueError('symlink_forbidden')
        indice = {}
        for conta in _CONTAS:  # legado plano: raiz e a propria raiz
            self._varre(self.root / conta, conta, self.root, indice)
        dias = self.root / '_dias'
        if dias.is_dir() and not is_link(dias):
            for d in sorted(os.listdir(dias)):
                if _DIA.match(d):
                    for conta in _CONTAS:
                        self._varre(dias / d / conta, conta, dias / d, indice)
        self._indice = indice
        self.aberto = True
        return len(indice)

    @staticmethod
    def _varre(pasta, conta, raiz_load, indice):
        if is_link(pasta) or not pasta.is_dir():
            return
        for nome in os.listdir(pasta):
            if _SHA.match(nome):
                indice[(conta, nome[:-5])] = raiz_load

    def _extra(self, extra_symbols):
        return self.extra_symbols if extra_symbols is _PADRAO else extra_symbols

    def load(self, *, conta, operation_id, extra_symbols=_PADRAO):
        if not self.aberto:
            raise ValueError('store_not_open')
        raiz = self._indice.get((conta, _sha(operation_id)))
        if raiz is None:
            return None
        return load_operation(raiz, conta=conta, operation_id=operation_id,
                              extra_symbols=self._extra(extra_symbols))

    def path_of(self, conta, operation_id):
        """Caminho do arquivo da operacao (None se nao indexada)."""
        raiz = self._indice.get((conta, _sha(operation_id)))
        if raiz is None:
            return None
        return raiz / conta / (_sha(operation_id) + '.json')

    def count(self, conta):
        return sum(1 for (c, _h) in self._indice if c == conta)

    def save(self, record, *, extra_symbols=_PADRAO):
        """Sincrono (use save_async no loop). Idempotente; conflito levanta."""
        if not self.aberto:
            raise ValueError('store_not_open')
        extra = self._extra(extra_symbols)
        n = normalize_operation(record, extra_symbols=extra)
        chave = (n['conta'], _sha(n['operation_id']))
        existente = self._indice.get(chave)
        if existente is not None:
            atual = load_operation(existente, conta=n['conta'], operation_id=n['operation_id'],
                                   extra_symbols=extra)
            if atual != n:
                raise ValueError('operation_conflict')
            return existente / n['conta'] / (chave[1] + '.json')
        raiz_dia = self.root / '_dias' / dia_utc(n['decided_at'])
        if is_link(self.root) or is_link(self.root / '_dias'):
            raise ValueError('symlink_forbidden')
        path = save_operation(raiz_dia, n, extra_symbols=extra)
        self._indice[chave] = raiz_dia
        return path

    async def save_async(self, record, *, extra_symbols=_PADRAO):
        n = normalize_operation(record, extra_symbols=self._extra(extra_symbols))
        lock = self._locks.setdefault((n['conta'], n['operation_id']), asyncio.Lock())
        async with lock:
            return await asyncio.to_thread(self.save, n, extra_symbols=extra_symbols)


def listar_json_ops(root_conta):
    """Arquivos de operacao de uma conta: legado plano (<ops>/<conta>/*.json)
    MAIS os particionados (<ops>/_dias/<dia>/<conta>/*.json). Para leitores
    que varrem o diretorio (relay/painel). Sem leitura de conteudo;
    OSError propaga como no glob legado."""
    root_conta = Path(root_conta)
    achados = list(root_conta.glob('*.json'))
    dias = root_conta.parent / '_dias'
    if dias.is_dir() and not is_link(dias):
        for d in sorted(os.listdir(dias)):
            if _DIA.match(d):
                pasta = dias / d / root_conta.name
                if pasta.is_dir() and not is_link(pasta):
                    achados.extend(pasta.glob('*.json'))
    return achados

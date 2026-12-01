"""offline DEMO refusal log; OFF by default; fixed reason codes only; per-reason summary; no IO unless persist_directory opt-in, no secrets, no identifiers; authority always 'none'."""


import os
from engine.ops.linkguard import is_link
import re


class DemoRefusalLog:
    __slots__ = ("_reasons", "_persist_dir", "_folded", "_dia_func",
                 "_dia_atual", "_dia_counts")

    def __init__(self):
        self._reasons = []
        self._persist_dir = None  # setado somente pela factory (opt-in persist_directory)
        # v22x4 (decisão registrada): rotacao SEM erro no teto — ao bater o
        # cap, as contagens sao consolidadas em _folded e o log segue
        # registrando (runner roda dias sem parar). Nada se perde no
        # dominio do summary (que ja e por-motivo).
        self._folded = {}
        self._dia_func = None   # setado somente pela factory (opt-in dia_func)
        self._dia_atual = None
        self._dia_counts = None

    def _validate_reason(self, reason):
        if type(reason) is not str:
            raise ValueError("fixed_reason_code_required")
        if not re.fullmatch(r"[a-z0-9_]{1,64}", reason):
            raise ValueError("fixed_reason_code_required")

    def _persist(self):
        if self._persist_dir is not None:
            from engine.storage.forex_demo_memory_json import save_memory_snapshot, snapshot_refusal_log
            save_memory_snapshot(self._persist_dir, snapshot_refusal_log(self))
            self._persist_dia()

    def _persist_dia(self):
        """v22x4 (decisão registrada): arquivo diario de recusas em
        <dir>/DEMO/dias/YYYY-MM-DD.json, guarda 30 dias (podas na
        virada do dia). So roda com dia_func injetado pela factory."""
        if self._dia_func is None:
            return
        import json
        from pathlib import Path
        dia = self._dia_func()
        if type(dia) is not str or len(dia) != 10 or dia[4] != '-' or dia[7] != '-':
            raise ValueError('invalid_dia')
        if dia != self._dia_atual:
            self._dia_atual = dia
        # foto do dia: contagens acumuladas vistas naquele dia (o
        # arquivo do dia e reescrito a cada persist; dias anteriores
        # ficam congelados na ultima foto gravada naquele dia)
        self._dia_counts = self.summary()
        dias_dir = Path(self._persist_dir) / 'DEMO' / 'dias'
        if is_link(dias_dir):
            raise ValueError('symlink_forbidden')
        dias_dir.mkdir(parents=True, exist_ok=True)
        alvo = dias_dir / (dia + '.json')
        alvo.write_text(json.dumps({'schema_version': 1, 'dia': dia,
                                    'reasons': self._dia_counts},
                                   allow_nan=False, sort_keys=True),
                        encoding='utf-8')
        # poda: guarda 30 dias (comparacao lexica de YYYY-MM-DD)
        limite = _dia_menos(dia, 30)
        for arq in dias_dir.glob('*.json'):
            if arq.stem < limite:
                arq.unlink()

    def record(self, *, reason):
        self._validate_reason(reason)
        if len(self._reasons) >= 4096:
            # rotacao: consolida no mapa dobrado e segue (sem ValueError)
            for r in self._reasons:
                self._folded[r] = self._folded.get(r, 0) + 1
            self._reasons = []
        self._reasons.append(reason)
        self._persist()

    def record_batch(self, *, reason, times):
        # Mesma validacao/capacidade de record, UMA persistencia por lote.
        self._validate_reason(reason)
        if type(times) is not int or not 1 <= times <= 4096:
            raise ValueError("invalid_times")
        if len(self._reasons) + times > 4096:
            for r in self._reasons:
                self._folded[r] = self._folded.get(r, 0) + 1
            self._reasons = []
        self._reasons.extend([reason] * times)
        self._persist()

    def summary(self):
        counts = dict(self._folded)
        for r in self._reasons:
            counts[r] = counts.get(r, 0) + 1
        return {k: counts[k] for k in sorted(counts)}

    def total(self):
        return sum(self._folded.values()) + len(self._reasons)

    @property
    def authority(self):
        return "none"


def _dia_menos(dia, n):
    from datetime import date, timedelta
    ano, mes, d = (int(p) for p in dia.split('-'))
    return (date(ano, mes, d) - timedelta(days=n)).isoformat()


def create_demo_refusal_log(*, enabled=False, persist_directory=None, dia_func=None, **kwargs):
    if type(enabled) is not bool:
        raise ValueError("strict_refusal_log_flag_required")
    if not enabled:
        return None
    if persist_directory is not None and not isinstance(persist_directory, (str, os.PathLike)):
        raise ValueError("invalid_persist_directory")
    if dia_func is not None and not callable(dia_func):
        raise ValueError("invalid_dia_func")
    if dia_func is not None and persist_directory is None:
        raise ValueError("dia_requires_persist_directory")
    log = DemoRefusalLog()
    log._persist_dir = persist_directory
    log._dia_func = dia_func
    if persist_directory is not None:
        from engine.storage.forex_demo_memory_json import load_memory_snapshot
        snap = load_memory_snapshot(persist_directory, conta='DEMO', kind='refusals')
        if snap is not None:
            # v22x4: semeia direto no mapa dobrado (sem replay 1-a-1:
            # totais acumulados podem passar de 4096 apos a rotacao e
            # cada record persistiria de novo)
            for reason in snap['reasons']:
                log._validate_reason(reason)
                vezes = snap['reasons'][reason]
                if type(vezes) is not int or vezes < 0:
                    raise ValueError('invalid_snapshot_count')
                log._folded[reason] = vezes
    return log

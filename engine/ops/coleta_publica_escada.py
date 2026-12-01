"""Escada de recusas de sessao DURAVEL para o coletor standalone v3_5.

Port stdlib-puro (Windows, Python 3.13) da semantica revisada em
engine/data/stream (v15r4, commit bdafb0d+): cooldown 5/15 min, teto de 3
recusas em janela MOVEL de 24h (a 3a recusa ja trava, sem 4a tentativa),
latch do teto reabre sozinho ao deslizar a janela; latch por estado
corrompido, relogio invertido ou falha de durabilidade e PERMANENTE.

Durabilidade: arquivo de estado JSON (escrita atomica tmp+replace+fsync) +
sentinel de latch em ARQUIVO SEPARADO (fsync + verificacao de releitura).
A PRESENCA do sentinel trava independentemente do conteudo; erro de leitura
(exceto FileNotFoundError) tambem trava - erro nunca prova ausencia.

REGRA OPERACIONAL (nao removam): restart_eligible() e SEMPRE False. Apos
QUALQUER falha de durabilidade (estado e sentinel impossiveis de gravar)
resta apenas latch em RAM: NAO ha promessa de retomada automatica segura -
exigir REVISAO HUMANA antes de qualquer reinicio do coletor.
"""
import json
import os

COOLDOWNS_S = (300, 900)
MAX_PER_DAY = 3
WINDOW_S = 86400
MARKET_CLOSED_RETRY_S = 1800

# Recusas TRANSITORIAS conhecidas (SEIS codigos): so estas entram na
# escada; qualquer outro codigo = latch na hora (desconhecido nao ganha
# retry). RateLimit/429/Challenge NUNCA entram: latch imediato do provedor.
TRANSIENT_CODES = frozenset({
    'WrongResponse', 'ServiceUnavailable', 'InternalServerError',
    'RequestTimeout', 'Busy', 'TemporarilyUnavailable',
})

_STATE_KEYS = frozenset({
    'refusals', 'latched', 'latch_until', 'cooldown_until',
    'market_closed_until', 'last_seen',
})


def fresh_state() -> dict:
    """Registro COMPLETO e fresco (ausencia de registro != JSON invalido)."""
    return {'refusals': [], 'latched': False, 'latch_until': None,
            'cooldown_until': None, 'market_closed_until': None,
            'last_seen': 0}


def latched_state(last_seen: int = 0) -> dict:
    """Registro de LATCH PERMANENTE (latch_until None)."""
    return {'refusals': [], 'latched': True, 'latch_until': None,
            'cooldown_until': None, 'market_closed_until': None,
            'last_seen': last_seen}


class RefusalLadder:
    """Escada duravel de recusas de sessao para o coletor standalone.

    state_path: arquivo JSON do estado (atomico). O sentinel de latch fica
    em state_path + '.latch' (arquivo SEPARADO, fsync + verificacao).
    """

    def __init__(self, state_path: str):
        self._state_path = state_path
        self._latch_path = state_path + '.latch'
        self.state = self._load()

    # ---------- durabilidade ----------

    def _load(self) -> dict:
        if self._sentinel_present():
            return latched_state()
        try:
            with open(self._state_path, 'r', encoding='ascii') as f:
                parsed = json.load(f)
        except FileNotFoundError:
            return fresh_state()  # ausencia de registro: registro COMPLETO
        except (OSError, ValueError):
            # Ilegivel ou JSON quebrado: latch permanente consolidado.
            st = latched_state()
            self.state = st
            self._persist_corrupt()
            return st
        if type(parsed) is not dict or set(parsed) != _STATE_KEYS:
            # JSON null, lista, objeto parcial ou chave estranha: latch
            # permanente CONTROLADO (nunca estado vazio que pareca ok).
            st = latched_state()
            self.state = st
            self._persist_corrupt()
            return st
        return parsed

    def _save(self) -> None:
        tmp = self._state_path + '.tmp'
        last = None
        for _ in range(3):  # Defender/indexador Windows seguram arquivos
            try:
                with open(tmp, 'w', encoding='ascii') as f:
                    json.dump(self.state, f, sort_keys=True)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, self._state_path)
                return
            except OSError as exc:
                last = exc
        raise last

    def _sentinel_present(self) -> bool:
        try:
            # PRESENCA trava, INDEPENDENTE do conteudo; leitura binaria de
            # 1 byte evita UnicodeDecodeError; qualquer erro que nao seja
            # FileNotFoundError tambem TRAVA (fail-CLOSED).
            with open(self._latch_path, 'rb') as f:
                f.read(1)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return True

    def _write_sentinel(self) -> bool:
        try:
            tmp = self._latch_path + '.tmp'
            with open(tmp, 'w', encoding='ascii') as f:
                f.write('latched\n')
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._latch_path)
            with open(self._latch_path, 'rb') as f:
                return f.read(1) == b'l'
        except OSError:
            return False

    def _persist_corrupt(self) -> None:
        """Latch permanente consolidado da melhor forma possivel. Se estado
        E sentinel falharem, resta SOMENTE latch em RAM: sem promessa de
        retomada automatica segura - REVISAO HUMANA obrigatoria."""
        try:
            self._save()
        except OSError:
            pass
        self._write_sentinel()

    def durability_ok(self) -> bool:
        """True se ha ALGUMA prova duravel de latch: o sentinel OU o
        arquivo de estado persistido marcado latched."""
        if self._sentinel_present():
            return True
        try:
            with open(self._state_path, 'r', encoding='ascii') as f:
                parsed = json.load(f)
        except (OSError, ValueError):
            return False
        return (type(parsed) is dict
                and parsed.get('latched') is True
                and parsed.get('latch_until') is None)

    def restart_eligible(self) -> bool:
        """SEMPRE False: este coletor nao retoma sozinho apos latch; a
        retomada exige revisao humana registrada (ver MIGRATION.md)."""
        return False

    # ---------- schema ----------

    def _schema_ok(self, now_epoch: int) -> bool:
        s = self.state
        if type(s) is not dict or set(s) != _STATE_KEYS:
            return False
        raw = s['refusals']
        if type(raw) is not list:
            return False
        if any(type(t) is not int or t < 0 for t in raw):
            return False
        if raw != sorted(raw) or (raw and now_epoch < raw[-1]):
            return False
        for k in ('cooldown_until', 'latch_until', 'market_closed_until'):
            v = s[k]
            if v is not None and (type(v) is not int or v < 0):
                return False
        if type(s['latched']) is not bool:
            return False
        # Relogio invertido contra a ULTIMA OBSERVACAO duravel (last_seen,
        # avancado so em record/record_market_closed; status() NAO avanca -
        # limite documentado: deteccao cobre operacoes de escrita).
        if type(s['last_seen']) is not int or s['last_seen'] < 0:
            return False
        return now_epoch >= s['last_seen']

    def _mark_corrupt(self) -> None:
        last = 0
        if type(self.state) is dict:
            prev = self.state.get('last_seen')
            if type(prev) is int and prev >= 0:
                last = prev
            raw = self.state.get('refusals')
            if type(raw) is list:
                ints = [t for t in raw if type(t) is int and t >= 0]
                if ints:
                    last = max(last, max(ints))
        self.state = latched_state(last_seen=last)
        self._persist_corrupt()

    def _sticky_latch(self, now_epoch: int) -> bool:
        if self.state.get('latched') is not True:
            return False
        until = self.state.get('latch_until')
        if until is None or now_epoch < until:
            return True
        # Latch do TETO: a janela deslizou, a escada reabre sozinha.
        self.state.update(latched=False, latch_until=None)
        return False

    # ---------- API ----------

    def record(self, now_epoch: int) -> int:
        """Registra recusa e devolve o cooldown em segundos; -1 = latch.
        TETO 3/24h: a 3a recusa ja devolve -1 (nao ha 4a tentativa).
        Falha ao persistir: latch PERMANENTE + sentinel (fail-closed)."""
        if type(now_epoch) is not int:
            raise ValueError('refusal clock')
        if not self._schema_ok(now_epoch):
            self._mark_corrupt()
            return -1
        if self._sticky_latch(now_epoch):
            return -1
        recent = [t for t in self.state['refusals']
                  if now_epoch - t < WINDOW_S]
        recent.append(now_epoch)
        n = len(recent)
        if n >= MAX_PER_DAY:
            self.state.update(refusals=recent, latched=True,
                              latch_until=recent[0] + WINDOW_S,
                              cooldown_until=None, last_seen=now_epoch)
            cooldown = -1
        else:
            cooldown = COOLDOWNS_S[min(n, len(COOLDOWNS_S)) - 1]
            self.state.update(refusals=recent, latched=False,
                              latch_until=None,
                              cooldown_until=now_epoch + cooldown,
                              last_seen=now_epoch)
        try:
            self._save()
        except OSError:
            # Sem durabilidade: latch PERMANENTE em RAM + sentinel
            # best-effort. Se o sentinel tambem falhar, NAO ha retomada
            # automatica segura - revisao humana obrigatoria.
            self.state = latched_state(last_seen=now_epoch)
            self._write_sentinel()
            return -1
        return cooldown

    def record_market_closed(self, now_epoch: int) -> int:
        """Mercado COMPROVADAMENTE fechado (trading_times, veredito EXATO
        True conferido pelo chamador): agenda espera fixa DURAVEL sem
        consumir a escada; -1 = latch."""
        if type(now_epoch) is not int:
            raise ValueError('refusal clock')
        if not self._schema_ok(now_epoch):
            self._mark_corrupt()
            return -1
        if self._sticky_latch(now_epoch):
            return -1
        self.state['market_closed_until'] = (
            now_epoch + MARKET_CLOSED_RETRY_S)
        self.state['last_seen'] = now_epoch
        try:
            self._save()
        except OSError:
            self.state = latched_state(last_seen=now_epoch)
            self._write_sentinel()
            return -1
        return MARKET_CLOSED_RETRY_S

    def record_market_closed_until(self, now_epoch: int, until_epoch: int) -> int:
        """Proxima abertura VERIFICADA (trading_times; alvo conferido pelo
        chamador): agenda espera DURAVEL ate o alvo sem consumir a escada;
        -1 = latch."""
        if type(now_epoch) is not int or type(until_epoch) is not int:
            raise ValueError('refusal clock')
        if until_epoch <= now_epoch:
            raise ValueError('refusal clock')
        if not self._schema_ok(now_epoch):
            self._mark_corrupt()
            return -1
        if self._sticky_latch(now_epoch):
            return -1
        self.state['market_closed_until'] = until_epoch
        self.state['last_seen'] = now_epoch
        try:
            self._save()
        except OSError:
            self.state = latched_state(last_seen=now_epoch)
            self._write_sentinel()
            return -1
        return until_epoch - now_epoch

    def latch_now(self, now_epoch: int) -> int:
        """Latch IMEDIATO (v2, integracao v3_5): codigo de recusa fora da
        allowlist transitoria (RateLimit/429/Challenge/desconhecido) nao
        ganha NENHUMA tentativa - trava permanente (latch_until None) com
        sentinel. Sempre devolve -1."""
        if type(now_epoch) is not int:
            raise ValueError('refusal clock')
        if not self._schema_ok(now_epoch):
            self._mark_corrupt()
            return -1
        self.state = latched_state(last_seen=now_epoch)
        try:
            self._save()
        except OSError:
            pass
        self._write_sentinel()
        return -1

    def status(self, now_epoch: int):
        """('latched', None) | ('wait', restante_s) | ('ok', 0). Um processo
        NOVO honra latch, cooldown e espera de mercado fechado duraveis.
        Estado invalido vira latch permanente persistido ANTES de responder.
        """
        if type(now_epoch) is not int:
            raise ValueError('refusal clock')
        if not self._schema_ok(now_epoch):
            self._mark_corrupt()
            return ('latched', None)
        if self._sticky_latch(now_epoch):
            return ('latched', None)
        cooldown_until = self.state.get('cooldown_until')
        if type(cooldown_until) is int and now_epoch < cooldown_until:
            return ('wait', cooldown_until - now_epoch)
        mc_until = self.state.get('market_closed_until')
        if type(mc_until) is int and now_epoch < mc_until:
            return ('wait', mc_until - now_epoch)
        return ('ok', 0)

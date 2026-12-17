"""Vigia de ciclo preso (ordem do usuario 30/11: watchdog que registra
ciclo preso, sem derrubar nada).

Uma thread daemon compara dois batimentos com o relogio:
- batimento do loop asyncio (um callback periodico no loop): parado =
  loop bloqueado por chamada sincrona;
- batimento de ciclo (cada linha do cycle-log): parado DENTRO da janela
  de entrada da borda = ciclo sem progresso (chamada externa pendente).
Ao detectar, registra UM erro por episodio (canal Erros existente, com
solucao) e despeja a pilha de todas as threads num arquivo local.
NUNCA cancela tarefa, nunca toca ordem/risco, nunca levanta.
Opt-in ODT_CICLO_PRESO=1; sem a flag o runner nao cria o vigia.
Imports leves (sem relay).
"""
from __future__ import annotations

import faulthandler
import os
import threading
import time
from pathlib import Path

ENV_FLAG = 'ODT_CICLO_PRESO'
ENV_LIMITE = 'ODT_CICLO_PRESO_LIMITE_S'
LIMITE_PADRAO_S = 75.0
LIMITE_LOOP_PADRAO_S = 60.0
FALHAS = {'emissao': 0, 'pilha': 0, 'laco': 0}


def ativo(env=None):
    env = os.environ if env is None else env
    return str(env.get(ENV_FLAG, '')).strip() == '1'


def limite_ciclo_s(env=None):
    env = os.environ if env is None else env
    try:
        v = float(env.get(ENV_LIMITE, ''))
    except ValueError:
        return LIMITE_PADRAO_S
    return v if 10.0 <= v <= 3600.0 else LIMITE_PADRAO_S


class VigiaCicloPreso:
    def __init__(self, work_root, *, em_janela, limite_ciclo=LIMITE_PADRAO_S,
                 limite_loop=LIMITE_LOOP_PADRAO_S, intervalo_s=5.0,
                 mono=time.monotonic, emite=None):
        self.work_root = Path(work_root)
        self.em_janela = em_janela
        self.limite_ciclo = float(limite_ciclo)
        self.limite_loop = float(limite_loop)
        self.intervalo_s = float(intervalo_s)
        self._mono = mono
        self._emite = emite
        t = mono()
        self._ciclo = t
        self._loop = t
        self._ciclo_avisado = None
        self._jan_desde = None
        self._resolvida = False
        self._loop_avisado = None
        self._parar = threading.Event()
        self._thread = None
        self.eventos = []

    def beat_ciclo(self):
        self._ciclo = self._mono()

    def beat_progresso(self):
        """Marco real concluido sem linha de log (par pre-coletado ou
        votado): reinicia a contagem do silencio, sem marcar a borda
        como resolvida. Nao e batimento periodico: se nada concluir
        depois do marco, o silencio volta a contar e o CICLO_PRESO
        dispara no limite, como num travamento real."""
        self._ciclo = self._mono()

    def beat_loop(self):
        self._loop = self._mono()

    def borda_resolvida(self):
        """A borda atual esta resolvida (pipeline terminou ou skip
        pre-pipeline pulou a borda com motivo logado): o log fica mudo
        de proposito ate a proxima janela, entao o silencio deixa de
        contar como ciclo preso ate a janela fechar. So silencia o
        CICLO_PRESO; o LOOP_PRESO segue valendo."""
        self._resolvida = True

    def verifica(self):
        """Um passo puro: devolve os eventos novos (um por episodio)."""
        agora = self._mono()
        novos = []
        idade_loop = agora - self._loop
        if idade_loop > self.limite_loop:
            if self._loop_avisado != self._loop:
                self._loop_avisado = self._loop
                novos.append(('LOOP_PRESO', idade_loop))
        if self.em_janela():
            if self._jan_desde is None:
                self._jan_desde = agora
        else:
            self._jan_desde = None
            self._resolvida = False
        # silencio conta so a partir da abertura da janela (o log fica mudo
        # de proposito entre bordas)
        idade_ciclo = agora - max(self._ciclo, self._jan_desde or 0.0)
        if (idade_ciclo > self.limite_ciclo and self._jan_desde is not None
                and not self._resolvida):
            if self._ciclo_avisado != self._ciclo:
                self._ciclo_avisado = self._ciclo
                novos.append(('CICLO_PRESO', idade_ciclo))
        for tipo, idade in novos:
            self._registra(tipo, idade)
        return novos

    def _registra(self, tipo, idade):
        self._despeja_pilha(tipo)
        msg = ('sem progresso ha %d s (limite %d s); pilha das threads em '
               'ciclo-preso-pilhas.log' % (
                   idade, self.limite_loop if tipo == 'LOOP_PRESO'
                   else self.limite_ciclo))
        try:
            if self._emite is not None:
                self._emite(self.work_root, 'vigia', tipo, 'SemProgresso',
                            msg)
            else:
                from engine.ops.erros_log import registra_erro
                registra_erro(self.work_root, 'vigia', tipo,
                              'SemProgresso', msg)
        except Exception:
            FALHAS['emissao'] += 1
        self.eventos.append((tipo, round(idade, 1)))

    def _despeja_pilha(self, tipo):
        try:
            with open(self.work_root / 'ciclo-preso-pilhas.log', 'a',
                      encoding='utf-8') as f:
                f.write('\n--- %s %s pid %d ---\n' % (
                    time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime()),
                    tipo, os.getpid()))
                f.flush()
                faulthandler.dump_traceback(file=f, all_threads=True)
        except Exception:
            FALHAS['pilha'] += 1

    def _laco(self):
        while not self._parar.wait(self.intervalo_s):
            try:
                self.verifica()
            except Exception:
                FALHAS['laco'] += 1

    def iniciar(self):
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._laco, name='odt-vigia-ciclo-preso', daemon=True)
            self._thread.start()
        return self

    def parar(self):
        self._parar.set()

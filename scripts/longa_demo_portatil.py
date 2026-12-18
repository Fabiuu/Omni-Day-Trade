"""Entrada portatil da DEMO longa (decisao registrada do dono): DEMO-only no
PROPRIO runner - recusa REAL na inicializacao, sem nenhum ramo REAL.

Diferente de scripts/aceite_1_live_demo.py (uso duplo, REAL so pelo clique
do dono no app instalado), esta entrada NAO importa a factory de uso duplo
nem oferece opcao de ambiente: a sessao nasce SEMPRE com
expected_environment='demo' (fail-closed no proprio DemoReadOnlySession:
tipo/moeda/status conferidos na API e socket DEMO em toda conexao e
reconexao) e qualquer config REAL ativa e valida no work_root aborta ANTES
de criar a sessao (RealRecusado). Nada aqui desativa, altera ou apaga a
config REAL: so recusa rodar.

Cofre opaco: o token Deriv DEMO e lido pelo _windows_token(service,
username) (WinVaultKeyring / Credential Manager do usuario), nunca por
arquivo, env ou log.
"""
import argparse
import sys
from pathlib import Path

# PR 529: invocado por caminho de script, sys.path[0] e scripts/ e um
# PYTHONPATH ignorado ou contaminado fazia engine resolver para outro
# pacote instalado; a raiz do proprio runner vence sempre.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.ops import real_config


class RealRecusado(RuntimeError):
    """Config REAL ativa e valida no work_root: a longa DEMO-only nao roda."""


def session_factory_demo_only(args, *, session_cls=None):
    """Factory DEMO-only para scripts.aceite_1_live_demo.run().

    Recusa REAL na inicializacao (RealRecusado) e devolve uma sessao
    DEMO pinnada; toda reconexao refaz a verificacao pela propria
    DemoReadOnlySession.connect_and_verify (ambiente/conta/socket DEMO).
    """
    from scripts.aceite_1_live_demo import (
        PAIRS, SYNTHETIC_SYMBOLS, _stake_config_ler, _windows_token)
    if session_cls is None:
        from engine.data.deriv_demo_readonly import DemoReadOnlySession
        session_cls = DemoReadOnlySession
    work_root = Path(getattr(args, 'work_root', '') or '.')
    if real_config.ativo_e_valido(real_config.carregar(work_root)):
        raise RealRecusado('real_config_ativo_no_work_root')
    args.expected_env = 'demo'
    stake_ativo, _ = _stake_config_ler(work_root)
    if getattr(args, 'synthetic_r100', False):
        fx_extra = fx_universo = None
        syn = SYNTHETIC_SYMBOLS
    elif getattr(args, 'universo_forex_25', False):
        from engine.data.forex_universe_20261112 import (
            FOREX_UNIVERSE_20261112)
        fx_extra = FOREX_UNIVERSE_20261112 - PAIRS
        fx_universo = FOREX_UNIVERSE_20261112
        syn = None
    else:
        fx_extra = fx_universo = syn = None
    return session_cls(
        token_provider=_windows_token(args.service, args.username),
        account_pin=args.pin, stake=stake_ativo,
        expected_environment='demo', extra_symbols=syn,
        forex_extra=fx_extra,
        reserve_universe=(fx_universo if fx_universo is not None else syn))


def monta_parser():
    """CLI da longa: NENHUMA opcao de ambiente/REAL existe aqui."""
    p = argparse.ArgumentParser(
        prog='longa_demo_portatil',
        description='DEMO longa portatil (DEMO-only; recusa REAL na '
                    'inicializacao)')
    p.add_argument('--runner-root', required=True)
    p.add_argument('--runner-commit', required=True)
    p.add_argument('--work-root', required=True)
    p.add_argument('--db-path', required=True)
    p.add_argument('--service', required=True)
    p.add_argument('--username', required=True)
    p.add_argument('--pin', required=True)
    p.add_argument('--llm-service', default='')
    p.add_argument('--llm-username', default='')
    p.add_argument('--max-minutes', type=int, required=True)
    p.add_argument('--stop-port', type=int, required=True)
    p.add_argument('--symbols', default=None)
    p.add_argument('--prova-sem-ordens', action='store_true',
                   help='prova read-only (API + OTP + socket DEMO, '
                        'can_buy=false) e sai; NUNCA chama o runner '
                        'de ordens')
    return p


def _cfg_perfil(args):
    """Mesmo perfil FIXO demo96-continuo do launcher (argv_runner), sem
    nenhum parametro livre alem dos caminhos/credenciais da sessao."""
    from decimal import Decimal
    from types import SimpleNamespace
    return SimpleNamespace(
        runner_root=args.runner_root, runner_commit=args.runner_commit,
        stake_usd=Decimal('1'), extra_args=(), max_minutes=args.max_minutes,
        db_path=args.db_path, work_root=args.work_root,
        service=args.service, username=args.username, pin=args.pin,
        llm_service=args.llm_service, llm_username=args.llm_username,
        excluir_pares=())


def _run_padrao(cmd, work_root):
    import asyncio
    from pathlib import Path as _P
    from scripts.aceite_1_live_demo import (
        _market_hours_probe, _real_calendar_factory, _real_llm_factory,
        _real_official_calendar_factory, run)
    cache = str(_P(work_root) / 'ff-calendar-cache.json')
    return asyncio.run(run(
        session_factory=session_factory_demo_only,
        llm_factory=_real_llm_factory,
        calendar_factory=lambda: _real_calendar_factory(cache),
        official_calendar_factory=_real_official_calendar_factory,
        sleep=asyncio.sleep, argv=cmd, market_probe=_market_hours_probe))


def _verifica_padrao(session):
    from scripts.evidencia_harness.segmento_demo_windows import (
        verifica_demo_virtual)
    return verifica_demo_virtual(session)


class OrdemEmProva(RuntimeError):
    """Um metodo com cara de ordem foi chamado em modo prova."""


class _GuardaSemOrdens:
    """Envelope read-only da prova: connect/close passam; qualquer
    metodo com 'buy', 'order' ou 'propos' no nome CONTA e falha."""
    _ORDEM = ('buy', 'order')
    _PROPOSTA = ('propos',)

    def __init__(self, inner):
        object.__setattr__(self, '_inner', inner)
        object.__setattr__(self, 'ordens', 0)
        object.__setattr__(self, 'propostas', 0)

    def __getattr__(self, nome):
        alvo = getattr(object.__getattribute__(self, '_inner'), nome)
        baixo = nome.lower()
        if any(t in baixo for t in self._ORDEM + self._PROPOSTA):
            def bloqueado(*a, **kw):
                campo = ('propostas'
                         if any(t in baixo for t in self._PROPOSTA)
                         else 'ordens')
                object.__setattr__(
                    self, campo, object.__getattribute__(self, campo) + 1)
                raise OrdemEmProva('ordem_em_prova')
            return bloqueado
        return alvo


def _prova_sem_ordens(args, verifica, session_cls=None):
    """Prova read-only da entrada: MESMAS travas de init da longa (ja
    aplicadas pelo main) + sessao DEMO-only verificada (API + OTP +
    socket DEMO, can_buy=false). Sai SEM chamar o runner de ordens e SEM
    criar DB. Retorna 0 ou categoria curta."""
    import asyncio
    from scripts.evidencia_harness.segmento_demo_windows import (
        ContaNaoVirtual)
    if verifica is None:
        verifica = _verifica_padrao
    session = session_factory_demo_only(args, session_cls=session_cls)
    guarda = _GuardaSemOrdens(session)
    try:
        asyncio.run(verifica(guarda))
    except ContaNaoVirtual:
        print('decisao=abortar motivo=nao_virtual', file=sys.stderr)
        return 'nao_virtual'
    except OrdemEmProva:
        print('prova_sem_ordens ordens=%d propostas=%d'
              % (guarda.ordens, guarda.propostas))
        return 'ordem_em_prova'
    except Exception:
        # Sem classificacao conclusiva = abortar; NUNCA inferir tipo por
        # mensagem do provedor.
        print('decisao=abortar motivo=nao_confirmado', file=sys.stderr)
        return 'nao_confirmado'
    # Assert explicito: ZERO ordens e ZERO propostas no modo prova -
    # FALHA real (nunca so print), mesmo se o verificador suprimiu a
    # excecao da guarda durante a verificacao.
    print('prova_sem_ordens=virtual ordens=%d propostas=%d'
          % (guarda.ordens, guarda.propostas))
    if guarda.ordens != 0 or guarda.propostas != 0:
        return 'ordem_em_prova'
    return 0


def _ciclo_noturno_portatil(cfg, agora_s):
    """Ciclo noturno (issue 342) tambem na entrada portatil.

    A agenda vivia so no loop do launcher continuo; esta entrada
    contorna o launcher e roda episodios avulsos, entao o ciclo das
    02:30 nunca era chamado e cerebro_auditoria.jsonl nao gravava.
    Reusa a mesma funcao do launcher (opt-out ODT_CICLO_NOTURNO=0,
    vencido uma vez por data local, idempotente no estado).
    """
    from scripts.launcher_demo_continuo import _ciclo_noturno_default
    return _ciclo_noturno_default(cfg, agora_s)


def main(argv=None, *, run_func=None, verifica=None, session_cls=None,
         ciclo_func=None, agora_func=None, ciclo_intervalo_s=None):
    """Sobe a longa DEMO-only (ou a prova read-only, com
    --prova-sem-ordens). Ordem das travas (todas fail-closed, antes de
    qualquer sessao/ordem): REAL ativo no work_root -> runner_commit ->
    porta de parada livre."""
    from scripts.launcher_demo_continuo import (
        _porta_livre, argv_runner, confere_runner_commit)
    args = monta_parser().parse_args(argv)
    cfg = _cfg_perfil(args)
    if real_config.ativo_e_valido(real_config.carregar(args.work_root)):
        print('decisao=abortar motivo=real_recusado', file=sys.stderr)
        return 'real_recusado'
    if not confere_runner_commit(cfg):
        print('decisao=abortar motivo=runner_commit_divergente',
              file=sys.stderr)
        return 'runner_commit_divergente'
    if not _porta_livre(args.stop_port):
        print('decisao=abortar motivo=stop_port_ocupada', file=sys.stderr)
        return 'stop_port_ocupada'
    if getattr(args, 'prova_sem_ordens', False):
        return _prova_sem_ordens(args, verifica, session_cls=session_cls)
    cmd = argv_runner(cfg)[5:]
    if args.symbols:
        cmd = cmd + ['--symbols', args.symbols]
    if run_func is None:
        run_func = _run_padrao
    if ciclo_func is None:
        ciclo_func = _ciclo_noturno_portatil
    if agora_func is None:
        import time
        agora_func = time.time
    # Ciclo noturno (issue 342) com timer no processo pai: checa na
    # entrada, periodicamente DURANTE o episodio (episodio que
    # atravessa o horario grava no horario, sem esperar o fim) e na
    # saida. Idempotente por data local; erro fica registrado com
    # retry no mesmo dia e nunca derruba a DEMO nem mascara o
    # resultado do episodio.
    from scripts.launcher_demo_continuo import (
        _AgendaCicloNoturno, _CICLO_INTERVALO_S)
    agenda = _AgendaCicloNoturno(
        cfg, ciclo_func, agora_func,
        intervalo_s=(_CICLO_INTERVALO_S if ciclo_intervalo_s is None
                     else ciclo_intervalo_s))
    agenda.checa()
    agenda.inicia()
    try:
        return run_func(cmd, args.work_root)
    finally:
        agenda.checa()
        agenda.para()


def _codigo_saida(resultado):
    """Codigo de saida da CLI: int do motor e PROPAGADO (0 = ok; != 0 =
    falha do motor, ex.: config_invalid=2); string de categoria das
    travas locais = 1; QUALQUER outro tipo = 1 (fail-closed: tipo
    inesperado nunca vira sucesso)."""
    if type(resultado) is bool:
        return 1
    if type(resultado) is int:
        return resultado if 0 <= resultado <= 255 else 1
    return 1


def cli(argv=None, **kw):
    return _codigo_saida(main(argv, **kw))


if __name__ == '__main__':
    import sys
    sys.exit(cli())

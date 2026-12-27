"""Bounded daily-backup runner: um backup por dia (UTC), cópia só para a
pasta local verificada (run_backup já valida symlink/O_EXCL/hash/decifragem).

RETENÇÃO (diário, mantém 30 dias; decisão registrada FORA do repo):
diário, mantém 30 dias — prune_old_backups roda após cada backup, na pasta
local e na pasta do Drive; só apaga depois de decifrar a cópia mais nova e
nunca apaga a última verificada. Falha na poda adia, não quebra o backup.
Sem --once, fica no agendador por até 26h e checa a cada 1h.
--once checa o dia e sai; não força backup duplicado no mesmo dia.
Sem rede por conta própria: quem sobe ao Drive é o cliente de desktop dele.

Uso: OMNI_BACKUP_PASS=... python scripts/run_backup_daily.py \
       --root . --drive-dir "/caminho/Drive/Omni DayT - Backups" \
       --sources engine/data/omni.db
"""
import argparse, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.ops.backup_retention import prune_old_backups
from engine.ops.backup_rotacao import rotaciona_backups
import engine.ops.backup_rotacao_24h7d as _rot24
from engine.ops import backup_status
from engine.ops import backup_espaco
from engine.data import saude_fontes
from engine.ops.backup_schedule import (daily_slot, drop_attempt,
                                        record_attempt, resolve_attempt)
from engine.ops.backup_durable import DurabilityUnknown, PairStateUnknown
from scripts.run_backup import main as run_backup


def retencao_so_relatorio(env=None):
    """o dono: retencao em modo RELATORIO por padrao. Apagar de verdade
    so com ODT_RETENCAO_APAGA=1 (depois de um soak)."""
    e = os.environ if env is None else env
    return e.get('ODT_RETENCAO_APAGA') != '1'


def _rotacao_24h7d(pasta, now):
    """Pacote 7 (ordem do usuario 30/11): 24 horarias + 7 diarias, so na pasta
    de backup do proprio Omni. Chamada so com ODT_ROTACAO_24H_7D=1."""
    try:
        res = _rot24.rotaciona_24h_7d(pasta, now=int(now))
    except ValueError as exc:
        print(f"rotacao 24h+7d adiada em {pasta}: {exc}")
        return None
    if res["deleted"]:
        print(f"rotacao 24h+7d: {len(res['deleted'])} arquivo(s) antigo(s) "
              f"removido(s) de {pasta}")
    return res


def retencao_ticks(work_dbs, env=None):
    """issue 35: liga cleanup_ticks (existia sem chamador) ao job diario.
    RELATORIO por padrao (dry_run); apaga so com ODT_RETENCAO_APAGA=1,
    mesma trava da retencao de backup. Banco sem tabela ticks = ignora.
    Falha num banco nao derruba o backup nem os demais."""
    import sqlite3
    from engine.jobs.retencao import cleanup_ticks
    e = os.environ if env is None else env
    try:
        dias = int(e.get('RETENCAO_DIAS', '14'))
    except (TypeError, ValueError):
        dias = 14
    seco = retencao_so_relatorio(e)
    out = []
    for db in work_dbs or []:
        try:
            conn = sqlite3.connect(str(db))
            try:
                if not conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' "
                        "AND name='ticks'").fetchone():
                    continue
                r = cleanup_ticks(conn, days_to_keep=dias, dry_run=seco)
            finally:
                conn.close()
            out.append({'db': str(db), 'ticks': r.deleted_ticks,
                        'dry_run': seco})
            print(f"retencao ticks {'RELATORIO apagaria' if seco else 'apagou'} "
                  f"{r.deleted_ticks} tick(s) de {db} (>{dias}d)")
        except Exception as exc:  # adia, nao quebra (padrao da poda)
            print(f"retencao ticks adiada em {db}: {type(exc).__name__}")
    return out

MAX_RUNTIME_S = 26 * 3600
CHECK_S = 3600


def _classe_envio(envio):
    """Classe curta e segura da falha de upload (codigo do backup_drive; no 'erro' o
    nome da excecao). Nunca a mensagem."""
    import re
    cod = str(envio.get('drive') or 'erro')
    if cod == 'erro':
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]{0,40}):', str(envio.get('detail') or ''))
        return m.group(1) if m else 'erro'
    return cod if re.match(r'^[a-z_]{1,40}$', cod) else 'erro'


def registra_envio_drive(work_root, envio, now):
    """Upload ao Drive (destination drive_api) que NAO subiu: o backup local segue
    valendo, mas a fonte 'backup' mostra ATENCAO com a CLASSE do erro e conta um
    fallback. Nunca silencio. sent=True ou destination local: nada."""
    if (type(envio) is not dict or envio.get('destination') != 'drive_api'
            or envio.get('sent') is True):
        return False
    classe = _classe_envio(envio)
    t = now + 1   # estritamente depois do OK do mesmo ciclo (erro novo = ATENCAO)
    saude_fontes.registra(work_root, 'backup', False, 'upload_drive:' + classe,
                          agora=t)
    saude_fontes.fallback('backup_upload', type(classe, (Exception,), {})(),
                          agora=t)
    saude_fontes.descarrega(work_root, agora=t)   # processo curto: grava ja
    from engine.ops.erros_log import registra_erro
    registra_erro(work_root, 'backup', 'BACKUP_FALHOU', classe,
                  'upload ao Drive nao subiu: ' + classe, agora=lambda: t)
    return True


def main(root, drive_dir, sources, *, once=False, work_root=None,
         work_dbs=(), local_only=False, horario=False, teto_mb=None,
         margem_mb=None):
    if type(once) is not bool:
        raise ValueError("once precisa ser bool")
    root_p = Path(root).resolve()
    if work_root is not None:
        # destino do backup nunca dentro do work_root (o dono): apagar ou
        # corromper o work levaria o backup junto
        d_res, w_res = Path(drive_dir).resolve(), Path(work_root).resolve()
        if d_res == w_res or w_res in d_res.parents:
            # bug 11: recusa continua fail-closed, mas registra o estado
            # antes de sair; sem registro o painel mostra sem_backup para
            # sempre e a causa fica invisivel.
            try:
                backup_status.registra(work_root, ok=False,
                                       erro='DestinoDentroDoWork')
            except Exception:
                pass
            # bug 11: a fonte 'backup' tambem reflete a recusa; sem
            # isso ela segue SEM_REGISTRO na saude das fontes.
            saude_fontes.registra(work_root, 'backup', False,
                                  'DestinoDentroDoWork')
            raise ValueError("destino do backup dentro do work_root: recusado")
    # Horario (o dono): marca propria por hora UTC; a diaria fica intacta.
    unit = "hour" if horario else "day"
    marker = root_p / "backups" / (".hourly_marker" if horario
                                   else ".daily_marker")
    # so repassa a flag quando ligada: chamadas sem ela ficam identicas as antigas
    _kw_lo = {'local_only': True} if local_only else {}
    end = time.monotonic() + MAX_RUNTIME_S
    while time.monotonic() < end:
        now = int(time.time())
        # slot sob lock: checar -> rodar -> marcar indivisíveis entre runners
        with daily_slot(marker, now=now, unit=unit) as slot:
            estado = resolve_attempt(marker, now=now) if slot.due else "none"
            if estado == "alive":
                # outro processo AINDA VIVO tem a intencao: nao roda junto
                if work_root is not None:
                    saude_fontes.registra(work_root, 'backup', False,
                                          'backup_em_curso_outro_processo',
                                          agora=now)
                raise RuntimeError("backup_attempt_owner_alive")
            if estado == "interrupted":
                print("aviso: backup anterior interrompido (processo morto); "
                      "registro preservado em .interrompido-*, seguindo com "
                      "backup novo", flush=True)
            if slot.due:
                # guarda de espaco (opt-in por env): suspende SO novos
                # backups, avisa, nunca apaga e nunca derruba o runner
                _env_esp = None
                if teto_mb is not None or margem_mb is not None:
                    # pacote 7: limites vindos da linha da task (horario);
                    # sem eles o env do processo vale como antes
                    _env_esp = dict(os.environ)
                    if teto_mb is not None:
                        _env_esp[backup_espaco.ENV_TETO] = str(teto_mb)
                    if margem_mb is not None:
                        _env_esp[backup_espaco.ENV_MARGEM] = str(margem_mb)
                _esp = backup_espaco.avalia(
                    [root_p / "backups", Path(drive_dir)], env=_env_esp)
                if _esp['estado'] in ('aviso', 'suspenso'):
                    print(f"aviso espaco backup: {_esp['estado']} "
                          f"({_esp['motivo']}) usado={_esp['usado_mb']}MB "
                          f"teto={_esp['teto_mb']}MB livre={_esp['livre_mb']}MB",
                          flush=True)
                if _esp['estado'] == 'suspenso':
                    if _rot24.ligada():
                        # teto cheio: libera o mais antigo dentro da pasta
                        # do Omni para o proximo backup nao ficar parado
                        _rotacao_24h7d(root_p / "backups", now)
                    if work_root is not None:
                        saude_fontes.registra(
                            work_root, 'backup', False,
                            'backup_espaco_' + str(_esp['motivo']), agora=now)
                        backup_status.registra(work_root, ok=False,
                                               erro='BackupEspacoSuspenso')
                    if once:
                        return
                    time.sleep(min(CHECK_S, max(0, end - time.monotonic())))
                    continue
                try:
                    record_attempt(marker)
                except Exception as exc:
                    if work_root is not None:
                        saude_fontes.registra(work_root, 'backup', False,
                                              'intent_unrecorded', agora=now)
                    raise RuntimeError("backup_intent_unrecorded") from exc
                if work_root is None:
                    try:
                        run_backup(str(root_p), drive_dir, sources,
                                   **_kw_lo)
                    except (PairStateUnknown, DurabilityUnknown):
                        raise  # a intencao FICA: estado incerto
                    except BaseException:
                        drop_attempt(marker)
                        raise
                else:
                    # v22x37u: backup com ops/memoria/votes + estado p/ painel
                    try:
                        _res = run_backup(str(root_p), drive_dir, sources,
                                          work_root=work_root,
                                          work_dbs=list(work_dbs), **_kw_lo)
                    except BaseException as exc:
                        if not isinstance(exc, (PairStateUnknown,
                                                DurabilityUnknown)):
                            drop_attempt(marker)
                        backup_status.registra(work_root, ok=False,
                                               erro=type(exc).__name__)
                        # painel de saude: so a CLASSE do erro, nunca mensagem
                        saude_fontes.registra(work_root, 'backup', False,
                                              type(exc).__name__, agora=now)
                        if isinstance(exc, ValueError):
                            # run_backup decifra a copia: ValueError = a copia
                            # verificada divergiu / nao decifrou
                            saude_fontes.registra(
                                work_root, 'backup_restauracao', False,
                                type(exc).__name__, agora=now)
                        raise
                    backup_status.registra(work_root, ok=True)
                    saude_fontes.registra(work_root, 'backup', True, agora=now)
                    # run_backup so retorna depois de decifrar a copia
                    saude_fontes.registra(work_root, 'backup_restauracao', True,
                                          agora=now)
                    # upload ao Drive que falhou: ATENCAO + fallback (depois do OK, para
                    # o erro ficar mais novo que o ultimo OK); local-only/sent: nada
                    registra_envio_drive(work_root, _res, now)
                retencao_ticks(work_dbs)
                slot.done()
                if drop_attempt(marker) != "cleared":
                    print("aviso: intencao do backup nao removida de forma "
                          "durável; proximo diario ficara bloqueado ate conferir")
                print(f"backup diário {time.strftime('%Y-%m-%d', time.gmtime(now))} feito")
                for folder in (root_p / "backups", Path(drive_dir)):
                    if _rot24.ligada() and folder == root_p / "backups":
                        _rotacao_24h7d(folder, time.time())
                        continue
                    try:
                        # o dono: RELATORIO por padrao (lista o que apagaria);
                        # a delecao real so liga com ODT_RETENCAO_APAGA=1, depois de um soak.
                        so_relatorio = retencao_so_relatorio()
                        if work_root is None:
                            res = prune_old_backups(folder, now=int(time.time()),
                                                    apenas_relatorio=so_relatorio)
                        else:
                            # rotacao 7 diarios + 4 semanais, so apos o novo
                            # backup verificado (run_backup ja decifrou a copia)
                            res = rotaciona_backups(folder, now=int(time.time()),
                                                    apenas_relatorio=so_relatorio)
                        if res.get("apagaria"):
                            print(f"retencao RELATORIO: apagaria {len(res['apagaria'])} "
                                  f"arquivo(s) de {folder}: {res['apagaria'][:20]}")
                        if res["deleted"]:
                            print(f"retenção 30d: {len(res['deleted'])} "
                                  f"arquivo(s) antigo(s) removido(s) de {folder}")
                    except ValueError as exc:
                        print(f"retenção 30d: poda adiada em {folder}: {exc}")
        if once:
            return
        print("agendador ativo: próxima checagem em até 1h", flush=True)
        time.sleep(min(CHECK_S, max(0, end - time.monotonic())))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--root', required=True)
    p.add_argument('--drive-dir', required=True)
    p.add_argument('--sources', nargs='*', default=[])
    p.add_argument('--work-root')
    p.add_argument('--work-db', nargs='*', default=[])
    p.add_argument('--local-only', action='store_true',
                   help='so copia local: NAO tenta a API do Drive (visivel na linha da task)')
    p.add_argument('--horario', action='store_true',
                   help='um backup por hora UTC (marca propria); sem a flag = diario')
    p.add_argument('--teto-mb', type=int, default=None,
                   help='teto (MB) da soma dos backups; acima suspende novos, nunca apaga')
    p.add_argument('--margem-mb', type=int, default=None,
                   help='margem minima de disco livre (MB); abaixo suspende novos')
    p.add_argument('--rotacao-24h7d', action='store_true',
                   help='rotacao 24 horarias + 7 diarias na pasta de backup do Omni')
    p.add_argument('--once', action='store_true', help='checa o dia, faz backup se devido e sai sem aguardar')
    a = p.parse_args()
    if not a.sources and not a.work_root:
        p.error('--sources ou --work-root e obrigatorio')
    if a.rotacao_24h7d:
        os.environ[_rot24.ENV_FLAG] = '1'
    main(a.root, a.drive_dir, a.sources, once=a.once, local_only=a.local_only,
         work_root=a.work_root, work_dbs=a.work_db, horario=a.horario,
         teto_mb=a.teto_mb, margem_mb=a.margem_mb)

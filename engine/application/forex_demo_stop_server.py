"""Dedicated DEMO stop server; OFF by default; loopback only; UI->owner authentication NOT solved (loopback only); never alters legacy routes; no secrets in responses."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer



_LIMITE_INVALIDO_SENTINEL = object()  # 15:03: limite nao-vazio invalido

class _DemoStopHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path == '/forex/demo/resume':
            self._resume()
            return
        if self.path == '/forex/demo/pause':
            self._pause()
            return
        if self.path == '/forex/demo/unpause':
            self._unpause()
            return
        if self.path == '/forex/demo/stake':
            self._stake()
            return
        if self.path == '/forex/demo/limite':
            self._limite()
            return
        if self.path == '/forex/demo/shutdown':
            self._shutdown()
            return
        if self.path == '/forex/real/activate':
            self._real_activate()
            return
        if self.path != '/forex/demo/stop':
            self._send_json(404, {"detail": "not found"})
            return
        # v22x37 (decisão registrada): PARAR TUDO cobre REAL - desativa o modo
        # REAL IMEDIATAMENTE (antes de qualquer outra coisa), fail-closed.
        # A falha em desativar NAO impede a parada do motor (o stop_file
        # abaixo), mas e reportada no response.
        real_desativado = None
        try:
            from engine.ops import real_config
            real_config.desativar()
            real_desativado = True
        except Exception as exc:
            real_desativado = f"falhou:{type(exc).__name__}"
        stop_file = self.server.stop_file
        if stop_file is not None:
            # v22x4 (decisão registrada): PARAR TUDO grava STOP_DONO no
            # work_root ANTES da ponte - o sinal persistente (que
            # sobrevive a reboot e o watchdog respeita) existe mesmo
            # se a ponte falhar; falha de escrita = 503, nunca ack falso.
            try:
                _gravar_stop_file(stop_file)
            except OSError:
                self._send_json(503, {
                    "stopped": False,
                    "ack": False,
                    "environment": "demo",
                    "stop_file_written": False,
                    "error": "stop_file_write_failed"
                })
                return
        if self.server.stop_bridge is None:
            # v22x4 (decisão registrada): modo ARQUIVO (runner ensaio1) - o
            # STOP_DONO gravado acima e a parada persistente real
            # (runner e watchdog ja o honram); nao ha latch sqlite.
            self._send_json(200 if real_desativado is True else 503, {
                "stopped": True,
                "ack": True,
                "persistent_kill": True,
                "environment": "demo",
                "stop_file_written": True,
                "orders_retracted": False,
                "execution_allowed": False,
                "purchase_allowed": False,
                "real_desativado": real_desativado
            })
            return
        try:
            result = asyncio.run(asyncio.wait_for(
                self.server.stop_bridge(), self.server.stop_timeout_s))
        except Exception:
            self._send_json(503, {
                "stopped": False,
                "ack": False,
                "environment": "demo",
                "error": "stop_bridge_error"
            })
            return
        if stop_file is not None:
            result = dict(result, stop_file_written=True)
        result = dict(result, real_desativado=real_desativado)
        # falha ao desativar o REAL nunca e silenciosa: 503 com o motivo
        # (o stop_file e a parada do motor ja foram feitos acima)
        if real_desativado is not True:
            self._send_json(503, result)
        elif result.get("ack") is True:
            self._send_json(200, result)
        else:
            self._send_json(503, result)

    def _stake(self):
        # v22x36f (registroitem 1): valor da entrada pelo
        # painel LOCAL (mesma fila do relay remoto): grava
        # stake_usd_pendente no odt-config.json; a DERIV valida
        # (proposal de leitura no stake_watch do runner) e so entao
        # o valor vira ativo. Shape aqui; NUNCA toca STOP_DONO.
        stop_file = self.server.stop_file
        if stop_file is None:
            self._send_json(404, {"detail": "not found"})
            return
        try:
            length = int(self.headers.get('Content-Length') or '0')
            corpo = json.loads(self.rfile.read(
                min(length, 4096)).decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            self._send_json(400, {"ok": False, "environment": "demo",
                                  "error": "stake_formato"})
            return
        import re as _re
        valor = corpo.get('stake_usd') if type(corpo) is dict else None
        if (type(valor) is not str or _re.fullmatch(
                r'[0-9]{1,6}(\.[0-9]{1,2})?', valor) is None
                or float(valor) <= 0):
            self._send_json(400, {"ok": False, "environment": "demo",
                                  "error": "stake_formato"})
            return
        cfg_path = stop_file.parent / 'odt-config.json'
        try:
            cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
            if type(cfg) is not dict:
                cfg = {}
        except (OSError, ValueError):
            cfg = {}
        cfg['stake_usd_pendente'] = valor
        try:
            tmp = cfg_path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(cfg, allow_nan=False,
                                      sort_keys=True), encoding='utf-8')
            tmp.replace(cfg_path)
        except OSError:
            self._send_json(503, {"ok": False, "environment": "demo",
                                  "error": "stake_write_failed"})
            return
        self._send_json(200, {"ok": True, "environment": "demo",
                              "stake_usd_pendente": valor})

    # issue 65: limite de perda manual pela engrenagem LOCAL, sem
    # depender do relay. Mesmo contrato do comando remoto
    # set_limite_diario/set_limite_sessao: grava o PENDENTE em
    # odt-config.json (atomico), o runner (limit_watch) valida e
    # promove ou reverte. "" = desligar. Fail-closed: formato,
    # exclusividade sessao x diario e, com REAL ativo, origem
    # 'humano' (clique do dono; nunca agente/automacao).
    _LIMITE_CHAVES = {
        'set_limite_diario': 'limite_perda_diaria_usd',
        'set_limite_sessao': 'limite_perda_sessao_usd',
    }

    @staticmethod
    def _limite_valido_local(valor):
        import re as _re
        if type(valor) is not str or not valor:
            return False
        if _re.fullmatch(r'[0-9]{1,6}(\.[0-9]{1,2})?', valor) is None:
            return False
        from decimal import Decimal, InvalidOperation
        try:
            numero = Decimal(valor)
        except InvalidOperation:
            return False
        return numero.is_finite() and numero > 0

    def _cfg_local(self):
        stop_file = self.server.stop_file
        if stop_file is None:
            return None, None
        cfg_path = stop_file.parent / 'odt-config.json'
        cfg = {}
        try:
            atual = json.loads(cfg_path.read_text(encoding='utf-8'))
            if type(atual) is dict:
                cfg = atual
        except (OSError, ValueError):
            pass
        return cfg_path, cfg

    def _limite_status(self):
        cfg_path, cfg = self._cfg_local()
        if cfg_path is None:
            self._send_json(404, {"detail": "not found"})
            return
        from engine.ops import real_config
        corpo = {"ok": True, "environment": "demo",
                 "real_ativo": real_config.ativo_e_valido(
                     real_config.carregar(cfg_path.parent))}
        for chave in self._LIMITE_CHAVES.values():
            for sufixo in ('', '_pendente'):
                valor = cfg.get(chave + sufixo)
                corpo[chave + sufixo] = (
                    valor if self._limite_valido_local(valor) else None)
        self._send_json(200, corpo)

    def _limite(self):
        cfg_path, cfg = self._cfg_local()
        if cfg_path is None:
            self._send_json(404, {"detail": "not found"})
            return
        try:
            length = int(self.headers.get('Content-Length') or '0')
            corpo = json.loads(self.rfile.read(
                min(length, 4096)).decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            corpo = None
        kind = corpo.get('kind') if type(corpo) is dict else None
        chave = self._LIMITE_CHAVES.get(kind)
        valor = corpo.get('valor') if type(corpo) is dict else None
        origem = corpo.get('origem') if type(corpo) is dict else None
        if chave is None or type(valor) is not str or (
                valor != '' and not self._limite_valido_local(valor)):
            self._send_json(400, {"ok": False, "environment": "demo",
                                  "error": "limite_formato"})
            return
        from engine.ops import real_config
        if real_config.ativo_e_valido(
                real_config.carregar(cfg_path.parent)) \
                and origem != 'humano':
            self._send_json(403, {"ok": False, "environment": "demo",
                                  "error": "limite_real_sem_humano"})
            return
        chave_outro = next(c for c in self._LIMITE_CHAVES.values()
                           if c != chave)
        if valor != '' and (
                self._limite_valido_local(cfg.get(chave_outro))
                or self._limite_valido_local(
                    cfg.get(chave_outro + '_pendente'))):
            self._send_json(409, {"ok": False, "environment": "demo",
                                  "error": "limite_exclusividade"})
            return
        cfg[chave + '_pendente'] = valor
        # issue 228: origem POR LIMITE (a global era ultima-escrita-ganha
        # e o runner nao sabia qual comando gravou o marcador). Sem
        # origem valida grava '' explicito: marcador velho do mesmo
        # limite nunca autoriza pendente novo. A global segue gravada
        # p/ runner antigo em atualizacao rolante.
        cfg[chave + '_origem'] = origem if type(origem) is str else ''
        if type(origem) is str:
            cfg['origem'] = origem
        try:
            tmp = cfg_path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(cfg, allow_nan=False,
                                      sort_keys=True), encoding='utf-8')
            tmp.replace(cfg_path)
        except OSError:
            self._send_json(503, {"ok": False, "environment": "demo",
                                  "error": "limite_write_failed"})
            return
        self._send_json(200, {"ok": True, "environment": "demo",
                              chave + '_pendente': valor or None})

    def _shutdown(self):
        # v22x36m (ordem 21:54): encerramento REAL do servidor por
        # endpoint versionado (o supervisor NAO usa mais Stop-Process em
        # nenhuma forma). Responde primeiro e agenda o shutdown do
        # serve_forever em thread separada (chamar shutdown() no proprio
        # handler travaria a resposta). O main observa alive() e o
        # processo encerra sozinho.
        # v22x36y (decisão registrada): em modo ARQUIVO grava tambem
        # ENCERRAR_RUNNER (irmao do STOP_DONO) para o RUNNER encerrar
        # de forma graciosa (rc 0 'shutdown_endpoint') - antes so o
        # servidor HTTP morria e o runner seguia (o dry do 9744d6e8 nao
        # saiu em 120s). NUNCA toca as sentinelas sagradas
        # (STOP/STOP_DONO/HALT_SISTEMA) nem o kill persistente.
        stop_file = self.server.stop_file
        signaled = False
        if stop_file is not None:
            try:
                _gravar_stop_file(stop_file.parent / 'ENCERRAR_RUNNER')
                signaled = True
            except OSError:
                signaled = False
        self._send_json(200, {"ok": True, "shutting_down": True,
                              "environment": "demo",
                              "runner_signaled": signaled})
        import threading as _threading
        _threading.Thread(target=self.server.shutdown, daemon=True).start()
    def _pause_file(self):
        # v22x36d (decisão registrada): PAUSAR/RETOMAR normal (botao separado
        # do PARAR TUDO) vive no arquivo PAUSA_NORMAL, irmao do
        # STOP_DONO no work_root. O launcher nao spawna episodio novo
        # com ele presente; settlement em curso NUNCA e interrompido.
        stop_file = self.server.stop_file
        if stop_file is None:
            return None
        return stop_file.parent / 'PAUSA_NORMAL'

    def _pause(self):
        pause_file = self._pause_file()
        if pause_file is None:
            self._send_json(404, {"detail": "not found"})
            return
        try:
            _gravar_stop_file(pause_file)
        except OSError:
            self._send_json(503, {
                "paused": False,
                "environment": "demo",
                "error": "pause_file_write_failed"
            })
            return
        self._send_json(200, {
            "paused": True,
            "environment": "demo",
            "pause_file_present": True
        })

    def _unpause(self):
        pause_file = self._pause_file()
        if pause_file is None:
            self._send_json(404, {"detail": "not found"})
            return
        try:
            pause_file.unlink(missing_ok=True)
        except OSError:
            self._send_json(503, {
                "paused": True,
                "environment": "demo",
                "error": "pause_file_remove_failed"
            })
            return
        self._send_json(200, {
            "paused": False,
            "environment": "demo",
            "pause_file_present": False
        })

    def _resume(self):
        # v22x4 (decisão registrada): RETOMAR (so o dono aperta) remove o
        # STOP_DONO. Idempotente: arquivo ja ausente = resumed true.
        # Falha de remocao = 503 (nunca confirma sem remover).
        stop_file = self.server.stop_file
        if stop_file is None:
            self._send_json(404, {"detail": "not found"})
            return
        try:
            stop_file.unlink(missing_ok=True)
        except OSError:
            self._send_json(503, {
                "resumed": False,
                "environment": "demo",
                "error": "stop_file_remove_failed"
            })
            return
        self._send_json(200, {
            "resumed": True,
            "environment": "demo",
            "stop_file_present": False
        })

    def do_GET(self):
        rota = self.path.split('?', 1)[0]
        if rota == '/forex/real':
            self._real_tela()
            return
        if rota == '/forex/real/status':
            self._real_status()
            return
        if rota == '/forex/demo/limite':
            self._limite_status()
            return
        self._send_json(405, {"detail": "method not allowed"})

    def _real_status(self):
        # Estado do modo REAL SEM segredos: nunca devolve stake/limite/pin.
        from engine.ops import real_config
        cfg = real_config.carregar()
        self._send_json(200, {
            "ok": True,
            "real_ativo": bool(cfg.get("real_ativo")),
            "ativo_e_valido": real_config.ativo_e_valido(cfg),
            "ativado_em": cfg.get("ativado_em")
        })

    def _real_tela(self):
        # v22x36n (decisão registrada): tela LOCAL de ativacao do REAL - stake,
        # limite de perda diaria e pin da conta na mesma tela, botao
        # 'Ligar', SEM confirmacao dupla. O form volta para esta tela com
        # o estado atual lido do disco (sem JS, sem cache).
        from engine.ops import real_config
        cfg = real_config.carregar()
        if real_config.ativo_e_valido(cfg):
            estado = "REAL LIGADO (ativado em %s)" % cfg.get("ativado_em")
        else:
            estado = "REAL DESLIGADO"
        if 'erro=parametros_invalidos' in self.path:
            estado += " - RECUSADO: preencha stake e pin validos (o limite e opcional)"
        if 'erro=limite_invalido' in self.path:
            estado += (" - RECUSADO: limite diario invalido -"
                       " corrija o numero ou deixe o campo vazio (sem limite)")
        if real_config.ativo_e_valido(cfg) and cfg.get('sem_limite_diario'):
            # Ajuste 15:03: AVISO CLARO enquanto ativo sem limite
            # (texto final PT/EN/ES no i18n do passo 5).
            estado += " - AVISO: SEM LIMITE DE PERDA DIARIA"
        corpo = _REAL_TELA_HTML.replace("__ESTADO__", estado).encode('utf-8')
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def _real_activate(self):
        # v22x36n (decisão registrada): botao 'Ligar' da tela LOCAL. NENHUM
        # agente ativa o REAL: esta rota so existe no loopback e e o
        # form da tela quem a chama (clique humano). Vazio ou invalido
        # NAO ativa (AtivacaoRecusada -> recusa). NUNCA compra aqui:
        # so grava o estado via real_config.ativar (fail-closed).
        from engine.ops import real_config
        try:
            length = int(self.headers.get('Content-Length') or '0')
            raw = self.rfile.read(min(length, 8192)).decode('utf-8')
        except (ValueError, UnicodeDecodeError):
            self._send_json(400, {"ok": False, "error": "corpo_invalido"})
            return
        ctype = self.headers.get('Content-Type') or ''
        via_form = 'application/x-www-form-urlencoded' in ctype
        dados = {}
        if via_form:
            from urllib.parse import parse_qsl
            dados = dict(parse_qsl(raw, keep_blank_values=True))
        elif raw.strip():
            try:
                obj = json.loads(raw)
            except ValueError:
                self._send_json(400, {"ok": False,
                                      "error": "corpo_invalido"})
                return
            if type(obj) is dict:
                dados = obj

        def _num(v):
            if type(v) in (int, float) and not isinstance(v, bool):
                return v
            if type(v) is str:
                try:
                    return float(v.strip())
                except ValueError:
                    return None
            return None

        def _num_opcional(v):
            # Ajuste 15:03/15:05: campo OPCIONAL - ausente/em branco =
            # None (vale); preenchido invalido = sentinela INVALIDO
            # (recusa, NUNCA tratado como vazio).
            if v is None or (type(v) is str and not v.strip()):
                return None
            n = _num(v)
            return n if n is not None else _LIMITE_INVALIDO_SENTINEL

        stake = _num(dados.get('stake_usd', dados.get('stake')))
        limite = _num_opcional(dados.get('limite_diario_usd',
                                         dados.get('limite_diario')))
        if limite is _LIMITE_INVALIDO_SENTINEL:
            if via_form:
                self.send_response(303)
                self.send_header('Location',
                                 '/forex/real?erro=limite_invalido')
                self.end_headers()
            else:
                self._send_json(400, {"ok": False,
                                      "error": "limite_invalido"})
            return
        pin = dados.get('account_pin')
        if not isinstance(pin, str):
            pin = '' if pin is None else str(pin)
        try:
            cfg = real_config.ativar(stake, limite, pin)
            # v22x37zc: amarra o clique a sessao atual do launcher
            real_config.registrar_clique()
        except real_config.AtivacaoRecusada:
            if via_form:
                self.send_response(303)
                self.send_header(
                    'Location', '/forex/real?erro=parametros_invalidos')
                self.end_headers()
            else:
                self._send_json(400, {"ok": False,
                                      "error": "parametros_invalidos"})
            return
        # Resposta SEM ecoar stake/limite/pin (superficie minima).
        if via_form:
            self.send_response(303)
            self.send_header('Location', '/forex/real')
            self.end_headers()
        else:
            self._send_json(200, {"ok": True, "real_ativo": True,
                                  "ativado_em": cfg.get("ativado_em")})

    def do_PUT(self):
        self._send_json(405, {"detail": "method not allowed"})

    def do_DELETE(self):
        self._send_json(405, {"detail": "method not allowed"})

    def do_PATCH(self):
        self._send_json(405, {"detail": "method not allowed"})

    def _send_json(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(json.dumps(data, separators=(',', ':')).encode())

    def log_message(self, format, *args):
        pass


_REAL_TELA_HTML = """<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Omni Day Trade - REAL</title></head>
<body>
<h1>Modo REAL</h1>
<p>Estado: <strong>__ESTADO__</strong></p>
<form method="post" action="/forex/real/activate">
<p><label>Valor da entrada (USD):<br>
<input name="stake_usd" type="text" inputmode="decimal"></label></p>
<p><label>Limite de perda diaria (USD):<br>
<input name="limite_diario_usd" type="text" inputmode="decimal"></label></p>
<p><label>Conta (pin):<br>
<input name="account_pin" type="text"></label></p>
<p><button type="submit">Ligar REAL</button></p>
</form>
<p>PARAR TUDO desliga o REAL na hora. Ao reiniciar o app/PC o REAL volta
DESLIGADO.</p>
</body></html>"""


def _gravar_stop_file(stop_file):
    with open(stop_file, 'w', encoding='utf-8') as f:
        f.write('painel\n')
        f.flush()
        import os
        os.fsync(f.fileno())


class DemoStopServer:
    def __init__(self, *, bridge, host, port, stop_timeout_s=3.0,
                 stop_file=None):
        from engine.application.forex_demo_stop_bridge import DemoStopBridge
        if bridge is None:
            # v22x4: modo ARQUIVO exige stop_file (sem bridge nem arquivo
            # o servidor nao teria efeito - falha fechado).
            if stop_file is None:
                raise ValueError('explicit_demo_stop_bridge_required')
        elif type(bridge) is not DemoStopBridge:
            raise ValueError('explicit_demo_stop_bridge_required')
        if host not in ('127.0.0.1', 'localhost'):
            raise ValueError('loopback_only_stop_server_required')
        if type(port) is not int or isinstance(port, bool) or port < 0 or port > 65535:
            raise ValueError('explicit_stop_server_port_required')
        if type(stop_timeout_s) not in (int, float) or isinstance(stop_timeout_s, bool) \
                or not 0 < stop_timeout_s <= 30:
            raise ValueError('explicit_stop_server_timeout_required')
        if stop_file is not None:
            from pathlib import Path
            if not isinstance(stop_file, Path) or stop_file.name != 'STOP_DONO' \
                    or not stop_file.parent.is_dir():
                raise ValueError('explicit_stop_dono_path_required')
        self._stop_timeout_s = float(stop_timeout_s)
        self._bridge = bridge
        self._stop_file = stop_file
        self._host = host
        self._port = port
        self._server = None
        self._thread = None
        self.port = None

    def start(self):
        self._server = ThreadingHTTPServer((self._host, self._port), _DemoStopHandler)
        self._server.stop_bridge = self._bridge
        self._server.stop_timeout_s = self._stop_timeout_s
        self._server.stop_file = self._stop_file
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def alive(self):
        # v22x36m (ordem 21:54): True enquanto o serve_forever esta de
        # pe; o endpoint de shutdown derruba o serve_forever e o loop do
        # main observa por aqui (processo encerra SEM Stop-Process).
        t = self._thread
        return bool(t is not None and t.is_alive())
    def stop(self):
        if self._server is None:
            return
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join()
        self._server = None
        self._thread = None


def create_demo_stop_server(*, enabled=False, **kwargs):
    if type(enabled) is not bool:
        raise ValueError('strict_stop_server_flag_required')
    if not enabled:
        return None
    return DemoStopServer(**kwargs)


def main(argv=None):
    # v22x4 (decisão registrada): processo dedicado do PARAR TUDO do painel
    # (ensaio1/producao): modo ARQUIVO - grava/remove STOP_DONO no
    # work_root do runner. Loopback fixo; porta default 8137 (o painel
    # aponta via OMNIDAYT_DEMO_STOP_URL).
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser()
    parser.add_argument('--work-root', required=True)
    parser.add_argument('--port', type=int, default=8137)
    args = parser.parse_args(argv)
    root = Path(args.work_root)
    if not root.is_dir():
        raise SystemExit('work_root inexistente')
    # v22x37zc: a config REAL fica no work_root (o runner le la), nunca no
    # cwd (app\\ do install, trocado pelo updater).
    import os as _os
    _os.environ['OMNI_REAL_CONFIG_ROOT'] = str(root)
    server = DemoStopServer(bridge=None, host='127.0.0.1',
                            port=args.port,
                            stop_file=root / 'STOP_DONO').start()
    try:
        import time as _time
        # v22x36m (ordem 21:54): sai do loop quando o endpoint de
        # shutdown derruba o serve_forever (processo encerra sozinho).
        while server.alive():
            _time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

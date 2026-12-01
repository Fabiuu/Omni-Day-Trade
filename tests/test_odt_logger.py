# test_odt_logger.py - testes stdlib (unittest) do odt_logger v6
# Roda em qualquer host: python3 test_odt_logger.py
# Cobre os achados das rodadas v2/v3 do Dev A. Sem ResourceWarning:
# TODO open() de leitura usa with-block.
import os
import re
import shutil
import tempfile
import threading
import unittest

from engine.bridge import odt_logger

# tabela REAL (MappingProxy), capturada antes de qualquer patch de teste
TABELA_PROXY = odt_logger._CAUSAS
TABELA_REAL = {k: frozenset(v) for k, v in odt_logger._CAUSAS.items()}

TABELA_TESTE = {
    "hmac_ausente": frozenset({"header faltando"}),
    "carga": frozenset({"x" * 71, "x" * 40}),
    "thr": frozenset({"i"}),
    "depois": frozenset({"d"}),
}


class ObjetoHostil:
    def __str__(self):
        raise ValueError("synthetic_str_failure")


class TestLogger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="odtlog_")
        self.old_home = os.environ.get("ODT_HOME")
        self.old_max = odt_logger._MAX_BYTES
        self.old_causas = odt_logger._CAUSAS
        self.old_pol = odt_logger._ROTACAO_FALHOU
        odt_logger._CAUSAS = TABELA_TESTE
        os.environ["ODT_HOME"] = self.tmp
        self.path = os.path.join(self.tmp, "logs", "erros.log")

    def tearDown(self):
        odt_logger._CAUSAS = self.old_causas
        odt_logger._MAX_BYTES = self.old_max
        odt_logger._ROTACAO_FALHOU = self.old_pol
        if self.old_home is None:
            os.environ.pop("ODT_HOME", None)
        else:
            os.environ["ODT_HOME"] = self.old_home
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _linhas(self):
        with open(self.path, encoding="ascii") as f:
            return f.read().splitlines()

    def _corpo_bytes(self):
        with open(self.path, "rb") as f:
            return f.read()

    def test_01_formato_iso_offset(self):
        odt_logger.log_erro("hmac_ausente", "header faltando")
        l = self._linhas()
        self.assertEqual(len(l), 1)
        m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2})\t([^\t]+)\t([^\t]*)$", l[0])
        self.assertIsNotNone(m, "linha fora do formato: %r" % l[0])
        self.assertEqual(m.group(2), "hmac_ausente")
        self.assertEqual(m.group(3), "header faltando")

    def test_02_str_hostil_nao_escapa(self):
        # v2 achado 1a: __str__ que lanca NAO propaga; nenhum str() chamado
        odt_logger.log_erro(ObjetoHostil(), "")
        self.assertEqual(self._linhas()[0].split("\t")[1], "causa_invalida")

    def test_03_surrogate_nao_escapa_nem_e_escrito(self):
        # v2 achado 1b: surrogate nao quebra encode nem vai pro arquivo
        odt_logger.log_erro("hmac_ausente", "x\ud800")
        l = self._linhas()
        self.assertEqual(len(l), 1)
        self.assertEqual(l[0].split("\t")[2], "")  # omitido (nao allowlisted)
        self.assertNotIn(b"\xed", self._corpo_bytes())  # sem byte de surrogate

    def test_04_baseexception_propaga(self):
        # contrato 1: KeyboardInterrupt NAO e engolido
        old = odt_logger._pasta_logs
        odt_logger._pasta_logs = lambda base=None: (_ for _ in ()).throw(KeyboardInterrupt())
        try:
            self.assertRaises(KeyboardInterrupt, odt_logger.log_erro, "hmac_ausente", "")
        finally:
            odt_logger._pasta_logs = old

    def test_05_bound_com_linha_real(self):
        # v2 achado 2: rotacao avalia o tamanho REAL da proxima linha
        odt_logger._MAX_BYTES = 101
        for _ in range(6):
            odt_logger.log_erro("carga", "x" * 71)
        with open(self.path, "rb") as f:
            real = len(f.read().splitlines(keepends=True)[0])
        p2 = self.path + ".1"
        self.assertTrue(os.path.exists(p2), "rotacao nao aconteceu")
        for p in (self.path, p2):
            self.assertLessEqual(os.path.getsize(p), max(101, real),
                                 "%s estourou bound: %d" % (p, os.path.getsize(p)))
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.path))),
                         ["erros.log", "erros.log.1"])

    def test_06_token_nao_allowlisted_e_omitido(self):
        # v2 achado 3: "Bearer ..." digitado por engano nao chega ao arquivo
        odt_logger.log_erro("hmac_ausente", "Bearer SYNTHETIC_NOT_A_SECRET")
        corpo = self._corpo_bytes().decode("ascii")
        self.assertNotIn("Bearer", corpo)
        self.assertEqual(corpo.count("\t"), 2)  # linha sobrevive, detalhe vazio

    def test_07_causa_nao_registrada(self):
        odt_logger.log_erro("nao_existe", "qualquer")
        l = self._linhas()[0].split("\t")
        self.assertEqual(l[1], "causa_invalida")
        self.assertEqual(l[2], "")

    def test_08_tabela_embutida_consistente(self):
        # v3 achado 4: a tabela embutida inteira respeita os formatos e o
        # teto de 252 bytes por linha (25 ts + 2 TAB + \n + causa + detalhe)
        self.assertTrue(TABELA_REAL, "tabela de callsites vazia")
        for causa, detalhes in TABELA_REAL.items():
            self.assertRegex(causa, r"\A[a-z0-9_]{1,64}\Z", causa)
            self.assertNotEqual(causa, "causa_invalida")
            for d in detalhes:
                self.assertRegex(d, r"\A[\x20-\x7e]{1,160}\Z", "%s/%s" % (causa, d))
        teto = 25 + 2 + 1 + max(len(c) for c in TABELA_REAL) + \
            max(len(d) for ds in TABELA_REAL.values() for d in ds)
        self.assertLessEqual(teto, 252, "pior linha da tabela: %d bytes" % teto)

    def test_08b_tabela_imutavel_em_runtime(self):
        # v4 condicao 4: MappingProxyType + frozenset; sem redefinicao em runtime
        import operator
        self.assertRaises(TypeError, operator.setitem, TABELA_PROXY, "nova", frozenset())
        self.assertRaises(TypeError, operator.delitem, TABELA_PROXY, "comando_rejeitado")
        for v in TABELA_PROXY.values():
            self.assertIsInstance(v, frozenset)

    def test_09_rotacao_travada_crescer_nao_perde_linha(self):
        # v3 achado 2, politica "crescer" (default): linha NAO e perdida
        odt_logger._MAX_BYTES = 60
        odt_logger._ROTACAO_FALHOU = "crescer"
        odt_logger.log_erro("carga", "x" * 40)
        real_replace = os.replace

        def replace_falso(a, b):
            raise OSError(32, "winerror simulado: arquivo travado")

        os.replace = replace_falso
        try:
            odt_logger.log_erro("depois", "d")  # nao levanta
        finally:
            os.replace = real_replace
        corpo = self._corpo_bytes().decode("ascii")
        self.assertIn("depois", corpo)  # linha sobreviveu
        self.assertFalse(os.path.exists(self.path + ".1"))  # nada rotacionado
        self.assertGreater(os.path.getsize(self.path), 60)  # cresceu: declarado

    def test_09b_rotacao_travada_descartar_teto_rigido(self):
        # v3 achado 2, politica "descartar": teto rigido, linha perdida
        odt_logger._MAX_BYTES = 60
        odt_logger._ROTACAO_FALHOU = "descartar"
        odt_logger.log_erro("carga", "x" * 40)  # 75 bytes: ja passa sozinho? nao:
        tamanho_inicial = os.path.getsize(self.path)
        real_replace = os.replace

        def replace_falso(a, b):
            raise OSError(32, "winerror simulado")

        os.replace = replace_falso
        try:
            odt_logger.log_erro("depois", "d")  # descartada silenciosamente
        finally:
            os.replace = real_replace
        self.assertEqual(os.path.getsize(self.path), tamanho_inicial)
        self.assertLessEqual(tamanho_inicial, 60 + 75)  # teto rigido mantido
        self.assertFalse(os.path.exists(self.path + ".1"))

    def test_09c_backup_symlink_trava_rotacao(self):
        # repro exato do negatives-dd3c76f4 (v3 achado 2): .1 symlink
        odt_logger._MAX_BYTES = 256
        odt_logger.log_erro("thr", "i")
        os.symlink(os.path.join(self.tmp, "alvo_ausente"), self.path + ".1")
        odt_logger._ROTACAO_FALHOU = "descartar"
        for _ in range(30):
            odt_logger.log_erro("thr", "i")
        self.assertLessEqual(os.path.getsize(self.path), 256)  # teto rigido
        self.assertTrue(os.path.islink(self.path + ".1"))  # link intacto

    def test_09d_knob_invalido_cai_em_teto_rigido(self):
        # v4 condicao 1: valor INVALIDO de _ROTACAO_FALHOU nao pode cair em
        # "crescer" - fail-closed para o teto rigido
        odt_logger._MAX_BYTES = 60
        odt_logger._ROTACAO_FALHOU = "valor_errado_digitado"
        odt_logger.log_erro("carga", "x" * 40)
        tamanho_inicial = os.path.getsize(self.path)
        real_replace = os.replace

        def replace_falso(a, b):
            raise OSError(32, "winerror simulado")

        os.replace = replace_falso
        try:
            odt_logger.log_erro("depois", "d")
        finally:
            os.replace = real_replace
        self.assertEqual(os.path.getsize(self.path), tamanho_inicial)

    def test_10_symlink_leaf_recusado(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        fora = os.path.join(self.tmp, "fora.txt")
        with open(fora, "w") as f:
            f.write("NAO-TOCAR\n")
        os.symlink(fora, self.path)
        odt_logger.log_erro("hmac_ausente", "header faltando")
        with open(fora) as f:
            self.assertEqual(f.read(), "NAO-TOCAR\n")

    def test_10b_symlink_em_ancestral_recusado_antes_do_makedirs(self):
        # repro exato do negatives-dd3c76f4 (v3 achado 1): home/logs -> outside
        home = os.path.join(self.tmp, "home")
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(home)
        os.makedirs(outside)
        os.symlink(outside, os.path.join(home, "logs"), target_is_directory=True)
        os.environ["ODT_HOME"] = home
        odt_logger.log_erro("hmac_ausente", "header faltando")
        self.assertFalse(os.path.exists(os.path.join(outside, "erros.log")))
        self.assertEqual(os.listdir(outside), [])  # nada criado fora

    def test_11_concorrencia_threads(self):
        def worker():
            for _ in range(50):
                odt_logger.log_erro("thr", "i")
        ts = [threading.Thread(target=worker) for _ in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(len(self._linhas()), 400)

    def test_12_sem_permissao_nao_levanta(self):
        ro = os.path.join(self.tmp, "somente_leitura")
        os.makedirs(ro)
        os.chmod(ro, 0o555)
        os.environ["ODT_HOME"] = ro  # makedirs/escrita vao falhar
        try:
            odt_logger.log_erro("hmac_ausente", "")  # best-effort: zero linhas ok
        finally:
            os.chmod(ro, 0o755)


    def test_13_v6_detalhes_terminais_aceitos(self):
        # v6: autorizacao_recusada e reconexao_esgotada entram na allowlist
        # de coletor_runtime (leitura do Dev A 14/11 16:18). Usa a tabela
        # REAL (o setUp troca para TABELA_TESTE; aqui volta a original).
        odt_logger._CAUSAS = TABELA_PROXY
        try:
            odt_logger.log_erro("coletor_runtime", "autorizacao_recusada")
            odt_logger.log_erro("coletor_runtime", "reconexao_esgotada")
        finally:
            odt_logger._CAUSAS = TABELA_TESTE
        l = self._linhas()
        self.assertEqual(len(l), 2)
        self.assertEqual(l[0].split("	")[1:], ["coletor_runtime", "autorizacao_recusada"])
        self.assertEqual(l[1].split("	")[1:], ["coletor_runtime", "reconexao_esgotada"])

    def test_14_v6_coletor_runtime_conjunto_exato(self):
        # v6 preserva os 6 detalhes v5 e adiciona EXATAMENTE 2 novos
        # (diff revisavel); nenhuma causa nova criada (10 no total, como v5)
        self.assertEqual(TABELA_REAL["coletor_runtime"], frozenset({
            "hmac_ausente", "ws_queda", "reconexao_backoff", "disco_erro",
            "sqlite_erro", "config_invalida",
            "autorizacao_recusada", "reconexao_esgotada"}))
        self.assertEqual(len(TABELA_REAL), 10)  # mesmas 10 causas da v5
        # v5 tinha 59 detalhes no total; v6 tem 61 (59 + 2, diff exato)
        self.assertEqual(sum(len(v) for v in TABELA_REAL.values()), 61)


if __name__ == "__main__":
    unittest.main(verbosity=2)

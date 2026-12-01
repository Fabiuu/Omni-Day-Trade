"""Mesma propriedade de test_durable_json.test_concurrent_writers_never_expose_partial_file
(teste antigo intocado), mas o LEITOR usa read_text_com_retry. No Windows o leitor do
teste antigo morre no 1o PermissionError (os.replace do escritor) e a thread morta
reprova o gate com -W error::PytestUnhandledThreadExceptionWarning.
Aqui: leitor vivo ate o fim, 0 JSON parcial, 0 sobra de tmp."""
import json
import threading
import time
from engine.ops import durable_json as dj


def test_escritores_concorrentes_nunca_expoem_arquivo_parcial_leitor_retry(tmp_path):
    p = tmp_path / "s.json"
    dj.write_text_durable(p, json.dumps({"n": 0}))
    stop = []
    ruim = []
    erros = []
    leituras = []

    def w(k):
        for i in range(40):
            dj.write_text_durable(p, json.dumps({"n": k * 1000 + i, "pad": "x" * 5000}))

    def r():
        while not stop:
            try:
                json.loads(dj.read_text_com_retry(p))
                leituras.append(1)
            except ValueError:
                ruim.append(1)
            except OSError as exc:
                erros.append(type(exc).__name__)
            time.sleep(0.001)  # leitor realista, nao laco apertado (starvation do replace no Windows)

    th = [threading.Thread(target=w, args=(k,)) for k in (1, 2)]
    rt = threading.Thread(target=r)
    rt.start()
    [t.start() for t in th]
    [t.join() for t in th]
    stop.append(1)
    rt.join()
    assert not ruim
    assert not erros
    assert leituras
    assert not [x for x in tmp_path.iterdir() if x.name.endswith(dj.TMP_SUFFIX)]

# TDD: status do relay passa a ser UPSERT de 1 linha (id fixo 1,
# Prefer: resolution=merge-duplicates) e heartbeat ordena por ts_epoch.desc.
import asyncio

from engine.application import forex_demo_relay as relay


SEG = 'segredo-de-teste'

ENV = {
    'ODT_RELAY_ENABLED': '1',
    'SUPABASE_URL': 'https://x.supabase.co',
    'SUPABASE_RELAY_KEY': 'k',
    'ODT_RELAY_HMAC_SECRET': SEG,
}


class _Resp:
    def __init__(self, dados, status_code=200):
        self._dados = dados
        self.status_code = status_code

    def json(self):
        return self._dados


class _HttpTabela:
    # Emula a tabela odt_status com semantica PostgREST.
    def __init__(self, comandos, seed=None, tem_coluna_latencia=True,
                 identity='ALWAYS'):
        self._comandos = comandos
        self._tem_coluna = tem_coluna_latencia
        self._identity = identity
        self.tabela = dict(seed or {})
        self._prox_id = max(self.tabela, default=0) + 1
        self.posts = []
        self.gets = []
        self.recusados = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        self.posts.append((url, headers, json))
        if url.endswith('odt_status'):
            if self._identity == 'ALWAYS' and 'id' in json:
                self.recusados.append((url, dict(json)))
                return _Resp({'code': '428C9',
                              'message': 'cannot insert a non-DEFAULT '
                                         'value into column "id"'},
                             status_code=400)
            if 'latencia' in json and not self._tem_coluna:
                return _Resp({'code': 'PGRST204',
                              'message': "Could not find the 'latencia' "
                                         "column of 'odt_status' in the "
                                         "schema cache"}, status_code=400)
            prefer = (headers or {}).get('Prefer', '')
            if 'merge-duplicates' in prefer and 'id' in json:
                self.tabela[json['id']] = dict(json)
            else:
                self.tabela[self._prox_id] = dict(json, id=self._prox_id)
                self._prox_id += 1
            return _Resp({}, status_code=201)
        return _Resp({}, status_code=201)

    async def get(self, url, headers=None):
        self.gets.append(url)
        if 'select=ts_epoch' in url:
            if 'order=ts_epoch.desc' in url:
                linhas = sorted(self.tabela.values(), key=lambda r: r['ts_epoch'], reverse=True)
            else:
                linhas = sorted(self.tabela.values(), key=lambda r: r['id'], reverse=True)
            return _Resp([{'ts_epoch': linhas[0]['ts_epoch']}] if linhas else [])
        return _Resp(self._comandos)

    async def patch(self, url, headers=None, json=None):
        return _Resp({}, status_code=200)


def _loop_n_ciclos(tmp_path, http, n):
    relogio = {'t': 1000.0}
    stop = {'stop': False}

    async def dormir(_s):
        relogio['t'] += 1
        if relogio['t'] >= 1000 + n:
            stop['stop'] = True

    return asyncio.run(relay.relay_loop(
        tmp_path, stop, env=ENV, sleep=dormir,
        agora=lambda: relogio['t'], http_factory=lambda **kw: http))


def test_upsert_uma_linha_apos_10_ciclos(tmp_path):
    http = _HttpTabela([], identity='BY DEFAULT')
    out = _loop_n_ciclos(tmp_path, http, 10)
    assert out == 'stopped'
    assert len(http.tabela) == 1
    unica = next(iter(http.tabela.values()))
    assert unica['id'] == 1
    assert unica['ts_epoch'] == 1009


def test_post_status_leva_merge_duplicates_e_id_fixo(tmp_path):
    http = _HttpTabela([], identity='BY DEFAULT')
    out = _loop_n_ciclos(tmp_path, http, 1)
    assert out == 'stopped'
    posts_status = [p for p in http.posts if p[0].endswith('odt_status')]
    assert posts_status
    for url, headers, corpo in posts_status:
        assert 'resolution=merge-duplicates' in headers.get('Prefer', '')
        assert corpo['id'] == 1


def test_heartbeat_ordena_por_ts_epoch_nao_id(tmp_path):
    http = _HttpTabela([], seed={999: {'id': 999, 'ts_epoch': 1}},
                       identity='BY DEFAULT')
    out = _loop_n_ciclos(tmp_path, http, 1)
    assert out == 'stopped'
    assert any('order=ts_epoch.desc' in u for u in http.gets if 'select=ts_epoch' in u)


def test_linha_unica_sobrevive_aos_10_ciclos_com_seed(tmp_path):
    http = _HttpTabela([], seed={999: {'id': 999, 'ts_epoch': 1}},
                       identity='BY DEFAULT')
    out = _loop_n_ciclos(tmp_path, http, 10)
    assert out == 'stopped'
    assert http.tabela[999]['ts_epoch'] == 1
    novas = [r for i, r in http.tabela.items() if i != 999]
    assert len(novas) == 1
    assert novas[0]['ts_epoch'] == 1009


def test_fake_always_recusa_id_explicito(tmp_path):
    # Sem a migration, o Postgres rejeita INSERT com id explicito;
    # a falha vira no-op e nunca derruba o ciclo do relay.
    http = _HttpTabela([])
    out = _loop_n_ciclos(tmp_path, http, 1)
    assert out == 'stopped'
    assert http.tabela == {}
    assert len(http.recusados) == 1
    assert http.recusados[0][1]['id'] == 1


def test_migration_id_by_default_existe():
    # Estado esperado apos o round da migration.
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1]
    arqs = list((raiz / 'supabase' / 'migrations').glob(
        '*odt_status_id_by_default.sql'))
    assert len(arqs) == 1
    assert ('alter column id set generated by default'
            in arqs[0].read_text(encoding='utf-8').lower())


def test_trava_colunas_inclui_id():
    # Estado esperado apos o round da trava de colunas.
    import json
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1]
    cols = json.loads((raiz / 'supabase' / 'odt_status_colunas.json').read_text(
        encoding='utf-8'))
    assert 'id' in cols['colunas']


def test_tabela_vazia_upsert_cria_linha_id_1(tmp_path):
    # Cenario do purge pg_cron: tabela vazia e o upsert recria a linha.
    http = _HttpTabela([], identity='BY DEFAULT')
    out = _loop_n_ciclos(tmp_path, http, 1)
    assert out == 'stopped'
    assert len(http.tabela) == 1
    unica = next(iter(http.tabela.values()))
    assert unica['id'] == 1
    assert unica['ts_epoch'] == 1000


def test_fallback_latencia_tambem_faz_upsert(tmp_path):
    # Base sem a coluna latencia (PGRST204): o refazer SEM a chave tem
    # que seguir UPSERT (merge-duplicates + id fixo), senao vira INSERT
    # e a tabela volta a inchar exatamente quando a migration falta.
    http = _HttpTabela([], tem_coluna_latencia=False, identity='BY DEFAULT')
    out = _loop_n_ciclos(tmp_path, http, 2)
    assert out == 'stopped'
    posts = [(u, h, j) for u, h, j in http.posts
             if u.endswith('odt_status')]
    assert len(posts) == 3
    assert all('resolution=merge-duplicates' in h.get('Prefer', '')
               for _, h, _ in posts)
    assert all(j['id'] == 1 for _, _, j in posts)
    assert 'latencia' in posts[0][2]
    assert all('latencia' not in j for _, _, j in posts[1:])
    assert len(http.tabela) == 1

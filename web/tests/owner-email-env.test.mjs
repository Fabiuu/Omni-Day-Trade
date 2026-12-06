// Testes unitarios para a configuracao fail-closed do e-mail do dono.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require2 = createRequire(import.meta.url);
const Module = require2('module');

const NextResponseStub = {
  json(body, init) {
    const jar = [];
    return {
      status: (init && init.status) ?? 200, body,
      headers: (init && init.headers) ?? {},
      cookies: { jar, set(n, v, o) { jar.push([n, v, o]); } },
    };
  },
};

let supaAuth = { getUser: async () => ({ data: {}, error: new Error('stub') }) };
const origRequire = Module.prototype.require;

function carregaAuthFresco() {
  const caminho = require2.resolve('/tmp/auth-build/lib/panel-auth.js');
  delete require2.cache[caminho];
  Module.prototype.require = function (id) {
    if (id === 'next/server') return { NextResponse: NextResponseStub };
    if (id === '@supabase/supabase-js') return { createClient: () => ({ auth: supaAuth }) };
    return origRequire.apply(this, arguments);
  };
  try {
    return require2(caminho);
  } finally {
    Module.prototype.require = origRequire;
  }
}

const supaAuthPadrao = supaAuth;
function resetaSupa(email) {
  supaAuth = email === undefined
    ? supaAuthPadrao
    : { getUser: async () => ({ data: { user: { email } }, error: null }) };
}

const req = {
  cookies: { get: (n) => n === 'odt_sb_access' ? { value: 'tok-falso' } : undefined },
  headers: { get: () => null },
};
const store = {
  get: (n) => n === 'odt_sb_access' ? { value: 'tok-falso' } : undefined,
};

async function comEnv(fn) {
  const envBackup = { ...process.env };
  try {
    process.env.SUPABASE_URL = 'https://exemplo.supabase.co';
    process.env.SUPABASE_ANON_KEY = 'anon-falso';
    delete process.env.PANEL_OWNER_EMAIL;
    await fn();
  } finally {
    process.env = envBackup;
    resetaSupa();
  }
}

test('variavel ausente rejeita sessao em ambos os caminhos', async () => {
  await comEnv(async () => {
    resetaSupa('dono@teste.dev');
    delete process.env.PANEL_OWNER_EMAIL;
    const auth = carregaAuthFresco();
    const session = await auth.getOwnerSession(req);
    assert.equal(session, null, `getOwnerSession retornou: ${JSON.stringify(session)}`);
    const cookieSession = await auth.getOwnerSessionFromCookies(store);
    assert.equal(cookieSession, null, `getOwnerSessionFromCookies retornou: ${JSON.stringify(cookieSession)}`);
  });
});

test('e-mail igual aceita sessao', async () => {
  await comEnv(async () => {
    process.env.PANEL_OWNER_EMAIL = 'dono@teste.dev';
    resetaSupa('dono@teste.dev');
    const auth = carregaAuthFresco();
    const session = await auth.getOwnerSession(req);
    assert.equal(session?.email, 'dono@teste.dev', `getOwnerSession retornou: ${JSON.stringify(session)}`);
  });
});

test('e-mail diferente rejeita sessao', async () => {
  await comEnv(async () => {
    process.env.PANEL_OWNER_EMAIL = 'dono@teste.dev';
    resetaSupa('outro@teste.dev');
    const auth = carregaAuthFresco();
    const session = await auth.getOwnerSession(req);
    assert.equal(session, null, `getOwnerSession retornou: ${JSON.stringify(session)}`);
  });
});

test('normaliza caixa e espacos do dono e do usuario', async () => {
  await comEnv(async () => {
    process.env.PANEL_OWNER_EMAIL = '  DONO@Teste.DEV  ';
    resetaSupa('dono@teste.dev');
    let auth = carregaAuthFresco();
    const normalizado = await auth.getOwnerSession(req);
    assert.equal(normalizado?.email, 'dono@teste.dev', `getOwnerSession retornou: ${JSON.stringify(normalizado)}`);

    resetaSupa('  Dono@Teste.dev ');
    auth = carregaAuthFresco();
    const comEspacos = await auth.getOwnerSession(req);
    assert.equal(comEspacos?.email, '  Dono@Teste.dev ', `getOwnerSession retornou: ${JSON.stringify(comEspacos)}`);
  });
});

test('variavel contendo apenas espacos equivale a ausente', async () => {
  await comEnv(async () => {
    process.env.PANEL_OWNER_EMAIL = '   ';
    resetaSupa('dono@teste.dev');
    const auth = carregaAuthFresco();
    const session = await auth.getOwnerSession(req);
    assert.equal(session, null, `getOwnerSession retornou: ${JSON.stringify(session)}`);
  });
});

// ---- v22x37d: rotas sem a variavel (pedido do dono 16:28:31) ----

function makeJarRota(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    map,
    jar: [],
    get(n) { const v = map.get(n); return v === undefined ? undefined : { value: v }; },
    set(n, v, o) { map.set(n, v); this.jar.push([n, v, o]); },
  };
}

const NextResponseStubRota = {
  json(body, init) {
    return { status: (init && init.status) ?? 200, body, cookies: makeJarRota() };
  },
  redirect(url) { return { status: 307, location: String(url), cookies: makeJarRota() }; },
  next(init) { return { status: 200, request: init && init.request, cookies: makeJarRota() }; },
};

function carregaRotaFresca(caminho, prefixo, supaAuth) {
  for (const chave of Object.keys(require2.cache)) {
    if (chave.startsWith('/tmp/auth-build/') || chave.startsWith('/tmp/v22x36-auth-build/')) {
      delete require2.cache[chave];
    }
  }
  const origRequire = Module.prototype.require;
  Module.prototype.require = function (id) {
    if (id === 'next/server') return { NextResponse: NextResponseStubRota };
    if (id === '@supabase/supabase-js') return { createClient: () => ({ auth: supaAuth }) };
    return origRequire.apply(this, arguments);
  };
  try {
    const modulo = require2(caminho);
    return prefixo ? { ...modulo, [prefixo]: modulo[prefixo] } : modulo;
  } finally {
    Module.prototype.require = origRequire;
  }
}

function reqCallback() {
  return {
    url: 'https://painel/api/auth/callback', cookies: makeJarRota({ odt_sb_pkce: 'verifier' }),
    nextUrl: { searchParams: { get: (k) => ({ code: 'code-ok' })[k] ?? null } },
  };
}
function reqComJson(headers, body) {
  return {
    cookies: { get: () => undefined },
    headers: { get: (k) => headers[k.toLowerCase()] ?? null },
    nextUrl: { searchParams: { get: () => null } }, json: async () => body,
  };
}
function reqMiddleware(cookies = {}) {
  return { url: 'https://painel/', cookies: makeJarRota(cookies), headers: { get: () => null } };
}
function jwtComExp(exp) {
  return `h.${Buffer.from(JSON.stringify({ exp })).toString('base64url')}.s`;
}

function configuraEnv() {
  process.env.SUPABASE_URL = 'https://proj.supabase.co';
  process.env.SUPABASE_ANON_KEY = 'anon-teste';
  delete process.env.PANEL_OWNER_EMAIL;
}

test('callback sem PANEL_OWNER_EMAIL nega sessão e volta ao login', async () => {
  configuraEnv();
  const { GET } = carregaRotaFresca('/tmp/v22x36-auth-build/app/api/auth/callback/route.js', null, {
    exchangeCodeForSession: async () => ({
      data: {
        user: { email: 'dono@teste.dev', email_confirmed_at: '2026-11-23T00:00:00Z', user_metadata: {} },
        session: { access_token: 'at-valido', refresh_token: 'rt-valido' },
      }, error: null,
    }),
  });
  const res = await GET(reqCallback());
  assert.match(res.location, /\/login$/, `redirect inesperado: ${res.location}`);
  assert.equal(res.cookies.jar.some(([nome, valor]) => nome === 'odt_sb_access' && valor), false,
    'cookie de acesso foi criado sem PANEL_OWNER_EMAIL');
});

test('confirm sem PANEL_OWNER_EMAIL responde 401 e não grava cookie', async () => {
  configuraEnv();
  const { POST } = carregaRotaFresca('/tmp/auth-build/app/api/auth/confirm/route.js', null, {
    getUser: async () => ({ data: { user: { email: 'dono@teste.dev' } }, error: null }),
  });
  const res = await POST(reqComJson(
    { host: 'painel.example', origin: 'https://painel.example' },
    { access_token: 'at-valido', refresh_token: 'rt-valido' },
  ));
  assert.equal(res.status, 401, `status inesperado: ${res.status}`);
  assert.equal(res.cookies.jar.length, 0, `cookies inesperados: ${JSON.stringify(res.cookies.jar)}`);
});

test('middleware sem PANEL_OWNER_EMAIL limpa cookies em vez de renovar', async () => {
  configuraEnv();
  const { middleware } = carregaRotaFresca('/tmp/v22x36-auth-build/middleware.js', null, {
    refreshSession: async ({ refresh_token }) => {
      assert.equal(refresh_token, 'rt-velho');
      return {
        data: {
          user: { email: 'dono@teste.dev' },
          session: { access_token: jwtComExp(Math.floor(Date.now() / 1000) + 3600), refresh_token: 'rt-novo' },
        }, error: null,
      };
    },
  });
  const req = reqMiddleware({
    odt_sb_access: jwtComExp(Math.floor(Date.now() / 1000) - 10), odt_sb_refresh: 'rt-velho',
  });
  const res = await middleware(req);
  const jar = new Map(res.cookies.jar.map((j) => [j[0], j]));
  assert.equal(jar.get('odt_sb_access')?.[2]?.maxAge, 0,
    `cookie access não foi limpo: ${JSON.stringify(res.cookies.jar)}`);
  assert.equal(jar.get('odt_sb_refresh')?.[2]?.maxAge, 0,
    `cookie refresh não foi limpo: ${JSON.stringify(res.cookies.jar)}`);
});

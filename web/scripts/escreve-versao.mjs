// v22x36d (o dono): SHA visivel no rodape do painel, mesmo
// componente no PC e na Vercel. Fonte: VERCEL_GIT_COMMIT_SHA (deploy
// CLI com git) > git rev-parse HEAD (build local/pacote) > desconhecido.
// Bug 15: o rodape mostrava SO o SHA curto; sem o X.Y.Z ao lado, build
// novo da mesma versao parecia versao errada/build antigo. A versao do
// app vem de OMNI_APP_VERSION (build_payload, fonte unica do .iss) ou
// da linha MyAppVersion do .iss no checkout; ausente/invalida = null
// (o rodape mostra so o SHA, nunca inventa versao).
import { execSync } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
let sha = process.env.VERCEL_GIT_COMMIT_SHA || '';
if (!sha) { try { sha = execSync('git rev-parse HEAD', { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim(); } catch {} }
if (!/^[0-9a-f]{40}$/.test(sha)) sha = 'desconhecido';
const curto = sha === 'desconhecido' ? sha : sha.slice(0, 7);
let app = process.env.OMNI_APP_VERSION || '';
if (!/^\d+\.\d+\.\d+$/.test(app)) {
  app = '';
  try {
    const iss = readFileSync(new URL('../../installer/omni_day_trade.iss', import.meta.url), 'utf8');
    const m = iss.match(/#define MyAppVersion "(\d+\.\d+\.\d+)"/);
    if (m) app = m[1];
  } catch {}
}
const rotulo = app ? `v${app} · ${curto}` : curto;
writeFileSync(new URL('../lib/versao.ts', import.meta.url), `const VERSAO={sha:'${sha}',curto:'${curto}',app:${app ? `'${app}'` : 'null'},rotulo:'${rotulo}'};export default VERSAO;\n`);
console.log('versao:', rotulo);

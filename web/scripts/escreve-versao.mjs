// v22x36d (o dono): SHA visivel no rodape do painel, mesmo
// componente no PC e na Vercel. Fonte: VERCEL_GIT_COMMIT_SHA (deploy
// CLI com git) > git rev-parse HEAD (build local/pacote) > desconhecido.
import { execSync } from 'node:child_process';
import { writeFileSync } from 'node:fs';
let sha = process.env.VERCEL_GIT_COMMIT_SHA || '';
if (!sha) { try { sha = execSync('git rev-parse HEAD', { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim(); } catch {} }
if (!/^[0-9a-f]{40}$/.test(sha)) sha = 'desconhecido';
const curto = sha === 'desconhecido' ? sha : sha.slice(0, 7);
writeFileSync(new URL('../lib/versao.ts', import.meta.url), `const VERSAO={sha:'${sha}',curto:'${curto}'};export default VERSAO;\n`);
console.log('versao:', curto);

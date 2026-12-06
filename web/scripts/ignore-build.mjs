// web/scripts/ignore-build.mjs — ignoreCommand da Vercel (T4, checklist v5,
// secao "Testes e CI").
//
// Regra: a Vercel so cria preview se web/ mudar E o PR nao for rascunho.
// Producao sempre constroi. Exit 0 = pula o build; exit 1 = constroi
// (convencao da Vercel para ignoreCommand).
//
// Fail-safe: qualquer duvida ou erro -> CONSTROI (exit 1). Pular um
// preview necessario e o erro grave; construir a toa so custa um build.
// Por isso: sem SHA anterior/atual, git sem historico (clone raso),
// API do GitHub fora do ar ou com rate limit, tudo vira "constroi".
//
// O draft do PR so existe na API do GitHub (a Vercel nao expoe flag de
// draft; so VERCEL_GIT_PULL_REQUEST_ID). O repo e publico, entao a
// consulta e sem token. Requisicoes sem token tem rate limit de 60/h por
// IP (compartilhado na infra da Vercel), entao o cheque de draft pode
// falhar aberto com frequencia — o cheque de web/ (local, sem rede) e
// o que faz o grosso da economia.
//
// IGNORE_BUILD_GITHUB_API_BASE existe so para os testes apontarem para
// um stub local; em producao fica o default (api.github.com).
//
// Uso na Vercel (web/vercel.json): "ignoreCommand": "node scripts/ignore-build.mjs"
// O comando roda com cwd = raiz do projeto (web/).

import { spawnSync } from 'node:child_process';
import path from 'node:path';

const API_BASE =
  process.env.IGNORE_BUILD_GITHUB_API_BASE || 'https://api.github.com';

function log(msg) {
  console.log(`ignore-build: ${msg}`);
}

async function draftCheck(owner, slug, prId) {
  const url = `${API_BASE}/repos/${owner}/${slug}/pulls/${prId}`;
  let res;
  try {
    res = await fetch(url, {
      headers: { Accept: 'application/vnd.github+json' },
      signal: AbortSignal.timeout(10000),
    });
  } catch (err) {
    log(`GitHub API fora do ar (${err.message}): constroi (fail-safe)`);
    return 1;
  }
  if (!res.ok) {
    log(`GitHub API ${res.status}: constroi (fail-safe)`);
    return 1;
  }
  let data;
  try {
    data = await res.json();
  } catch {
    log('GitHub API sem JSON: constroi (fail-safe)');
    return 1;
  }
  if (typeof data.draft !== 'boolean') {
    log('GitHub API sem campo draft: constroi (fail-safe)');
    return 1;
  }
  if (data.draft) {
    log(`PR #${prId} e rascunho: pula o build`);
    return 0;
  }
  log(`PR #${prId} nao e rascunho: constroi`);
  return 1;
}

async function main() {
  // 1) Producao sempre constroi.
  if (process.env.VERCEL_ENV === 'production') {
    log('production: constroi');
    return 1;
  }

  // 2) web/ mudou? (git diff entre o commit anterior e o atual, so web/).
  const prev = process.env.VERCEL_GIT_PREVIOUS_SHA || '';
  const sha = process.env.VERCEL_GIT_COMMIT_SHA || '';
  if (!prev || !sha) {
    log('sem SHA anterior/atual: constroi (fail-safe)');
    return 1;
  }
  const top = spawnSync('git', ['rev-parse', '--show-toplevel'], {
    encoding: 'utf-8',
  });
  if (top.status !== 0) {
    log('git rev-parse falhou: constroi (fail-safe)');
    return 1;
  }
  const toplevel = top.stdout.trim();
  // Diretorio do projeto relativo a raiz do repo (normalmente "web/").
  const projeto = path.relative(toplevel, process.cwd()) || '.';
  const diff = spawnSync(
    'git',
    ['-C', toplevel, 'diff', '--quiet', prev, sha, '--', projeto],
    { encoding: 'utf-8' },
  );
  if (diff.status === 0) {
    log(`${projeto}/ sem mudanca: pula o build`);
    return 0;
  }
  if (diff.status !== 1) {
    // 128 = erro (ex.: SHA fora do historico raso): fail-safe.
    log(`git diff falhou (status ${diff.status}): constroi (fail-safe)`);
    return 1;
  }
  log(`${projeto}/ mudou: segue para o cheque de draft`);

  // 3) PR rascunho? (so quando ha PR; push de branch sem PR constroi.)
  const prId = process.env.VERCEL_GIT_PULL_REQUEST_ID || '';
  if (!prId) {
    log('sem PR: constroi');
    return 1;
  }
  const owner = process.env.VERCEL_GIT_REPO_OWNER || '';
  const slug = process.env.VERCEL_GIT_REPO_SLUG || '';
  if (!owner || !slug) {
    log('sem owner/slug do repo: constroi (fail-safe)');
    return 1;
  }
  return draftCheck(owner, slug, prId);
}

process.exitCode = await main();

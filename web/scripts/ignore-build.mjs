// web/scripts/ignore-build.mjs — ignoreCommand da Vercel (T4, checklist v5,
// secao "Testes e CI"; fallback HEAD^: fix do limite de 100 deploys/dia,
// 2026-12-06).
//
// Regra: a Vercel so cria preview se web/ mudar E o PR nao for rascunho.
// Producao sempre constroi. Exit 0 = pula o build; exit 1 = constroi
// (convencao da Vercel para ignoreCommand).
//
// Fail-safe: qualquer duvida ou erro -> CONSTROI (exit 1). Pular um
// preview necessario e o erro grave; construir a toa so custa um build.
// Por isso: sem SHA atual, git sem historico (clone raso) ou com o
// fallback tambem falhando, tudo vira "constroi".
//
// O cheque de web/ usa DUAS bases, nesta ordem:
//   1) VERCEL_GIT_PREVIOUS_SHA..VERCEL_GIT_COMMIT_SHA (cobre o push
//      inteiro, mesmo com varios commits);
//   2) fallback HEAD^..HEAD (padrao documentado da Vercel), quando a
//      base 1 nao existe ou nao resolve no clone.
// Por que o fallback (PROVADO nos logs de build de 2026-12-06):
//   - 1o deploy de uma branch: VERCEL_GIT_PREVIOUS_SHA vem vazio
//     ("sem SHA anterior/atual: constroi", ex. item 14 18:19, item 12
//     17:59, gitleaks 14:21) — HEAD^ e o pai direto e esta no clone;
//   - branch com force-push (release-please reescreve o historico):
//     o SHA anterior e um commit orfao, fora do clone, e o diff falha
//     com status 128 ("git diff falhou (status 128): constroi").
//     HEAD^..HEAD resolve (web/ nao mudou entre os dois deploys do
//     release-please, so engine/supabase/tests).
// Limite conhecido do fallback: num push com varios commits, ele so
// cobre o ULTIMO commit — uma mudanca em web/ num commit anterior do
// mesmo push seria perdida. No fluxo do repo (1 commit por push, ou
// merge commit) isso nao acontece; producao (main) sempre constroi,
// entao o risco fica so no preview.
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
  //    Base 1: VERCEL_GIT_PREVIOUS_SHA..VERCEL_GIT_COMMIT_SHA.
  //    Base 2 (fallback): HEAD^..HEAD. Ver o comentario no topo.
  const prev = process.env.VERCEL_GIT_PREVIOUS_SHA || '';
  const sha = process.env.VERCEL_GIT_COMMIT_SHA || '';
  if (!sha) {
    log('sem SHA atual: constroi (fail-safe)');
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
  // Retorna 0 = sem mudanca, 1 = mudou, null = diff falhou.
  const diffWeb = (base, alvo) => {
    const diff = spawnSync(
      'git',
      ['-C', toplevel, 'diff', '--quiet', base, alvo, '--', projeto],
      { encoding: 'utf-8' },
    );
    if (diff.status === 0) return 0;
    if (diff.status === 1) return 1;
    return null;
  };
  let mudou = null;
  if (prev) {
    mudou = diffWeb(prev, sha);
    if (mudou === 0) {
      log(`${projeto}/ sem mudanca: pula o build`);
      return 0;
    }
    if (mudou === 1) {
      log(`${projeto}/ mudou: segue para o cheque de draft`);
    } else {
      log(`git diff com SHA anterior falhou: tenta HEAD^`);
    }
  } else {
    log('sem SHA anterior: tenta HEAD^');
  }
  if (mudou === null) {
    mudou = diffWeb('HEAD^', 'HEAD');
    if (mudou === 0) {
      log(`${projeto}/ sem mudanca no ultimo commit: pula o build`);
      return 0;
    }
    if (mudou === 1) {
      log(`${projeto}/ mudou no ultimo commit: segue para o cheque de draft`);
    } else {
      log('git diff HEAD^ falhou: constroi (fail-safe)');
      return 1;
    }
  }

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

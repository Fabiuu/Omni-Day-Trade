// Atualizacao 1 clique no painel: a decisao de mostrar o botao vem do
// GET /config/atualizacao/status do painel local (montado sem chave
// escondida; o disparo segue gated no app instalado). Sem resposta
// valida, nao mostra nada: nenhuma versao e inventada e nenhum
// segredo trafega aqui. O clique manda so {confirmar: true}; versao,
// caminho e modo sao decididos no servidor local (fail-closed).
export type StatusAtualizacao = {
  disponivel?: unknown;
  versao?: unknown;
  atual?: unknown;
  pode_atualizar?: unknown;
};

const VERSAO_RE = /^\d+\.\d+\.\d+$/;

export function atualizacaoDisponivel(
  status: unknown,
): { versao: string; atual: string; podeAtualizar: boolean } | null {
  if (!status || typeof status !== 'object') return null;
  const s = status as StatusAtualizacao;
  if (s.disponivel !== true) return null;
  if (typeof s.versao !== 'string' || !VERSAO_RE.test(s.versao)) return null;
  if (typeof s.atual !== 'string' || !VERSAO_RE.test(s.atual)) return null;
  return {
    versao: s.versao,
    atual: s.atual,
    podeAtualizar: s.pode_atualizar === true,
  };
}

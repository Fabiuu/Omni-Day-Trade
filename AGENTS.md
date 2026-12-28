# AGENTS.md - Diretrizes do Repo Omni-Day-Trade

## Visão Geral
Este documento estabelece as diretrizes sagradas para desenvolvimento no repositório Omni-Day-Trade. Todas as contribuições devem seguir rigorosamente estas regras.

## Regras Sagradas (Não negociáveis)

### 1. Fail-Closed (Zero Confiança Cega)
- **NUNCA afrouxar allowlists/validadores existentes**
- Todo código novo deve adicionar novas camadas de validação
- Sem exceções para "apenas para teste" ou "temporário"
- Se uma validação existe, ela deve ser respeitada em 100% dos casos

### 2. Zero PII (Informações Pessoais Identificáveis)
- **PROIBIDO** qualquer menção a:
  - Nomes completos ou sobrenomes
  - Endereços de e-mail
  - Números de telefone
  - IPs específicos (exceto ranges de rede autorizados)
  - Nomes de máquinas
  - Horários específicos de ordens
  - Slugs pessoais em qualquer forma
- **REGRA**: nenhum nome pessoal em arquivos do repo; a lista exata de termos proibidos esta so como hashes sha256 normalizados em `scripts/pii_slug_guarda.py`, que e a fonte canonica (nenhum nome em texto claro no repo)
- Todos os commits/issues/PRs/logs devem ser verificados quanto a PII
- Use placeholders genéricos em testes e documentação

### 3. Segurança
- **NUNCA** commitar segredos (API keys, senhas, tokens)
- Usar variáveis de ambiente ou secrets management
- Segredos existentes devem ser imediatamente revogados e substituídos

### 4. Convenção de Commits
- Format: `tipo: descrição curta e objetiva`
- Tipos permitidos: `feat`, `fix`, `docs`, `test`, `chore`, `refactor`
- Descrição no imperativo: "Adiciona validação PII" não "Adicionando validação PII"
- Sem emojis ou hashtags
- Exemplos:
  - `feat: adiciona validação PII em formulários`
  - `fix: corrige bug de autenticação`
  - `docs: atualiza README com instruções`
  - `test: adiciona testes unitários para PII detection`
  - `chore: configura dependabot para pip e github-actions`

### 5. Guardas de PII
- Respeitar e manter ativas as guardas existentes em `.github/workflows/guardas.yml`
- Novas funcionalidades devem incluir validação de PII
- Reportar imediatamente qualquer PII detectada

### 6. Testes
- Testes pesados (integration/end-to-end) só devem rodar em Actions
- Evitar testes pesados no ambiente local
- Testes unitários e de unidade podem rodar localmente

### 7. Branch Management
- Nunca fazer force-push
- Commits pequenos e atômicos
- Um arquivo/feature por commit quando possível
- Usar branch feature para desenvolvimento

## Verificação Obrigatória

Antes de qualquer commit ou PR:
1. [ ] Escanear por PII com `bash scripts/pii_slug_guarda.sh` (mesma varredura do job pii-slug-guarda)
2. [ ] Verificar ausência de segredos
3. [ ] Confirmar que guardas de PII estão verdes (se aplicável)
4. [ ] Seguir convenção de commits
5. [ ] Documentar mudanças relevantes

## Processo de PR

1. Criar PR com checklist acima
2. Marcar "Closes #N" quando aplicável
3. Aguardar aprovação com checks verdes
4. Mesclar apenas após todas as verificações

---

*Atualizado em: 2026-12-01*
*Versão: 1.0*

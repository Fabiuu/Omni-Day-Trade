# Checklist de Pull Request - Omni-Day-Trade

## Verificações Obrigatórias

### ✅ Segurança e Privacidade
- [ ] **Escaneamento PII**: Verificado com a varredura do job pii-slug-guarda (padrões em `.github/workflows/guardas.yml`)
- [ ] **Ausência de segredos**: Nenhuma API key, senha ou token commitado
- [ ] **Guardas de PII**: Todas as verificações em verde (se aplicável)

### ✅ Qualidade e Convenções
- [ ] **Convenção de commits**: Seguindo formato `tipo: descrição curta`
- [ ] **Testes**: Testes unitários cobrem as mudanças
- [ ] **Documentação**: Atualizada quando necessário

### ✅ Integração
- [ ] **CI/CD**: Todos os checks GitHub Actions verdes
- [ ] **B=0**: Contagem de falhas da suíte completa lida no junit (nunca só o status success do CI)
- [ ] **Dependências**: Atualizadas e sem vulnerabilidades conhecidas
- [ ] **Compatibilidade**: Não quebra funcionalidades existentes

## Descrição da Mudança

[Descreva brevemente as mudanças implementadas]

## Tipo de Mudança

- [ ] feat: Nova funcionalidade
- [ ] fix: Correção de bug
- [ ] docs: Mudança na documentação
- [ ] test: Adição/alteração de testes
- [ ] chore: Manutenção/organização
- [ ] refactor: Refatoração de código existente

## Checklist Adicional

- [ ] Os commits seguem a convenção estabelecida
- [ ] Não há PII nos commits/messages
- [ ] Não force-push branches
- [ ] PR referência issue relevante (Closes #N)

---

*Criado em: 2026-12-01*
*Baseado em AGENTS.md*

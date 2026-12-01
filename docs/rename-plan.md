# Plano de renomeação: "Omni Day Trade" → "Omni Day Trade"

## Contexto
Alteração apenas do **nome exibido** (textos de interface, documentação, relatórios).
Não altera: nomes de pacote/módulos/imports, arquivos/pastas, repositório, variáveis de ambiente `OMNIDAYT_*`, nomes de banco/caminhos, logs/histórico.

---

## ✅ Etapa 1 — Textos de exibição (concluída nesta tarefa)

| Arquivo | Tipo | Status |
|---------|------|--------|
| `engine/api/main.py` | FastAPI title | ✅ |
| `web/app/layout.tsx` | Layout title (Next.js) | ✅ |
| `web/public/manifest.json` | PWA manifest name/short_name | ✅ |
| `README.md` | Título principal | ✅ |
| `docs/*.md` (todos) | Texto corrido da documentação | ✅ |
| `CHANGELOG.md` | Cabeçalho e entradas | ✅ |
| `MANIFEST-dados.md` | Cabeçalho | ✅ |
| `scripts/check_news_sources.py` | Print de inicialização | ✅ |
| `AGENTS.md` | Texto das regras (apenas exibição) | ✅ |
| Testes que checavam "Omni Day Trade" | Atualizados | ✅ |

---

## ⏳ Etapa 2 — Empacotamento .exe (PC empresa)
- Atualizar `docs/empacotamento-pc.md` com novo nome exibido no instalador/atalho
- Ajustar script de build (PyInstaller/NSIS) para `product_name="Omni Day Trade"`
- **Não altera** nome do executável interno (`omni-dayt.exe` mantém compatibilidade)
- Depende: teste local no PC empresa

---

## ⏳ Etapa 3 — Repositório GitHub
- Renomear repositório remoto de `omni-t80` → `omni-day-trade` (ou similar)
- Atualizar `origin` remoto local
- Atualizar referências em CI/CD (GitHub Actions, se houver)
- **Requer autorização do dono** — decisão de branding público
- **Fica por último**

---

## ⏳ Etapa 4 — GitHub Codespace
- Atualizar nome do codespace / devcontainer (`devcontainer.json`)
- Ajustar `displayName` e `repository` url
- **Requer autorização do dono** — segue renomeação do repo
- **Fica por último**

---

## ⏳ Etapa 5 — Variáveis de ambiente `OMNIDAYT_*`
- **Não renomear** — mantêm compatibilidade com deployments existentes
- Adicionar aliases opcionais `OMNI_DAY_TRADE_*` apontando para os mesmos valores
- Documentar em `.env.example` e `docs/operacao-local.md`
- Exemplo:
  ```bash
  OMNIDAYT_TOKEN=...        # oficial (mantido)
  OMNI_DAY_TRADE_TOKEN=...  # alias opcional
  ```

---

## Resumo de decisão
- **Etapas 1–2**: Implementação técnica, sem dependência externa
- **Etapas 3–4**: **Bloqueadas** até autorização explícita do dono (branding público, URLs, remote)
- **Etapa 5**: Compatibilidade only, sem breaking changes

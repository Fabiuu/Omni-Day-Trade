# Auditoria visual Sombra: 7 de novembro de 2026

Build Next.js concluído; rota principal aproximadamente 91,5 kB de JS inicial. Foram abertas as abas Estrutura, Confiança e Validação em navegador headless real, com inspeção de screenshots desktop e celular de 390 px. Sem overflow horizontal na captura de celular. Isso valida a interface com dados de teste, não execução de trading ou calibração.

A prévia usa `scripts/preview_shadow.py`: banco descartável, rotas reais da API, entradas de journal sintéticas, zero ordens/resultados e motor parado. POST é bloqueado. Não há API de corretora ou fonte externa. Aviso visível identifica dados fictícios. Não executar esse servidor junto do backend normal na mesma porta.

Comandos locais a partir do repositório:

```sh
PYTHONPATH=. .venv/bin/python scripts/preview_shadow.py
cd web
npm run build
npm run start -- --hostname 127.0.0.1
```

O backend atende 127.0.0.1:8000 e o painel 127.0.0.1:3000. A prévia permite CORS apenas dessas origens locais. Abrir Sombra e suas três abas. Encerrar ambos os processos ao terminar. A pasta temporária do banco é removida no encerramento normal do processo.


Não houve instalação no PC, publicação do painel ou teste Windows. O processo de revisão usou dependências Node locais recriáveis; dados, git e ambientes Python foram preservados.

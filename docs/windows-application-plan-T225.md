# Omni Day Trade: preparação do aplicativo Windows

Estado: especificação de empacotamento, não instalador pronto. Não confundir com
portable/build_windows.py, que entrega somente um coletor público finito.
Nenhuma UI foi iniciada nesta etapa.

## Divisão para manter o PC leve

O PC do host deve guardar dados/histórico/filas/backup local e fazer coleta
chaves no pacote. O backend atual usa pandas/numba para indicadores; não instalar
o requirements.txt inteiro no PC por conveniência. Antes de um pacote completo,
fechar quais cálculos pertencem ao host do motor e qual é o transporte privado.
Hospedagem gratuita sustentável e TLS privado continuam sem comprovação.

## Conteúdo planejado, ainda não montado

- Nome do produto: Omni Day Trade. Entrada manual, sem auto-start/serviço/tarefa
  agendada por padrão. Toda alteração dessa política precisa de escopo próprio.
- Runtime Windows64, arquitetura/versão escolhidas a partir da compatibilidade
  de todas as dependências leves, hashes e fontes conferidos no build.
- Coletor, fila/ponte, guarda de recursos e status local. Transporte ainda precisa
  de composição executável, não apenas módulos que passam em testes separados.
- Backup criptografado local com restauração comprovada; destino externo e OAuth
  são verificados na máquina por B, sem supor que pasta sincronizada equivale a
  upload concluído. Nunca empacotar token OAuth ou senha.
- Configuração de exemplo sem valores secretos e diagnóstico offline sintético.
  Configuração efetiva só em pasta gravável do projeto/perfil autorizado.
- Manifesto por arquivo com tamanho/hash e licenças aplicáveis. Uma lista de hashes
  detecta mudança, mas não substitui assinatura, origem confiável ou teste Windows.
- UI somente depois de fechar os itens anteriores. Usar as duas telas-mock como
  referência de aceitação. REAL deve continuar visível, com indisponibilidade
  beta/demo, e bloqueado no backend/executor independentemente da tela.

## Não embarcar

`.env`, segredos, caches, `.git`, `.venv`, logs de execução, notebooks privados,
dados do usuário, arquivos do cofre, tokens, chaves de assinatura/HMAC, banco real,
saídas de teste, pesos e diretórios de download de modelos. Não copiar uma árvore
inteira para montar o aplicativo. Coleta inicial deve criar arquivos novos no
alvo e nunca confundir fixtures sintéticos com histórico de mercado.

## Critérios antes de chamar de candidato

1. Instalador/ZIP montado a partir de allowlist de componentes e dependências
   fixadas. O requirements atual inclui componentes pesados e cryptography sem
   versão exata, portanto não é lockfile suficiente para este pacote leve.
2. Diagnóstico em pasta com espaços, sem rede, sem modelo e sem conta. Recusa de
   segredo ausente sem mostrar valor, REAL e configuração desconhecida recusados.
3. Guarda ativa antes de rede e parada com resultado marcado como incompleto.
   Medir CPU/RAM real; testes fake não equivalem a limite rígido do Windows.
4. Captura autorizada -> fila -> destino reconhecido -> consumidor -> journal,
   incluindo duplicidade, queda/reconexão e dados expirados. Nenhuma ordem real.
5. Backup com WAL -> restauração íntegra, e destino externo confirmado, não apenas
   criação do arquivo local. Não realizar restauração destrutiva sobre o banco ativo.
6. Verificação no Windows autorizado e inspeção visual quando a UI for liberada.
   Linux/Python de desenvolvimento não prova duplo-clique, DLLs ou antivírus no alvo.
7. Mostrar lucro/perda como indisponível sem settlement confirmado. Candles/proxy,
   voto de LLM e snapshot fresco não são acurácia ou resultado de contrato demo.

## T225: integração offline que já pode ser afirmada

Testes usam banco SQLite sintético isolado, produtor real com predictor falso,
leitor real, Orchestrator real e build_team real. As três chamadas de prompt
(Síntese/Favor/Contra) são interceptadas por cliente local falso. O snapshot fresco
chega como dados; stale/missing/invalid não levam valores antigos ao prompt.
zero ordens. Isso prova o wiring offline, não execução LLM, qualidade dos votos,
calibração, disponibilidade cloud ou prontidão do instalador.

## T227: manifesto estático de fontes

portable/windows_manifest.py faz fechamento de imports AST a partir de oito
entradas fixas, sem importar/executar código da aplicação. O plano atual em
docs/benchmarks/T227-windows-source-plan.json contém33arquivos/171024bytes de
fontes/schema. Dependências diretas externas detectadas: cryptography e websockets.
Não há import pesado detectado nesse fechamento. Dependência desconhecida ou
execução/import dinâmico detectados bloqueiam o rótulo de fonte leve.
Isso não inclui dependências transitivas das wheels, DLLs, runtime Windows,
licenças, assinatura, UI ou lockfile completo. Não é um resolvedor Python
completo nem sandbox de código; imports construídos indiretamente podem escapar
à análise estática. Todos os gates de release/instalação permanecem falsos.
O manifesto não copia arquivos, monta ZIP/.exe nem altera a máquina alvo.

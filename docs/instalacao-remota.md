# Instalação Windows pelo próprio dono (local ou via AnyDesk)

Estado em 06/11: checklist de preparação. O pacote .exe ainda NÃO está
liberado; não há download aprovado nem instalação a executar agora.

## Autorização e escopo

Em 06/11 às o dono confirmou ser um dos profissionais de TI e
permitiu usar o PC da empresa para o Omni Day Trade. Ele próprio poderá acessar
seu PC de casa pelo AnyDesk caso o projeto não termine antes de 17h.
Este plano NÃO envolve acesso remoto pelo assistente, nem precisa de ID,
senha ou acesso AnyDesk. Não enviar esses dados no chat.

A permissão de uso da conta/API Deriv mantém DEMO apenas e as regras
existentes. Não pressupõe parâmetros de uma ordem de teste ainda não
acordados. Segredos nunca entram no pacote, repo, logs ou conversa.

## Antes de instalar

1. Aguardar liberação do back end, deploy, build Windows e checklist verde.
2. Usar apenas o link do build liberado, verificar identificação/checksum
   fornecidos com o pacote e tamanho/arquitetura x64.
3. Criar pasta exclusiva do Omni Day Trade, sem mover ou ler arquivos da empresa.
4. Não desativar antivírus/SmartScreen, não criar exceção abrangente e não
   executar como administrador por tentativa. Bloqueio exige diagnóstico
   ou aprovação específica de TI, não contorno automático.
5. Manter AnyDesk sob controle do dono. Não alterar configuração de acesso
   remoto, firewall, inicialização do Windows ou permissões da rede.

## Configuração e primeiro teste

1. Extrair o pacote aprovado; usar o procedimento seguro que acompanhar o
   build para configurar token DEMO e token da ponte separadamente.
   Não copiar segredos do chat nem enviá-los por AnyDesk/chat.
2. Abrir manualmente o .exe. A guarda Windows precisa validar os limites
   ANTES da conexão/ordens; erro na guarda impede iniciar a operação.
3. Conferir saúde da ponte e do painel privado, conta virtual confirmada,
   dados atuais e parada/retomada. Não fazer ordem antes de aprovar seus
   parâmetros e limites demo.
4. Medir RAM/CPU durante operação normal e reconexão. Meta <=300MB,
   CPU média <5%, prioridade baixa; teto absoluto de metade dos recursos,
   com corte de RAM conservador em 3,5GB e CPU total <=50%.
5. Fechar/reabrir e verificar recuperação/reconciliação sem duplicação.
6. Confirmar que não há auto-start, instalação de serviço, tarefa agendada
   ou processo pesado. Encerrar pelo comando documentado e conferir saída.

## Se falhar

Parar o programa; preservar somente logs sanitizados do projeto. Informar
mensagem de erro, versão do build e etapa. Não enviar .env, tokens, dumps
de memória ou dados da empresa. Não repetir ordens para testar sem conferir
portfolio/journal. Não reinstalar dependências ou trocar configurações de
rede por conta deste checklist. A liberação fica pendente até a correção.

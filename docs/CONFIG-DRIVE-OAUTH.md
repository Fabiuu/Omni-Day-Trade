# Conectar o Google Drive (backup) — passo a passo

O backup criptografado do Omni Day Trade vai para o seu Google Drive via
API (não usamos Drive sincronizado). Você conecta a sua conta Google UMA
vez pela **Configuração Inicial** (card "Google"). Leva uns 5 minutos.
O Drive é **opcional**: sem ele o backup local já funciona.

## O que você precisa
- Uma conta Google (a que vai guardar o backup).
- O Omni Day Trade instalado no PC.

## Passo a passo

1. **Crie um projeto no Google Cloud.**
   - Abra https://console.cloud.google.com/ e entre com a sua conta.
   - No topo, clique no seletor de projeto → **Novo projeto** → nome
     `omnidaytrade-backup` → **Criar**.

2. **Ative a Drive API.**
   - No menu, vá em **APIs e serviços → Biblioteca**.
   - Procure **Google Drive API** → clique → **Ativar**.

3. **Configure a tela de permissão (OAuth).**
   - Vá em **APIs e serviços → Tela de permissão OAuth**.
   - Tipo **Externo** → **Criar**. Preencha só o nome do app
     (`Omni Day Trade`) e o seu e-mail. Pule as demais etapas
     (pode deixar o app em "teste").
   - Com o app em "teste", adicione **o seu próprio e-mail** como
     usuário de teste (Tela de permissão OAuth → Usuários de
     teste). Sem isso o Google bloqueia o seu login.

4. **Crie a credencial (client_secret).**
   - Vá em **APIs e serviços → Credenciais**.
   - **Criar credenciais → ID do cliente OAuth** → tipo
     **App para computador** → nome `omnidaytrade` → **Criar**.
   - Clique em **Fazer download do JSON** (o `client_secret`).

5. **Cole o JSON no card Google (sem arquivo em disco).**
   - Abra a Configuração Inicial do Omni → card **Google** → cole o
     conteúdo inteiro do JSON baixado no campo do client_secret e
     salve. Ele vai direto para o **cofre do Windows**
     (Credential Manager); nenhum arquivo fica em disco.
   - Depois de colar, **apague o arquivo JSON baixado** da pasta de
     Downloads.

6. **Conecte pela Configuração Inicial.**
   - No mesmo card **Google**, clique em **Conectar**. O navegador
     abre o consent screen do Google; entre com a sua conta e
     permita. O aviso de "app não verificado" é esperado para app
     em teste do seu próprio projeto: avance em **Continuar**.
   - Pronto: o backup passa a subir sozinho.

## Observações
- Client_secret e token ficam só no **cofre do Windows** do seu PC,
  nunca em arquivo. Não compartilhe o JSON do client_secret.
- O escopo pedido é o mínimo (`drive.file`): o app só vê os arquivos
  que ele mesmo cria na pasta `OmniDayTrade-backups`.
- Enquanto o Drive não estiver conectado, o backup continua sendo
  gravado localmente (snapshot de hora em hora). Nada se perde.

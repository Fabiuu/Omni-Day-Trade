# Hospedagem e keep-alive

Configure uma vez para manter o motor demo acordado no Render Free:

1. Crie o web service no Render a partir deste repositório. O blueprint `render.yaml` preenche a configuração e seleciona o plano Free, sem cartão.
2. Após o deploy, anote a URL pública: `https://seu-app.onrender.com`.
3. No UptimeRobot (grátis e sem cartão), crie um monitor HTTP(s) para `https://seu-app.onrender.com/health`, com intervalo de 5 minutos e alerta por e-mail do dono.
4. No cron-job.org (grátis), crie um job para `https://seu-app.onrender.com/health` a cada 10 minutos.
5. Confirme que ambos os pingers estão ativos e que `/health` retorna saudável; os alertas devem chegar ao e-mail configurado no UptimeRobot.

Não aponte nenhum monitor para `/robots.txt`: requests nesse caminho não acordam o serviço. O serviço acordado 24/7 consome 720–744 das 750 horas grátis mensais do workspace; não crie um segundo serviço Free no mesmo workspace. O filesystem do Render é efêmero e spin-down ou redeploy apaga o SQLite local. Se os dois pingers falharem, o motor dorme após 15 minutos e acorda sozinho no próximo ping; a perda esperada é de cerca de 1 minuto de ticks durante o despertar, além dos ticks do período dormido.

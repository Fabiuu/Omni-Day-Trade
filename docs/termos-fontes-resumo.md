# Resumo de termos das fontes de dados (revisão humana pendente)

Material de referência, não parecer jurídico. O aceite na tela de primeiro uso
fica "pendente de leitura humana" até decisão do operador.

## CBOE (VIX_History.csv)
Fonte: https://www.cboe.com/terms (Terms and Conditions for Use of Cboe Websites)

Pontos-chave:
1. USO PESSOAL: permitido visualizar/imprimir/baixar uma cópia dos Materiais
   para uso pessoal não comercial, mantendo os avisos de copyright.
2. REDISTRIBUIÇÃO/DERIVADOS: proibido sem consentimento prévio por escrito,
   inclusive criar trabalho derivado (produto, serviço ou índice) ou usar
   para verificar/corrigir outros dados. Pedido formal via "Request to Use
   Cboe Content".
3. TRADING: os dados são Material do site; uso como insumo de decisão de
   trading pessoal não é endossado nem licenciado explicitamente.
4. Página do CSV: https://www.cboe.com/tradable_products/vix/vix_historical_data

Leitura do projeto: baixar o CSV diário e usar o fechamento do VIX como
CONTEXTO macro local (uma feature, sem criar índice/produto derivado e sem
redistribuir) é o uso mais próximo do permitido; a decisão final é do operador.

## FRED (St. Louis Fed)
Séries públicas via API/fredgraph; respeitar os termos de uso do FRED e citar
a fonte. Uso como contexto macro local, sem redistribuição.

## Deriv
Cotações via API pública da Deriv para a própria conta; respeitar os termos da
plataforma. Nenhum dado é redistribuído.

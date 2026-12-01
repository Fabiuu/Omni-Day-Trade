# CFTC Legacy Futures Only: transformação offline

Entrada: CSV oficial sem cabeçalho,129 campos. O chamador declara explicitamente a família Legacy Futures Only. Não identifica TFF automaticamente por largura: a declaração não é prova da origem; o chamador deve validar a fonte. Outros relatórios são rejeitados quando declarados. Nenhuma coleta/rede/login adicionada.

Mapeamento1-based conferido no esquema oficial: código4, data YYMMDD2/data ISO3, noncommercial long9/short10/spread11, commercial long12/short13, total reportable long14/short15. Esses totais NÃO incluem nonreportable, não representam total_all. O código mantém zeros. Não deduz par spot a partir de nome: mapeamento exato continua obrigatório no builder T84.

Manifesto obrigatório por data-base: timestamp UTC de publicação e URL. Sem inferência de sexta-feira/mtime/hora de download. Rejeita publicação antes da data-base. A função não comprova a autenticidade do manifesto nem freshness atual, que pertence ao builder com clock observado. Publicação futura em relação ao consumidor só é rejeitada no builder, não por um relógio inventado no transformador. Dicionários Python não retêm chaves duplicadas; a ingestão do manifesto deve rejeitar duplicatas antes da conversão a dict.

Valida129 campos, datas concordantes, posições inteiras não negativas, posições noncommercial obrigatórias, duplicata código/data, CSV malformado,16MiB/10000linhas. Campos opcionais vazios ficam None, não zero. SHA256 é da serialização CSV canônica de campos já parseados, não dos bytes originais. O parser T84 lê a saída em testes de roundtrip. Todos os fixtures são sintéticos, incluindo horários, não evidência de publicação real.

Fontes verificadas na preparação:
- https://www.cftc.gov/MarketReports/CommitmentsofTraders/HistoricalViewable/cotvariableslegacy.html
- https://www.cftc.gov/dea/newcot/deafut.txt
- https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm

Não é índice pronto de Medo e Ganância nem gatilho intraminuto. Default off, sem score/trading.

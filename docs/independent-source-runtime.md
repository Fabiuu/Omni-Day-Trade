# Independent permitted sources, 2026-11-07

Four feeds have current realHTTP200 evidence: Fed20,ECB15,AgênciaBrasilEconomia10,
Internacional10. GDELTmetadata query returned200 in one public validation, but
serverruntime returned429 on its first attempt; latchedwithoutretry. It is not
an active fifthsource. No articletext/images are downloaded from thirdparties.

Officialterms checked by the operator, not assumed from codeagent output:
https://www.federalreserve.gov/disclaimer.htm
https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html
https://agenciabrasil.ebc.com.br/en/about
https://gdeltproject.org/about.html
https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/
ECBaccuratecredit, Fedthirdpartyexceptions, AgênciaBrasilagencycontentonly.
GDELTunrestricted datasets are not a license for thirdpartyarticlebodies.

Resource/stopguards and operationalstate are in CONTEXTO. Errors latch rather
than loop. Restart restores denials from status; status is operatorstate, not
sourceauthority. XMLitemtagfilter ignores nestednonitemtags. httpxclienttimeout
and outerdeadline apply. SQLitepagecap prevents DBgrowth past32MiB. RSSlimit is
sampledprocessusage, not an OShardlimit; timeout/cleanup can have schedulinglag.
Thecadence is deliberatelyminimum15min AFTERround, not anchored15minstarts.

LocalSourceContext only reads known sources, validpublicationtimes and recent
fetchedtimestamps; synthetic mode returnsnothing. SourceContextCycle calls the
real deterministicNewsAnalyst shadow and prepares a bounded24hresearchcontext
directionaledge, calibration, providerinference ororders. Unknown/missingmodel
outputs remainpending. Same generalmacro/geopolitics context is permitted across

IndependentT134review contained falsepositives (itemtagfilter, boolrejection,
providedHTTPtimeout, conservativecadence). Confirmedimprovements were enforced
SQLitecap, externalrequestdeadline and boundedcheckpoint. Regressiontests cover
those plus provenance, staleexclusion, syntheticsisolation and persisteddenial.

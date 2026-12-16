# SINCA — Sistema Interestadual de Clima e Agrometeorologia

Painel estático de séries climáticas e agrometeorológicas por estação (índices ETCCDI, ENSO, SPI/SPEI, horas de frio, ZARC), gerado a partir de dados diários.

`pip install -e .` · `python -m agromet build` (gera `site/`) · `python -m agromet update` (baixa boletins e gera)

O pacote Python continua se chamando `agromet`; o nome SINCA aparece na interface, nos relatórios e nos arquivos exportados.

## Publicar
1. Copie para `stations/pelotas/data/` o XLSX 1971–1997 e, para `assets/logos/`, os logos (`cepagri`, `unicamp`, `embrapa`). Os logos pertencem às instituições e não devem ser versionados em repositório público sem autorização.
2. Settings > Pages > Source: GitHub Actions.
3. Settings > Secrets and variables > Actions > Variables: `AGROMET_BASE_URL_PELOTAS`.

## Nova estação
Crie `stations/<id>/station.json` (copie o de Pelotas) e `data/diario.csv`.
Use `"source": {"type": "manual"}` se não houver boletim no mesmo layout; outro layout exige um novo extrator.

## Dados e licença
Antes de tornar o repositório público, defina a licença do código e confirme com Embrapa Clima Temperado/UFPel/INMET se os dados diários podem ser redistribuídos. Sem essa confirmação, versione apenas o código e o extrator.

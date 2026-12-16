# SINCA — Sistema Interestadual de Clima e Agrometeorologia

Pipeline em Python que transforma boletins e séries diárias de estações meteorológicas em um painel web estático de climatologia, extremos, ENSO e agrometeorologia.

**Painel:** https://clima.dynafield.com.br/

A primeira estação é a Agroclimatológica de Pelotas (RS), 31°52'S 52°21'W, 13,24 m, com temperatura desde 1971 e chuva desde 1998.

## Sumário

- [O que o sistema entrega](#o-que-o-sistema-entrega)
- [Arquitetura](#arquitetura)
- [Início rápido](#início-rápido)
- [Configuração de estações](#configuração-de-estações)
- [Ingestão e controle de qualidade](#ingestão-e-controle-de-qualidade)
- [Métodos](#métodos)
- [Automação e publicação](#automação-e-publicação)
- [Limitações conhecidas](#limitações-conhecidas)
- [Dados, logos e licença](#dados-logos-e-licença)

## O que o sistema entrega

| Aba | Conteúdo |
|---|---|
| Painel Climático | Séries mensais contra a normal, anomalias, climograma e tendências anuais |
| Sazonalidade | Climograma de referência, matrizes de anomalia ano × mês e distribuições mensais |
| Extremos | Índices ETCCDI, tendências e níveis de retorno |
| El Niño / La Niña | ONI, compostos por fase e estação do ano, correlação defasada e comparação de eventos |
| Agrometeorologia | SPI, SPEI, horas de frio, ZARC, graus-dia, ETo, balanço hídrico e geadas |
| Dados e qualidade | Completude, alertas de QC, teste de Pettitt, referências e localização |
| Exportar | Figuras em SVG e PNG (300/600 dpi), legendas em TXT, CSV, XLSX, LaTeX e relatório PDF |

A interface está disponível em português e inglês.

## Arquitetura

Não há servidor de aplicação nem banco de dados. O processamento ocorre no build e o resultado é um HTML com os dados e logos embutidos.

```mermaid
flowchart LR
    A[Boletins PDF] -->|extract.py| B[diario.csv<br>resumo.csv]
    C[NOAA ONI] --> D
    E[Série histórica XLSX] --> D
    B --> D[analysis.py]
    S[station.json] --> D
    D --> F[site/index.html]
    D --> G[site/serie_historica_ID.xlsx]
    T[template.html] --> F
```

```text
.
├── .github/workflows/     # testes, atualização e deploy
├── assets/logos/          # logos institucionais (ver seção de licença)
├── src/agromet/
│   ├── __main__.py        # CLI: build e update
│   ├── config.py          # descoberta e validação das estações
│   ├── extract.py         # download, leitura dos PDFs e QC
│   ├── analysis.py        # séries, índices e estatística
│   └── template.html      # interface, gráficos e exportações
├── stations/<id>/         # station.json e data/
├── site/                  # saída do build
└── tests/
```

O pacote Python se chama `agromet`. SINCA é o nome usado na interface e nos arquivos exportados.

A análise roda em Python (NumPy e pandas). Filtros, tendências e gráficos rodam no navegador. Plotly, Leaflet, jsPDF e as fontes vêm de CDNs, e o mapa usa OpenStreetMap, portanto o painel precisa de internet.

## Início rápido

A CI usa Python 3.12. Execute os comandos **na raiz do repositório**, pois os caminhos são relativos a ela.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e . pytest
pytest -q
python -m agromet build
python -m http.server -d site 8000    # http://localhost:8000
```

| Comando | Efeito |
|---|---|
| `python -m agromet build` | Gera `site/` a partir dos dados locais (baixa o ONI se o arquivo não existir) |
| `python -m agromet update` | Baixa boletins, atualiza os CSVs e o ONI e gera `site/` |

Para o `update`, defina a URL base dos boletins:

```bash
export AGROMET_BASE_URL_PELOTAS="https://..."
python -m agromet update
```

## Configuração de estações

Cada pasta em `stations/` com um `station.json` é descoberta automaticamente. Os caminhos de arquivo são relativos à pasta da estação.

```json
{
  "id": "pelotas",
  "nome": "Pelotas (RS)",
  "lat": -31.87,
  "lon": -52.36,
  "alt": 13.24,
  "diario": "data/diario.csv",
  "resumo": "data/resumo.csv",
  "oni": "data/oni.csv",
  "pre_xlsx": "data/dados_temperatura_Pelotas_1971_2025.xlsx",
  "temp_switch": "AAAA-MM-DD",
  "base_t": [1971, 2000],
  "base_p": [1998, 2020],
  "source": { "type": "embrapa_pdf", "url_env": "AGROMET_BASE_URL_PELOTAS" }
}
```

| Campo | Obrigatório | Descrição |
|---|---|---|
| `id` | sim | Deve ser igual ao nome da pasta |
| `nome`, `lat`, `lon` | sim | Identificação e posição; a latitude entra no cálculo da ETo |
| `diario` | sim | CSV diário |
| `resumo` | recomendado | Resumo mensal oficial e normais |
| `pre_xlsx` | não | Série histórica de temperatura (`year`, `month`, `day`, `tmax`, `tmin`) |
| `temp_switch` | não | Data até a qual a série histórica prevalece sobre a diária |
| `base_t`, `base_p` | não | Períodos-base dos percentis de temperatura e chuva |
| `source` | não | `embrapa_pdf` habilita o download; `manual` mantém os dados sob sua responsabilidade |

### Formato mínimo do CSV diário

| Coluna | Significado | Unidade |
|---|---|---|
| `date` | Data | `AAAA-MM-DD` |
| `pr` | Precipitação | mm |
| `tm` | Temperatura máxima | °C |
| `tmin` | Temperatura mínima | °C |
| `ta` | Temperatura média (opcional) | °C |
| `ur` | Umidade relativa (opcional) | % |
| `rs` | Radiação solar (opcional) | cal cm⁻² d⁻¹ |

Um boletim com outro layout exige um novo extrator.

## Ingestão e controle de qualidade

O extrator lê as tabelas diárias e o resumo mensal de cada PDF. A atualização reprocessa desde seis meses antes do último dado, para incorporar revisões.

- Valores fora de limites físicos são descartados, e o extrator registra alertas.
- Na análise, máximas e mínimas invertidas são trocadas; uma média ausente ou incoerente é recalculada como `(TX + TN) / 2`.
- Os totais e médias diários são confrontados com o resumo oficial. As divergências aparecem na aba de qualidade.
- Quando existe valor oficial no resumo, ele prevalece na série mensal.
- Meses e anos exigem em geral ao menos 80% de dias válidos.

Para auditar os dados sem baixar nada:

```bash
cd stations/pelotas && python -m agromet.extract --audit
```

## Métodos

| Produto | Implementação |
|---|---|
| Percentis de temperatura | Janela de ±2 dias, base 1971–2000, sem *bootstrap* in-base |
| Percentis de chuva | P95 e P99 dos dias com chuva ≥ 1 mm, base 1998–2020 |
| Tendências | Declividade de Sen e Mann-Kendall, com ajuste aproximado para autocorrelação de lag 1 |
| Níveis de retorno | Gumbel por momentos, máximos anuais de Rx1day e Rx5day, IC 95% com 500 reamostragens |
| Homogeneidade | Teste de Pettitt nas médias anuais de TX e TN |
| SPI e SPEI | Percentil empírico (Gringorten) por mês do calendário, escalas de 1, 3, 6 e 12 meses |
| ETo | Hargreaves-Samani, pois a série não fornece vento diário |
| Graus-dia | Temperaturas-base de 5, 10 e 15 °C |
| Horas de frio | Damário et al. (1998) e Monteiro & Farias (2013), a partir de T5 e T12 |
| Classes de frio | < 75, 75–200, 200–450 e ≥ 450 HF, sobre Monteiro & Farias |
| ENSO | ONI (NOAA), com limiares de ±0,5 °C |

T5 é a média das mínimas de maio a setembro, e T12, a média anual das mínimas.

## Automação e publicação

| Gatilho | Testes | Atualiza dados | Publica |
|---|---|---|---|
| Pull request | sim | não | não |
| Push em `main` | sim | não | sim |
| Agendado (dias 5, 15 e 25, 09:00 UTC) | sim | sim | sim |
| Manual (`workflow_dispatch`) | sim | sim | se executado em `main` |

Nas execuções agendadas e manuais, as mudanças em `stations/` são versionadas pelo bot.

Configuração inicial:

1. Em **Settings → Pages → Source**, selecione **GitHub Actions**.
2. Em **Settings → Secrets and variables → Actions → Variables**, crie `AGROMET_BASE_URL_PELOTAS`.
3. Disponibilize em `assets/logos/` os arquivos `logo_cepagri.png`, `logo_unicamp.png` e `logo_embrapa.png`.

### Diagnóstico

| Sintoma | Verificação |
|---|---|
| Dados param em um mês antigo | Procure `indisponível`, `erro` ou `extração vazia` no log do `update` |
| Logos ausentes no site | Confirme que os arquivos existem no ambiente que executa o build |
| `arquivos ausentes` | Revise os caminhos no `station.json` |

Um boletim indisponível **não** faz o workflow falhar.

## Limitações conhecidas

- A série histórica de temperatura vem de outra estação (2 m) e é concatenada **sem homogeneização**. Interprete tendências de longo prazo com cautela.
- A chuva começa em 1998, e a base ETCCDI 1961–1990 não está disponível.
- O SPI e o SPEI usam distribuição empírica, não os ajustes gama e log-logístico. Não são diretamente comparáveis com produtos que usam esses ajustes.
- O ajuste de autocorrelação é uma aproximação, não o método de Hamed-Rao.
- O suporte a várias estações é parcial: textos, anos de referência e eventos ENSO no template ainda são específicos de Pelotas.

## Dados, logos e licença

**Fontes:** Estação Agroclimatológica de Pelotas (Embrapa Clima Temperado/UFPel/INMET) e NOAA (ONI).

**Autor:** André L. Bandeli Jr.

A licença do código ainda não foi definida. A redistribuição dos dados está sujeita às condições das instituições de origem.

Os logotipos pertencem às respectivas instituições, identificam a origem e não implicam endosso. Versioná-los em repositório público requer autorização.
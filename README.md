# ✈️ Radar de Passagens

Você diz no Telegram para onde quer viajar e quanto aceita pagar. O radar vigia sites
confiáveis de promoção e o Google Flights e te avisa, no Telegram e no WhatsApp, assim que
aparece uma passagem dentro do seu orçamento.

```text
você:   /quero Lisboa 3500
radar:  Anotado: Lisboa até R$ 3.500. Vou conferir as promoções agora.
radar:  ✈️ Lisboa por R$ 3.067 (seu limite: R$ 3.500)
        Europa! Voos para Lisboa e Madri a partir de R$ 3.067 ida e volta
        Fonte: Melhores Destinos  https://www.melhoresdestinos.com.br/promocao/...
```

> Trabalho final da disciplina **Automação e Programabilidade em Redes**
> (UniSenac Pelotas, Prof. Me. Wagner Loch). Autores: Natã Hobus Kuhn e Rafael Devantier Neuenfeldt.

---

## 1. Sobre o projeto e problema resolvido

Passagem barata dura pouco: as promoções boas costumam acabar em horas. Para pegar uma, é
preciso abrir todo dia vários sites, procurar o destino que interessa no meio de dezenas de
ofertas e comparar o preço com o que se pode pagar. Na prática, ninguém faz isso com
constância, e a promoção passa.

O Radar faz essa vigilância sozinho e só incomoda quando vale a pena:

- **Lista de desejos pelo celular:** cada destino tem um preço máximo, definido por comando
  no Telegram, sem editar arquivo nenhum.
- **Fontes confiáveis:** só sites jornalísticos de promoção, que verificam as ofertas e não
  vendem passagem, mais o Google Flights para conferir o preço real da rota.
- **Aviso único:** a mesma promoção nunca é avisada duas vezes. Um preço novo e menor gera
  um novo aviso.

**Ganho prático:** zero minutos por dia procurando promoção, e o aviso chega a tempo de comprar.

## 2. Arquitetura e fluxo de funcionamento

```mermaid
flowchart LR
    U(["📱 Você no Telegram<br/>/quero Lisboa 3500"]) -->|getUpdates a cada 5 s| T
    A["⏰ schedule<br/>RSS a cada 60 min<br/>Google Flights 1x/dia"] --> B
    T["bot_telegram.py<br/>interpreta o comando"] --> D[("dados/desejos.json")]
    D --> B["radar.py<br/>orquestra"]
    B --> F1["fontes.py<br/>RSS (XML) dos sites<br/>de promoção"]
    B --> F2["fontes.py<br/>SerpApi (JSON)<br/>Google Flights"]
    F1 --> C{"desejos.py<br/>destino bate?<br/>preço ≤ limite?<br/>já avisado?"}
    F2 --> C
    C -- sim --> S1["📣 Telegram<br/>sendMessage"]
    C -- sim --> S2["💬 WhatsApp<br/>CallMeBot"]
    C -- sim --> S3["🗂️ saida/alertas.csv"]
    C -- não --> N["sem aviso"]
```

O desenho segue a estrutura de toda automação vista na disciplina:
**gatilho → busca → decide → age**.

| Etapa | O que acontece | Onde está |
|---|---|---|
| **Gatilho** | O `schedule` lê os comandos do bot a cada 5 s, os sites de promoção a cada 60 min e o Google Flights uma vez por dia. O comando `/buscar` dispara tudo na hora. | `radar.py`, `config.yaml` |
| **Entrada** | `/quero Lisboa 3500` vira `{"destino": "lisboa", "preco_max": 3500, "iata": "LIS"}` em `dados/desejos.json`. O código do aeroporto vem de `dados/destinos.yaml`. | `bot_telegram.py`, `desejos.py` |
| **Busca 1: RSS (XML)** | Baixa o feed de cada site e transforma cada `<item>` em `{titulo, link, id, publicado}`. Itens incompletos são descartados. | `fontes.py` |
| **Busca 2: Google Flights (JSON)** | Consulta a rota origem → destino para daqui a 45 dias, com volta 7 dias depois, e extrai o menor preço, a companhia, as escalas e se o preço está abaixo do normal. | `fontes.py` |
| **Decisão** | Um apelido do destino aparece no título como palavra inteira ("lima" não casa com "climatizado")? Há preço no título? O menor preço cabe no orçamento? A chave da promoção já está em `estado.json`? | `desejos.py`, `radar.py` |
| **Ação** | Mensagem em HTML no Telegram, a mesma convertida para a formatação do WhatsApp, e uma linha em `saida/alertas.csv`. | `radar.py`, `whatsapp.py` |

**Por que módulos separados:** só o `rede.py` sabe o que é HTTP, timeout e nova tentativa.
`desejos.py` só fala de destinos e preços. O `radar.py` só orquestra. Se uma API mudar,
há um lugar só para mexer.

## 3. Tecnologias e APIs utilizadas

| Tecnologia | Uso no projeto |
|---|---|
| **Python 3.11+** | Motor da automação |
| `requests` | Todas as chamadas HTTP, com `Session`, `timeout=(5, 30)` e `User-Agent` próprio |
| `schedule` | Agendamento das três rotinas |
| `defusedxml` | Leitura segura do RSS: o XML vem de terceiros |
| `PyYAML` (`safe_load`) | Configuração (`config.yaml`) e destinos conhecidos (`destinos.yaml`) |
| `json`, `csv` (biblioteca padrão) | Lista de desejos, estado entre execuções e histórico de alertas |
| `python-dotenv` | Credenciais carregadas do `.env` |
| `pytest` | 37 testes com servidores HTTP falsos, sem depender da internet |

| Serviço | Protocolo e formato | Autenticação |
|---|---|---|
| **Telegram Bot API** (`getUpdates`, `sendMessage`) | HTTPS + JSON | Token do bot (no caminho da URL) |
| **SerpApi, Google Flights** | HTTPS + JSON | API Key (`api_key`) |
| **Melhores Destinos** e **Passageiro de Primeira** | HTTPS + RSS (XML) | Pública |
| **CallMeBot** (WhatsApp, uso pessoal) | HTTPS | API Key (`apikey`) |

**Segurança das credenciais**

- Nenhum token aparece no código: tudo vem do `.env`, que está no `.gitignore`.
  O `.env.example` documenta as variáveis com valores falsos.
- O programa para na primeira linha (`sys.exit(1)`) se faltar o token do Telegram, dizendo
  qual variável falta, em vez de falhar no meio do caminho.
- Os logs mostram só as pontas dos segredos (`1234...fGHI`) e **nunca imprimem URLs**,
  porque as do Telegram e do WhatsApp carregam a chave dentro delas. O log do `urllib3`
  também foi silenciado pelo mesmo motivo.
- O bot só obedece ao `TELEGRAM_CHAT_ID` do dono. Mensagens de outras pessoas são ignoradas
  e registradas no log.
- `dados/desejos.json` e `dados/estado.json` também ficam fora do Git: são dados pessoais.

**Tratamento de erros e resiliência** (`rede.py`)

- Toda requisição tem tempo limite: 5 s para conectar e 30 s para responder.
- Faz nova tentativa, com espera de 1, 2 e 4 s (recuo exponencial), **só** quando faz
  sentido: timeout, falha de conexão ou erro 5xx.
- Diante de 4xx não repete, porque o pedido está errado. Para 401 e 403, a mensagem manda
  conferir o `.env`. Para 429, a mensagem diz que o limite foi atingido.
- Falhas viram `None`: um site fora do ar não impede a leitura dos outros, e um XML ou JSON
  inválido é registrado e ignorado.
- `desejos.json` corrompido é renomeado para `.corrompido.json`, e o radar segue com a
  lista vazia em vez de quebrar.
- O limite diário de consultas à SerpApi (`max_consultas_por_dia`) protege a cota
  gratuita de 250 buscas por mês.

## 4. Pré-requisitos e como executar

**Você vai precisar de:**

1. **Python 3.11 ou mais novo.**
2. **Um bot do Telegram:** no Telegram, fale com o **@BotFather**, mande `/newbot`, escolha
   um nome e copie o token.
3. *(Opcional)* **Uma chave da SerpApi:** crie a conta grátis em serpapi.com e copie a chave
   em *Manage API Key*. Sem ela, o radar usa só os sites de promoção.
4. *(Opcional)* **WhatsApp:** salve o número do CallMeBot (**+34 684 783 708**, confira no site callmebot.com se mudou) nos
   contatos e mande para ele, pelo WhatsApp, a frase `I allow callmebot to send me messages`.
   Ele responde com a sua apikey.

**Instalação**

```bash
git clone https://github.com/natahobus/Radar-Passagens.git
cd Radar-Passagens

python -m venv .venv
# Windows: .venv\Scripts\activate    |    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        # no Windows: copy .env.example .env
# edite o .env e cole o TELEGRAM_BOT_TOKEN (e as chaves opcionais)
```

No Windows, o `instalar.bat` faz os três últimos passos.

**Primeira execução (descobrir o seu chat)**

```bash
python radar.py
```

Mande `/start` para o seu bot no Telegram. O terminal mostra
`coloque TELEGRAM_CHAT_ID=123456789 no .env`. Coloque esse número no `.env` e rode de novo.

**Uso**

| Comando no Telegram | O que faz |
|---|---|
| `/quero Lisboa 3500` | Adiciona ou atualiza um destino e já procura promoções |
| `/quero Rio de Janeiro até R$ 1.200` | Também funciona assim |
| `/lista` | Mostra os seus destinos |
| `/remover Lisboa` | Tira da lista |
| `/buscar` | Procura agora, sem esperar o horário |

**Outras formas de rodar**

```bash
python radar.py --uma-vez     # uma busca completa e sai (para cron ou Agendador de Tarefas)
python radar.py --debug       # mostra as tentativas e os detalhes
python -m pytest -v           # roda os 37 testes
```

**Personalizar sem mexer no código**

- **`config.yaml`:** aeroporto de origem, sites de promoção, horários e regras do Google Flights.
- **`dados/destinos.yaml`:** para acrescentar um destino, copie um bloco com o código IATA e
  os apelidos.

## 5. Demonstração (resultados)

**Comando e alerta no Telegram:** o `/quero Cancún` com um preço máximo é anotado e, na mesma hora, o radar
encontra uma promoção dentro do limite e manda o link da matéria.

![Comando /quero e alerta no Telegram](docs/telegram.png)

**O radar rodando no terminal:** cada rodada mostra quantos itens leu em cada site, as novas
tentativas quando o Telegram demora e os avisos enviados. Tokens aparecem mascarados.

![Log do radar no terminal](docs/terminal.png)

**Testes automatizados:** 37 testes com `pytest`, usando servidores HTTP falsos (sem internet
e sem chaves reais).

![Testes passando](docs/testes.png)

Cada alerta também vira uma linha em `saida/alertas.csv` (separado por `;`), por exemplo:

```
momento;fonte;destino;preco;link
2026-11-30T22:11:59;Melhores Destinos;cancun;2348.0;https://www.melhoresdestinos.com.br/...
```

Roteiro da demonstração ao vivo (2 minutos):

1. Mostrar o radar ligado no terminal.
2. No celular, mandar `/quero` com um destino que esteja em promoção no dia (confira antes
   no site do Melhores Destinos).
3. O alerta chega no Telegram (e no WhatsApp, se configurado). Mostrar a linha nova em `saida/alertas.csv`.
4. Mandar `/quero` de novo com um preço menor que o da promoção e mostrar que **não** avisa.

## 6. Melhorias futuras (roadmap)

1. **Flexibilidade de datas:** pesquisar várias datas de ida e avisar o dia mais barato do
   mês, além de origem por desejo (ex.: sair de Porto Alegre ou de Florianópolis).
2. **Histórico de preços:** guardar cada preço consultado em SQLite e mandar um gráfico
   semanal de como a rota está evoluindo.
3. **Orquestração no n8n:** expor os alertas como webhook para um fluxo n8n distribuir em
   outros canais (e-mail, Discord), e rodar o radar em contêiner Docker num servidor
   sempre ligado.

## Estrutura do repositório

```text
radar-passagens/
├── radar.py              # orquestra: agenda as rotinas, decide e avisa
├── rede.py               # o único que fala HTTP: timeout, User-Agent, novas tentativas
├── fontes.py             # RSS dos sites de promoção (XML) e Google Flights (JSON)
├── desejos.py            # lista de desejos, preços e a regra de combinação
├── bot_telegram.py       # comandos do bot e envio de mensagens
├── whatsapp.py           # envio pelo CallMeBot
├── config.yaml           # origem, fontes e horários
├── dados/destinos.yaml   # destinos conhecidos: código IATA e apelidos
├── tests/test_radar.py   # 37 testes com servidores falsos
├── requirements.txt      # dependências com versão fixa
├── .env.example          # variáveis necessárias, sem valores reais
├── .gitignore            # impede que .env e dados pessoais subam para o Git
└── *.bat                 # atalhos para Windows
```

"""Módulo de fontes: de onde vêm as promoções.

1. Feeds RSS (XML) de sites jornalísticos de promoção, que verificam as ofertas.
2. Google Flights, pela SerpApi (JSON), para conferir o preço de uma rota.

Cada função devolve dicionários e listas simples, ou None se a fonte falhar.
"""
import logging
from datetime import date, timedelta
from email.utils import parsedate_to_datetime

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError

from rede import requisitar

URL_SERPAPI = "https://serpapi.com/search.json"

log = logging.getLogger("radar.fontes")


# ---------------------------------------------------------------------------
# RSS (XML)
# ---------------------------------------------------------------------------

def texto_do(item, tag):
    """.find pode devolver None: tratamos aqui para não quebrar mais adiante."""
    elemento = item.find(tag)
    return elemento.text.strip() if elemento is not None and elemento.text else ""


def interpretar_feed(xml_bytes, nome_fonte):
    """Transforma o XML de um feed RSS em uma lista de promoções.

    Usa defusedxml porque o XML vem de terceiros: a biblioteca padrão aceita
    construções que podem travar ou expor a máquina.
    """
    raiz = ElementTree.fromstring(xml_bytes)
    promocoes = []
    for item in raiz.iter("item"):
        titulo = texto_do(item, "title")
        link = texto_do(item, "link")
        if not titulo or not link:
            continue  # item incompleto: ignora e segue
        data_texto = texto_do(item, "pubDate")
        try:
            publicado = parsedate_to_datetime(data_texto).isoformat() if data_texto else None
        except (TypeError, ValueError):
            publicado = None
        promocoes.append({
            "id": texto_do(item, "guid") or link,   # identificador único da promoção
            "titulo": titulo,
            "link": link,
            "publicado": publicado,
            "fonte": nome_fonte,
        })
    return promocoes


def ler_feed(sessao, fonte):
    """Baixa e interpreta um feed. Devolve a lista de promoções ou None."""
    resposta = requisitar(sessao, "GET", fonte["url"], f"RSS {fonte['nome']}")
    if resposta is None:
        return None
    try:
        return interpretar_feed(resposta.content, fonte["nome"])
    except (ParseError, DefusedXmlException):
        log.error("RSS %s: a resposta não era um XML válido.", fonte["nome"])
        return None


# ---------------------------------------------------------------------------
# Google Flights pela SerpApi (JSON)
# ---------------------------------------------------------------------------

def datas_da_viagem(dias_ate_ida, dias_de_viagem, hoje=None):
    hoje = hoje or date.today()
    ida = hoje + timedelta(days=dias_ate_ida)
    volta = ida + timedelta(days=dias_de_viagem)
    return ida.isoformat(), volta.isoformat()


def resumir_voos(dados):
    """Extrai do JSON da SerpApi só o que interessa: o menor preço e de qual voo.

    Prefere o `lowest_price` do price_insights; se não vier, calcula o menor
    entre best_flights e other_flights.
    """
    opcoes = (dados.get("best_flights") or []) + (dados.get("other_flights") or [])
    com_preco = [o for o in opcoes if isinstance(o.get("price"), (int, float))]
    if not com_preco:
        return None

    mais_barata = min(com_preco, key=lambda o: o["price"])
    trechos = mais_barata.get("flights") or [{}]
    insights = dados.get("price_insights") or {}
    return {
        "preco": insights.get("lowest_price", mais_barata["price"]),
        "companhia": trechos[0].get("airline", "?"),
        "escalas": len(trechos) - 1,
        "nivel": insights.get("price_level"),           # low, typical ou high
        "faixa_tipica": insights.get("typical_price_range"),
        "link": (dados.get("search_metadata") or {}).get("google_flights_url"),
    }


def buscar_voo(sessao, chave_api, origem, destino_iata, ida, volta):
    """Consulta o menor preço de ida e volta no Google Flights. Devolve dict ou None."""
    parametros = {
        "engine": "google_flights",
        "departure_id": origem,
        "arrival_id": destino_iata,
        "outbound_date": ida,
        "return_date": volta,
        "type": 1,            # ida e volta
        "currency": "BRL",
        "hl": "pt-br",
        "gl": "br",
        "api_key": chave_api,  # vai como parâmetro, como a SerpApi exige
    }
    descricao = f"Google Flights {origem}->{destino_iata}"
    resposta = requisitar(sessao, "GET", URL_SERPAPI, descricao, params=parametros)
    if resposta is None:
        return None
    try:
        dados = resposta.json()
    except ValueError:
        log.error("%s: a resposta não era JSON.", descricao)
        return None
    if dados.get("error"):
        log.warning("%s: a SerpApi respondeu: %s", descricao, dados["error"])
        return None
    return resumir_voos(dados)

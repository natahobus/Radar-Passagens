"""Testes do Radar de Passagens. Rodam sem internet: um servidor HTTP local
faz o papel do Telegram, do site de promoções, da SerpApi e do WhatsApp."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bot_telegram  # noqa: E402
import desejos as dsj  # noqa: E402
import fontes  # noqa: E402
import radar  # noqa: E402
import rede  # noqa: E402
import whatsapp  # noqa: E402

FEED = """<?xml version="1.0"?><rss version="2.0"><channel><title>Promos</title>
<item><title>Europa! Voos para Lisboa e Madri a partir de R$ 3.067 ida e volta</title>
<link>https://exemplo.br/lisboa</link><guid>p1</guid>
<pubDate>Thu, 26 Nov 2026 22:33:23 +0000</pubDate></item>
<item><title>Executiva para Lisboa a partir de R$ 10.070</title>
<link>https://exemplo.br/lisboa-exec</link><guid>p2</guid></item>
<item><title>Sem link: deve ser ignorado R$ 100</title></item>
<item><title>Hotel climatizado com 70% OFF por R$ 200</title><link>https://exemplo.br/h</link></item>
</channel></rss>"""

VOOS = {"best_flights": [{"price": 2890, "flights": [{"airline": "TAP"}, {"airline": "TAP"}]}],
        "other_flights": [{"price": 3100, "flights": [{"airline": "Latam"}]}],
        "price_insights": {"lowest_price": 2890, "price_level": "low"},
        "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights?x"}}


class Estado:
    enviados = []       # mensagens que o "Telegram" recebeu
    whatsapp = []       # mensagens que o "WhatsApp" recebeu
    updates = []        # comandos que o "Telegram" vai entregar
    falhas_500 = 0      # quantas vezes /instavel responde 500 antes de dar certo


class Falso(BaseHTTPRequestHandler):
    def responder(self, codigo, corpo, tipo="application/json"):
        dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.end_headers()
        self.wfile.write(dados)

    def do_GET(self):
        rota = urlparse(self.path)
        if rota.path == "/feed":
            return self.responder(200, FEED.encode(), "application/rss+xml")
        if rota.path == "/serpapi":
            return self.responder(200, VOOS)
        if rota.path == "/whatsapp":
            Estado.whatsapp.append(parse_qs(rota.query)["text"][0])
            return self.responder(200, b"Message queued", "text/plain")
        if rota.path.endswith("/getUpdates"):
            entrega, Estado.updates = Estado.updates, []
            return self.responder(200, {"ok": True, "result": entrega})
        if rota.path == "/instavel":
            if Estado.falhas_500 > 0:
                Estado.falhas_500 -= 1
                return self.responder(500, {})
            return self.responder(200, {"ok": True})
        return self.responder(404, {})

    def do_POST(self):
        tamanho = int(self.headers["Content-Length"])
        corpo = json.loads(self.rfile.read(tamanho))
        if self.path.endswith("/sendMessage"):
            Estado.enviados.append(corpo["text"])
            return self.responder(200, {"ok": True})
        return self.responder(404, {})

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def servidor():
    srv = HTTPServer(("127.0.0.1", 0), Falso)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(autouse=True)
def isolar(tmp_path, monkeypatch, servidor):
    """Cada teste usa arquivos temporários e aponta os módulos para o servidor falso."""
    monkeypatch.setattr(dsj, "ARQUIVO_DESEJOS", tmp_path / "desejos.json")
    monkeypatch.setattr(radar, "ARQUIVO_ESTADO", tmp_path / "estado.json")
    monkeypatch.setattr(radar, "ARQUIVO_ALERTAS", tmp_path / "alertas.csv")
    monkeypatch.setattr(bot_telegram, "URL_BASE", servidor + "/bot{token}/{metodo}")
    monkeypatch.setattr(fontes, "URL_SERPAPI", servidor + "/serpapi")
    monkeypatch.setattr(whatsapp, "URL_CALLMEBOT", servidor + "/whatsapp")
    monkeypatch.setattr(rede.time, "sleep", lambda s: None)   # não espera o recuo
    Estado.enviados, Estado.whatsapp, Estado.updates = [], [], []


# ---------------------------------------------------------------- desejos

def test_normalizar_tira_acento_e_maiuscula():
    assert dsj.normalizar("  São  PAULO ") == "sao paulo"


@pytest.mark.parametrize("texto, esperado", [
    ("a partir de R$ 3.067 ida e volta", [3067.0]),
    ("de R$ 10.070 por R$ 9.990,50", [10070.0, 9990.5]),
    ("dólar R$ 0,40 mais barato", [0.4]),
    ("sem preço", []),
])
def test_extrair_precos(texto, esperado):
    assert dsj.extrair_precos(texto) == esperado


def test_formatar_reais():
    assert dsj.formatar_reais(3067) == "3.067"
    assert dsj.formatar_reais(9990.5) == "9.990,50"


def test_combinar_respeita_orcamento_e_palavra_inteira():
    destinos = dsj.carregar_destinos()
    desejos = [{"destino": "lisboa", "preco_max": 3500, "iata": "LIS"},
               {"destino": "lima", "preco_max": 9999, "iata": "LIM"}]
    barata = {"titulo": "Voos para Lisboa a partir de R$ 3.067"}
    cara = {"titulo": "Executiva para Lisboa a partir de R$ 10.070"}
    hotel = {"titulo": "Hotel climatizado por R$ 200"}   # "lima" dentro de outra palavra
    assert [d["destino"] for d in dsj.combinar(barata, desejos, destinos)] == ["lisboa"]
    assert dsj.combinar(cara, desejos, destinos) == []
    assert dsj.combinar(hotel, desejos, destinos) == []


def test_apelido_do_pais_tambem_combina():
    destinos = dsj.carregar_destinos()
    desejos = [{"destino": "lisboa", "preco_max": 4000, "iata": "LIS"}]
    promo = {"titulo": "Passagens para Portugal a partir de R$ 3.200"}
    assert dsj.combinar(promo, desejos, destinos)[0]["preco_encontrado"] == 3200


def test_adicionar_atualiza_e_remover():
    destinos = dsj.carregar_destinos()
    lista, _ = dsj.adicionar_desejo([], "Lisboa", 3500, destinos)
    lista, _ = dsj.adicionar_desejo(lista, "lisboa", 3000, destinos)
    assert lista == [{**lista[0], "destino": "lisboa", "preco_max": 3000, "iata": "LIS"}]
    lista, msg = dsj.remover_desejo(lista, "Lisboa")
    assert lista == [] and "Removido" in msg


def test_destino_desconhecido_avisa_que_nao_consulta_voos():
    _, msg = dsj.adicionar_desejo([], "Pelotas", 500, dsj.carregar_destinos())
    assert "Google Flights" in msg


# ---------------------------------------------------------------- telegram

@pytest.mark.parametrize("texto, comando, argumentos", [
    ("/quero Lisboa 3500", "quero", {"destino": "Lisboa", "preco": 3500.0}),
    ("/quero Rio de Janeiro até R$ 1.200", "quero", {"destino": "Rio de Janeiro", "preco": 1200.0}),
    ("/remover Lisboa", "remover", {"destino": "Lisboa"}),
    ("/lista", "lista", {}),
    ("oi", "desconhecido", {}),
])
def test_interpretar(texto, comando, argumentos):
    assert bot_telegram.interpretar(texto) == (comando, argumentos)


def test_quero_sem_preco_explica_o_formato():
    comando, argumentos = bot_telegram.interpretar("/quero Lisboa")
    assert comando == "erro" and "Formato" in argumentos["mensagem"]


def test_whatsapp_troca_html_por_marcacao_do_whatsapp():
    assert whatsapp.html_para_whatsapp("<b>Lisboa</b> &amp; Porto") == "*Lisboa* & Porto"


# ---------------------------------------------------------------- fontes

def test_feed_ignora_item_incompleto():
    promos = fontes.interpretar_feed(FEED.encode(), "Teste")
    assert [p["id"] for p in promos] == ["p1", "p2", "https://exemplo.br/h"]
    assert promos[0]["publicado"].startswith("2026-11-26")


def test_resumir_voos_pega_o_menor_preco():
    resumo = fontes.resumir_voos(VOOS)
    assert resumo["preco"] == 2890 and resumo["companhia"] == "TAP" and resumo["escalas"] == 1


def test_resumir_voos_sem_resultado():
    assert fontes.resumir_voos({"best_flights": []}) is None


# ---------------------------------------------------------------- rede

def test_repete_em_erro_500_e_depois_funciona(servidor):
    Estado.falhas_500 = 2
    resposta = rede.requisitar(rede.criar_sessao(), "GET", servidor + "/instavel", "teste")
    assert resposta is not None and resposta.status_code == 200


def test_nao_repete_em_404(servidor):
    assert rede.requisitar(rede.criar_sessao(), "GET", servidor + "/nao-existe", "teste") is None


def test_desiste_quando_o_servidor_nao_existe():
    assert rede.requisitar(rede.criar_sessao(), "GET", "http://127.0.0.1:1/", "teste") is None


def test_mascarar():
    assert rede.mascarar("123456789:ABCdefGHI") == "1234...fGHI"
    assert rede.mascarar("abc") == "***"


# ---------------------------------------------------------------- de ponta a ponta

def criar_radar(servidor, com_whatsapp=True):
    config = radar.ler_config()
    config["fontes_rss"] = [{"nome": "Site Teste", "url": servidor + "/feed"}]
    credenciais = {"token": "TOKEN-FALSO", "chat_id": "42", "serpapi": "CHAVE-FALSA",
                   "whatsapp_telefone": "+5553999999999" if com_whatsapp else None,
                   "whatsapp_apikey": "123456" if com_whatsapp else None}
    return radar.Radar(config, credenciais)


def test_comando_quero_dispara_alerta_uma_vez_so(servidor):
    r = criar_radar(servidor)
    Estado.updates = [{"update_id": 7, "message": {"chat": {"id": 42},
                                                    "text": "/quero Lisboa 3500"}}]
    r.verificar_telegram()

    assert "Anotado" in Estado.enviados[0]
    alertas = [m for m in Estado.enviados if m.startswith("✈️")]
    assert len(alertas) == 1 and "3.067" in alertas[0]
    assert len(Estado.whatsapp) == 1 and "*lisboa*" in Estado.whatsapp[0].lower()
    assert r.estado["offset"] == 8

    r.verificar_promocoes()                   # mesma promoção: não avisa de novo
    assert len([m for m in Estado.enviados if m.startswith("✈️")]) == 1


def test_mensagem_de_estranho_e_ignorada(servidor):
    r = criar_radar(servidor)
    Estado.updates = [{"update_id": 1, "message": {"chat": {"id": 666}, "text": "/lista"}}]
    r.verificar_telegram()
    assert Estado.enviados == []


def test_google_flights_avisa_quando_cabe_no_orcamento(servidor):
    r = criar_radar(servidor, com_whatsapp=False)
    dsj.salvar_desejos([{"destino": "lisboa", "preco_max": 3000, "iata": "LIS"}])
    assert r.verificar_voos() == 1
    assert "2.890" in Estado.enviados[0] and "abaixo do normal" in Estado.enviados[0]
    assert r.verificar_voos() == 0            # mesmo preço no mesmo dia: não repete


def test_limite_diario_de_consultas(servidor):
    r = criar_radar(servidor, com_whatsapp=False)
    r.config["google_flights"]["max_consultas_por_dia"] = 1
    dsj.salvar_desejos([{"destino": "lisboa", "preco_max": 100, "iata": "LIS"},
                        {"destino": "madri", "preco_max": 100, "iata": "MAD"}])
    r.verificar_voos()
    assert sum(r.estado["consultas_voos"].values()) == 1


# ---------------------------------------------------------------- .env

@pytest.mark.parametrize("valor, esperado", [
    ("123:abc", "123:abc"),
    ("  '123:abc'  ", "123:abc"),
    ("coloque-a-chave-aqui", None),
    ("+5553900000000", None),
    ("", None),
])
def test_ler_variavel_ignora_valores_de_exemplo(monkeypatch, valor, esperado):
    monkeypatch.setenv("VARIAVEL_TESTE", valor)
    assert radar.ler_variavel("VARIAVEL_TESTE") == esperado


@pytest.mark.parametrize("token, valido", [
    ("1234567890:ABCdefGhIJKlmNoPQRsTUVwxyZ123456789", True),
    ("API: 1234567890:ABCdefGhIJKlmNoPQRsTUVwxyZ123456789", False),
    ("1234567890", False),
])
def test_formato_do_token(token, valido):
    assert bool(radar.PADRAO_TOKEN.match(token)) == valido


def test_quero_sem_promocao_responde_que_vai_vigiar(servidor):
    r = criar_radar(servidor, com_whatsapp=False)
    Estado.updates = [{"update_id": 1, "message": {"chat": {"id": 42},
                                                    "text": "/quero Tóquio 500"}}]
    r.verificar_telegram()
    assert "Fico de olho" in Estado.enviados[-1]

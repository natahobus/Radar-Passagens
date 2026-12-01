"""Módulo do Telegram: receber comandos e mandar mensagens.

Usa a Bot API por long polling (getUpdates). A autenticação é o token do bot,
que vai no caminho da URL; por isso essa URL nunca é impressa em log.
"""
import logging
import re

from rede import requisitar

URL_BASE = "https://api.telegram.org/bot{token}/{metodo}"

log = logging.getLogger("radar.telegram")

AJUDA = (
    "<b>Radar de Passagens</b> ✈️\n"
    "Eu procuro promoções em sites confiáveis e te aviso quando aparece "
    "uma para onde você quer ir, dentro do seu orçamento.\n\n"
    "/quero <i>destino</i> <i>preço</i>: ex. <code>/quero Lisboa 3500</code>\n"
    "/lista: seus destinos\n"
    "/remover <i>destino</i>: tira da lista\n"
    "/buscar: procura agora, sem esperar o horário"
)


def url(token, metodo):
    return URL_BASE.format(token=token, metodo=metodo)


def enviar(sessao, token, chat_id, texto):
    """Manda uma mensagem formatada em HTML. Devolve True se deu certo."""
    corpo = {"chat_id": chat_id, "text": texto, "parse_mode": "HTML",
             "disable_web_page_preview": True}
    resposta = requisitar(sessao, "POST", url(token, "sendMessage"), "Telegram sendMessage",
                          json=corpo)
    if resposta is None:
        return False
    if not resposta.json().get("ok"):
        log.error("Telegram recusou a mensagem: %s", resposta.json().get("description"))
        return False
    return True


def buscar_atualizacoes(sessao, token, offset):
    """Pega as mensagens novas. O offset diz ao Telegram o que já foi lido."""
    resposta = requisitar(sessao, "GET", url(token, "getUpdates"), "Telegram getUpdates",
                          params={"offset": offset, "timeout": 0,
                                  "allowed_updates": '["message"]'})
    if resposta is None:
        return []
    return resposta.json().get("result", [])


PADRAO_QUERO = re.compile(r"^/quero(?:@\w+)?\s+(.+?)\s+(?:ate\s+|até\s+)?(?:r\$\s*)?([\d.,]+)\s*$",
                          re.IGNORECASE)


def interpretar(texto):
    """Transforma o texto da mensagem em (comando, argumentos).

    '/quero Rio de Janeiro até R$ 1.200' vira ('quero', {'destino': 'Rio de Janeiro', 'preco': 1200.0})
    """
    texto = (texto or "").strip()
    if not texto.startswith("/"):
        return "desconhecido", {}
    comando = texto.split()[0][1:].split("@")[0].lower()

    if comando == "quero":
        achou = PADRAO_QUERO.match(texto)
        if not achou:
            return "erro", {"mensagem": "Formato: /quero destino preço\nEx.: /quero Lisboa 3500"}
        destino, preco = achou.groups()
        preco = preco.replace(".", "").replace(",", ".")
        try:
            return "quero", {"destino": destino.strip(), "preco": float(preco)}
        except ValueError:
            return "erro", {"mensagem": "Não entendi o preço. Ex.: /quero Lisboa 3500"}

    if comando == "remover":
        destino = texto.split(maxsplit=1)[1] if len(texto.split()) > 1 else ""
        if not destino:
            return "erro", {"mensagem": "Formato: /remover destino"}
        return "remover", {"destino": destino}

    if comando in ("lista", "buscar", "start", "ajuda", "help"):
        return comando, {}
    return "desconhecido", {}

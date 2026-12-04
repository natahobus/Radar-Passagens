"""Envio do alerta para o WhatsApp pelo CallMeBot (uso pessoal)."""
import html
import re

from rede import requisitar

URL_CALLMEBOT = "https://api.callmebot.com/whatsapp.php"


def html_para_whatsapp(texto):
    texto = re.sub(r"</?b>", "*", texto)
    texto = re.sub(r"</?i>", "_", texto)
    texto = re.sub(r"<[^>]+>", "", texto)
    return html.unescape(texto)


def enviar(sessao, telefone, apikey, texto):
    parametros = {"phone": telefone, "apikey": apikey, "text": html_para_whatsapp(texto)}
    resposta = requisitar(sessao, "GET", URL_CALLMEBOT, "WhatsApp (CallMeBot)", params=parametros)
    # O CallMeBot responde 200 mesmo com apikey errada; o erro vem no texto.
    return resposta is not None and "APIKey is invalid" not in resposta.text

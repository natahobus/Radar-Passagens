"""Radar de Passagens: avisa no Telegram quando aparece passagem barata
para os destinos que você escolheu.

    Gatilho   -> agendamento (schedule) e comandos recebidos pelo bot
    Busca     -> feeds RSS de sites de promoção (XML) e Google Flights (JSON)
    Decide    -> o destino bate? o preço cabe no orçamento? já avisei antes?
    Age       -> mensagem formatada no Telegram + registro em CSV

Este arquivo só orquestra. Quem fala com a rede são os módulos.
"""
import argparse
import csv
import json
import logging
import os
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path

import schedule
import yaml
from dotenv import load_dotenv

import bot_telegram
import desejos as dsj
import fontes
import whatsapp
from rede import criar_sessao, mascarar

PASTA = Path(__file__).resolve().parent
ARQUIVO_CONFIG = PASTA / "config.yaml"
ARQUIVO_ESTADO = PASTA / "dados" / "estado.json"
ARQUIVO_ALERTAS = PASTA / "saida" / "alertas.csv"
MAX_AVISADOS = 500   # quantos avisos lembrar para não repetir

log = logging.getLogger("radar")


# ---------------------------------------------------------------------------
# Configuração e estado
# ---------------------------------------------------------------------------

# Formato do token do Telegram: números, dois-pontos, e uns 35 caracteres.
PADRAO_TOKEN = re.compile(r"^\d+:[A-Za-z0-9_-]{30,}$")


def ler_variavel(nome):
    """Lê uma variável do ambiente. Valores de exemplo ("coloque-...-aqui") contam como vazios."""
    valor = (os.getenv(nome) or "").strip().strip("'\"`")
    if not valor or valor.startswith("coloque") or valor.endswith("00000000"):
        return None
    return valor


def ler_credenciais():
    """Lê o .env e para logo no início se faltar o essencial ou se ele estiver malformado."""
    load_dotenv(PASTA / ".env")
    credenciais = {
        "token": ler_variavel("TELEGRAM_BOT_TOKEN"),
        "chat_id": ler_variavel("TELEGRAM_CHAT_ID"),
        "serpapi": ler_variavel("SERPAPI_KEY"),
        "whatsapp_telefone": ler_variavel("WHATSAPP_TELEFONE"),
        "whatsapp_apikey": ler_variavel("WHATSAPP_APIKEY"),
    }
    if not credenciais["token"]:
        print("Erro: defina TELEGRAM_BOT_TOKEN no arquivo .env (veja o .env.example).")
        sys.exit(1)
    if not PADRAO_TOKEN.match(credenciais["token"]):
        print("Erro: o TELEGRAM_BOT_TOKEN do .env não parece um token do Telegram.\n"
              "A linha deve ficar assim, sem espaços, aspas nem texto extra:\n"
              "TELEGRAM_BOT_TOKEN=1234567890:ABCdefGhIJKlmNoPQRsTUVwxyZ123456789")
        sys.exit(1)
    if not credenciais["serpapi"]:
        log.warning("SERPAPI_KEY vazia: vou usar só os sites de promoção, sem Google Flights.")
    log.info("Telegram: %s | SerpApi: %s | WhatsApp: %s",
             mascarar(credenciais["token"]), mascarar(credenciais["serpapi"]),
             "ligado" if credenciais["whatsapp_apikey"] else "desligado")
    return credenciais


def ler_config(caminho=ARQUIVO_CONFIG):
    with open(caminho, encoding="utf-8") as arquivo:
        return yaml.safe_load(arquivo)


def ler_estado():
    try:
        with open(ARQUIVO_ESTADO, encoding="utf-8") as arquivo:
            estado = json.load(arquivo)
    except (FileNotFoundError, json.JSONDecodeError):
        estado = {}
    estado.setdefault("avisados", [])
    estado.setdefault("offset", 0)
    estado.setdefault("consultas_voos", {})   # {"2026-12-01": 3}
    return estado


def salvar_estado(estado):
    estado["avisados"] = estado["avisados"][-MAX_AVISADOS:]
    ARQUIVO_ESTADO.parent.mkdir(parents=True, exist_ok=True)
    with open(ARQUIVO_ESTADO, "w", encoding="utf-8") as arquivo:
        json.dump(estado, arquivo, indent=2, ensure_ascii=False)


def registrar_alerta(origem, destino, preco, link):
    """Histórico em CSV: prova verificável do que a automação fez."""
    novo = not ARQUIVO_ALERTAS.exists()
    ARQUIVO_ALERTAS.parent.mkdir(parents=True, exist_ok=True)
    with open(ARQUIVO_ALERTAS, "a", newline="", encoding="utf-8") as arquivo:
        escritor = csv.writer(arquivo, delimiter=";")
        if novo:
            escritor.writerow(["momento", "fonte", "destino", "preco", "link"])
        escritor.writerow([datetime.now().isoformat(timespec="seconds"), origem,
                           destino, preco, link])


# ---------------------------------------------------------------------------
# O radar
# ---------------------------------------------------------------------------

class Radar:
    """Guarda o que as tarefas agendadas compartilham: sessão, config e estado."""

    def __init__(self, config, credenciais):
        self.config = config
        self.cred = credenciais
        self.sessao = criar_sessao()
        self.destinos = dsj.carregar_destinos()
        self.estado = ler_estado()

    def avisar(self, texto, tambem_whatsapp=False):
        """Manda no Telegram e, se for um alerta de promoção, também no WhatsApp.

        Devolve True se pelo menos um canal entregou: assim um canal fora do ar
        não faz o radar repetir o aviso no outro.
        """
        entregue = False
        if self.cred["chat_id"]:
            entregue = bot_telegram.enviar(self.sessao, self.cred["token"],
                                           self.cred["chat_id"], texto)
        else:
            log.warning("Sem TELEGRAM_CHAT_ID: mande /start para o bot para descobrir o seu.")
        if tambem_whatsapp and self.cred["whatsapp_apikey"] and self.cred["whatsapp_telefone"]:
            entregue = whatsapp.enviar(self.sessao, self.cred["whatsapp_telefone"],
                                       self.cred["whatsapp_apikey"], texto) or entregue
        return entregue

    # ---- Fonte 1: sites de promoção (RSS) ----------------------------------

    def verificar_promocoes(self):
        desejos = dsj.carregar_desejos()
        if not desejos:
            log.info("Promoções: nenhum destino na lista ainda.")
            return 0
        avisos = 0
        for fonte in self.config["fontes_rss"]:
            promocoes = fontes.ler_feed(self.sessao, fonte)
            if promocoes is None:
                continue  # uma fonte fora do ar não derruba as outras
            log.info("Promoções: %d itens em %s", len(promocoes), fonte["nome"])
            for promo in promocoes:
                for desejo in dsj.combinar(promo, desejos, self.destinos):
                    chave = f"rss:{promo['id']}:{desejo['destino']}"
                    if chave in self.estado["avisados"]:
                        continue
                    texto = (f"✈️ <b>{desejo['destino'].title()}</b> por "
                             f"<b>R$ {dsj.formatar_reais(desejo['preco_encontrado'])}</b> "
                             f"(seu limite: R$ {dsj.formatar_reais(desejo['preco_max'])})\n\n"
                             f"{promo['titulo']}\n\n"
                             f"Fonte: {promo['fonte']}\n{promo['link']}")
                    if self.avisar(texto, tambem_whatsapp=True):
                        self.estado["avisados"].append(chave)
                        registrar_alerta(promo["fonte"], desejo["destino"],
                                         desejo["preco_encontrado"], promo["link"])
                        avisos += 1
        salvar_estado(self.estado)
        log.info("Promoções: %d aviso(s) enviado(s).", avisos)
        return avisos

    # ---- Fonte 2: Google Flights (SerpApi) ---------------------------------

    def verificar_voos(self):
        if not self.cred["serpapi"]:
            return 0
        regras = self.config["google_flights"]
        hoje = date.today().isoformat()
        usadas = self.estado["consultas_voos"].get(hoje, 0)
        ida, volta = fontes.datas_da_viagem(regras["dias_ate_ida"], regras["dias_de_viagem"])
        avisos = 0

        for desejo in dsj.carregar_desejos():
            if not desejo.get("iata"):
                continue  # destino sem código de aeroporto: só os sites de promoção cobrem
            if usadas >= regras["max_consultas_por_dia"]:
                log.warning("Google Flights: limite diário de consultas atingido.")
                break
            usadas += 1
            voo = fontes.buscar_voo(self.sessao, self.cred["serpapi"], self.config["origem"],
                                    desejo["iata"], ida, volta)
            if voo is None:
                continue
            log.info("Google Flights: %s por R$ %s", desejo["destino"], voo["preco"])
            if voo["preco"] > desejo["preco_max"]:
                continue
            chave = f"voo:{desejo['destino']}:{int(voo['preco'])}"
            if chave in self.estado["avisados"]:
                continue  # mesmo preço já avisado; se baixar mais, a chave muda e avisa de novo
            nivel = {"low": "abaixo do normal 📉", "typical": "dentro do normal",
                     "high": "acima do normal"}.get(voo["nivel"], "sem referência")
            texto = (f"🔎 <b>{desejo['destino'].title()}</b> no Google Flights: "
                     f"<b>R$ {dsj.formatar_reais(voo['preco'])}</b> ida e volta "
                     f"(seu limite: R$ {dsj.formatar_reais(desejo['preco_max'])})\n"
                     f"{self.config['origem']} → {desejo['iata']}, {ida} a {volta}\n"
                     f"{voo['companhia']}, {voo['escalas']} escala(s). Preço {nivel}.")
            if voo["link"]:
                texto += f"\n{voo['link']}"
            if self.avisar(texto, tambem_whatsapp=True):
                self.estado["avisados"].append(chave)
                registrar_alerta("Google Flights", desejo["destino"], voo["preco"], voo["link"])
                avisos += 1

        self.estado["consultas_voos"] = {hoje: usadas}  # só o dia de hoje importa
        salvar_estado(self.estado)
        return avisos

    # ---- Comandos recebidos pelo bot ---------------------------------------

    def verificar_telegram(self):
        atualizacoes = bot_telegram.buscar_atualizacoes(
            self.sessao, self.cred["token"], self.estado["offset"])
        for atualizacao in atualizacoes:
            self.estado["offset"] = atualizacao["update_id"] + 1
            mensagem = atualizacao.get("message") or {}
            chat_id = str((mensagem.get("chat") or {}).get("id", ""))

            if not self.cred["chat_id"]:
                log.warning("Mensagem do chat %s. Se for você, coloque TELEGRAM_CHAT_ID=%s "
                            "no .env e reinicie.", chat_id, chat_id)
                continue
            if chat_id != str(self.cred["chat_id"]):
                log.warning("Mensagem ignorada: chat %s não está autorizado.", chat_id)
                continue
            self.responder(mensagem.get("text", ""))
        salvar_estado(self.estado)

    def responder(self, texto):
        comando, argumentos = bot_telegram.interpretar(texto)
        desejos = dsj.carregar_desejos()

        if comando == "quero":
            desejos, resposta = dsj.adicionar_desejo(desejos, argumentos["destino"],
                                                     argumentos["preco"], self.destinos)
            dsj.salvar_desejos(desejos)
            self.avisar(resposta + "\nVou conferir as promoções agora.")
            if self.verificar_promocoes() == 0:
                self.avisar(f"Nenhuma promoção para {argumentos['destino'].title()} dentro do "
                            "seu limite agora. Fico de olho e te aviso assim que aparecer.")
        elif comando == "remover":
            desejos, resposta = dsj.remover_desejo(desejos, argumentos["destino"])
            dsj.salvar_desejos(desejos)
            self.avisar(resposta)
        elif comando == "lista":
            if not desejos:
                self.avisar("Sua lista está vazia. Use /quero destino preço.")
            else:
                linhas = [f"• {d['destino'].title()} até R$ {dsj.formatar_reais(d['preco_max'])}"
                          for d in desejos]
                self.avisar("<b>Seus destinos</b>\n" + "\n".join(linhas))
        elif comando == "buscar":
            self.avisar("Procurando agora...")
            total = self.verificar_promocoes() + self.verificar_voos()
            if total == 0:
                self.avisar("Nada novo dentro do seu orçamento por enquanto.")
        elif comando == "erro":
            self.avisar(argumentos["mensagem"])
        else:
            self.avisar(bot_telegram.AJUDA)


def main():
    parser = argparse.ArgumentParser(description="Radar de promoções de passagens aéreas.")
    parser.add_argument("--uma-vez", action="store_true",
                        help="roda uma busca completa e sai (para cron ou Agendador)")
    parser.add_argument("--debug", action="store_true", help="mostra mensagens detalhadas")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("urllib3").setLevel(logging.WARNING)  # o log dele mostraria URLs com token

    radar = Radar(ler_config(), ler_credenciais())

    if args.uma_vez:
        radar.verificar_telegram()
        radar.verificar_promocoes()
        radar.verificar_voos()
        return

    agenda = radar.config["agenda"]
    schedule.every(agenda["telegram_segundos"]).seconds.do(radar.verificar_telegram)
    schedule.every(agenda["promocoes_minutos"]).minutes.do(radar.verificar_promocoes)
    schedule.every().day.at(agenda["voos_horario"]).do(radar.verificar_voos)

    radar.avisar("🟢 Radar ligado. Mande /ajuda para ver os comandos.")
    radar.verificar_promocoes()
    log.info("Radar rodando. Ctrl+C para parar.")
    while True:
        try:
            schedule.run_pending()
        except (OSError, ValueError, KeyError) as erro:
            # Um erro em uma rodada (disco, arquivo mal editado) não pode parar o radar.
            log.error("Rodada falhou: %s", erro)
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nRadar desligado.")

"""Aplicação Flask Principal - Guia do Turista Inteligente (API Gateway em Python)."""

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from typing import Any

import httpx
from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from planejamento import obter_guia_destino_com_diagnostico
from services import (
    buscar_coordenadas,
    obter_clima,
    obter_percurso,
    verificar_token_google,
)

from config import (
    DATA_DIR,
    ESTADOS_BRASIL,
    GOOGLE_CLIENT_ID,
    PORT,
    VIAGENS_FILE,
)

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "")
if not app.secret_key:
    raise RuntimeError("Defina SECRET_KEY no ambiente antes de iniciar a aplicação.")

# Controle de concorrência para leitura e escrita segura no arquivo JSON
DATA_DIR.mkdir(parents=True, exist_ok=True)
lock_arquivo_json = threading.Lock()

# Armazenamento volátil de roteiros em memória para sessões de visitantes
viagens_visitante_memoria: dict[str, list[dict[str, Any]]] = {}

# Controle de concorrência e idempotência contra cliques duplicados
requisicoes_ativas: set[str] = set()
requisicoes_recentes: dict[str, float] = {}
lock_requisicoes = threading.Lock()


def sanitizar_entrada(texto: str, max_len: int = 80) -> str:
    """Higieniza entradas de texto removendo tags HTML, caracteres de controle e espaços extras."""
    if not texto:
        return ""
    sem_html = re.sub(r"<[^>]*>", "", texto)
    limpo = re.sub(r"[\r\n\t]+", " ", sem_html).strip()
    return limpo[:max_len]


def criar_estrutura_padrao_viagens() -> dict[str, Any]:
    """Retorna a estrutura inicial do payload JSON de viagens com metadados e provedores."""
    return {
        "versao_schema": "1.0",
        "descricao": "Base consolidada de roteiros turísticos e telemetria por usuário",
        "atualizado_em": datetime.now().isoformat(),
        "total_usuarios": 0,
        "total_roteiros": 0,
        "provedores": {
            "geocoding": "Open-Meteo Geocoding API",
            "previsao_tempo": "Open-Meteo Forecast API",
            "roteamento": "OSRM Routing Engine",
            "inteligencia_artificial": "Google Gemini (gemini-3.6-flash)",
        },
        "usuarios": {},
    }


def carregar_dados_viagens_json() -> dict[str, Any]:
    """Lê a base completa de viagens de static/data/viagens.json de forma thread-safe."""
    if not VIAGENS_FILE.exists():
        return criar_estrutura_padrao_viagens()

    with lock_arquivo_json:
        try:
            with open(VIAGENS_FILE, "r", encoding="utf-8") as f:
                conteudo = f.read().strip()
                if not conteudo:
                    return criar_estrutura_padrao_viagens()
                dados = json.loads(conteudo)
                if isinstance(dados, dict) and "usuarios" in dados:
                    return dados
                return criar_estrutura_padrao_viagens()
        except Exception:
            return criar_estrutura_padrao_viagens()


def salvar_dados_viagens_json(dados_completos: dict[str, Any]) -> None:
    """Persiste a base hierárquica em static/data/viagens.json com lock de escrita."""
    with lock_arquivo_json:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            dados_completos["atualizado_em"] = datetime.now().isoformat()
            usuarios = dados_completos.get("usuarios", {})
            dados_completos["total_usuarios"] = len(usuarios)
            dados_completos["total_roteiros"] = sum(
                len(u.get("roteiros", [])) for u in usuarios.values() if isinstance(u, dict)
            )
            with open(VIAGENS_FILE, "w", encoding="utf-8") as f:
                json.dump(dados_completos, f, ensure_ascii=False, indent=2)
        except Exception:
            pass


def obter_viagens_usuario(user_id: str) -> list[dict[str, Any]]:
    """Recupera a lista de roteiros: da memória para visitantes ou do arquivo JSON para logados."""
    if user_id.startswith("visitante-"):
        return viagens_visitante_memoria.get(user_id, [])
    dados = carregar_dados_viagens_json()
    return dados.get("usuarios", {}).get(user_id, {}).get("roteiros", [])


def adicionar_viagem_usuario(
    user_id: str,
    item: dict[str, Any],
    perfil_usuario: dict[str, Any] | None = None,
) -> None:
    """Adiciona um novo roteiro: na memória para visitante ou grava no JSON para usuário logado."""
    if user_id.startswith("visitante-"):
        if user_id not in viagens_visitante_memoria:
            viagens_visitante_memoria[user_id] = []
        viagens_visitante_memoria[user_id].insert(0, item)
    else:
        dados = carregar_dados_viagens_json()
        usuarios = dados.setdefault("usuarios", {})
        agora = datetime.now().isoformat()

        if user_id not in usuarios:
            usuarios[user_id] = {
                "perfil": {
                    "id": user_id,
                    "nome": perfil_usuario.get("nome", "Viajante")
                    if perfil_usuario
                    else "Viajante",
                    "email": perfil_usuario.get("email", "") if perfil_usuario else "",
                    "foto": perfil_usuario.get("foto", "") if perfil_usuario else "",
                },
                "metadados": {
                    "total_roteiros": 0,
                    "criado_em": agora,
                    "atualizado_em": agora,
                },
                "roteiros": [],
            }

        if perfil_usuario:
            usuarios[user_id]["perfil"].update(
                {
                    "nome": perfil_usuario.get("nome", usuarios[user_id]["perfil"].get("nome")),
                    "email": perfil_usuario.get("email", usuarios[user_id]["perfil"].get("email")),
                    "foto": perfil_usuario.get("foto", usuarios[user_id]["perfil"].get("foto")),
                }
            )

        usuarios[user_id]["roteiros"].insert(0, item)
        usuarios[user_id]["metadados"]["total_roteiros"] = len(usuarios[user_id]["roteiros"])
        usuarios[user_id]["metadados"]["atualizado_em"] = agora
        salvar_dados_viagens_json(dados)


def remover_viagem_usuario(user_id: str, viagem_id: str) -> None:
    """Remove um roteiro específico pelo ID."""
    if not viagem_id:
        return

    if user_id.startswith("visitante-"):
        if user_id in viagens_visitante_memoria:
            viagens_visitante_memoria[user_id] = [
                v for v in viagens_visitante_memoria[user_id] if v.get("id") != viagem_id
            ]
    else:
        dados = carregar_dados_viagens_json()
        usuarios = dados.get("usuarios", {})
        if user_id in usuarios:
            usuarios[user_id]["roteiros"] = [
                v for v in usuarios[user_id].get("roteiros", []) if v.get("id") != viagem_id
            ]
            usuarios[user_id]["metadados"]["total_roteiros"] = len(usuarios[user_id]["roteiros"])
            usuarios[user_id]["metadados"]["atualizado_em"] = datetime.now().isoformat()
            salvar_dados_viagens_json(dados)


# ========================================================
# ROTAS PRINCIPAIS DA APLICAÇÃO
# ========================================================
@app.route("/", methods=["GET"])
def index():
    """Renderiza a página principal (SSR com Jinja2)."""
    usuario = session.get("usuario")
    viagens_do_usuario: list[dict[str, Any]] = []

    if usuario:
        user_id = usuario.get("id", "")
        viagens_do_usuario = obter_viagens_usuario(user_id)

    return render_template(
        "index.html",
        client_id=GOOGLE_CLIENT_ID,
        usuario=usuario,
        ufs=list(ESTADOS_BRASIL.keys()),
        viagens=viagens_do_usuario,
    )


@app.route("/auth/google/callback", methods=["GET", "POST"])
def google_callback():
    """Recebe a credencial JWT do Google e valida 100% no Python."""
    if request.method == "GET":
        return redirect(url_for("index"))

    id_token = request.form.get("credential", "").strip()
    if not id_token:
        return redirect(url_for("index"))

    with httpx.Client(timeout=8.0) as client:
        dados_usuario = verificar_token_google(client, id_token)

    if dados_usuario:
        session["usuario"] = {
            "id": dados_usuario.get("sub"),
            "nome": dados_usuario.get("name", "Viajante"),
            "email": dados_usuario.get("email", ""),
            "foto": dados_usuario.get(
                "picture", "https://ui-avatars.com/api/?name=Viajante&background=0284c7&color=fff"
            ),
        }

    return redirect(url_for("index"))


@app.route("/auth/demo", methods=["GET", "POST"])
def login_demo():
    """Modo Visitante para desenvolvimento e testes locais."""
    usuario_atual = session.get("usuario")
    if usuario_atual and usuario_atual.get("id", "").startswith("visitante-"):
        uid = usuario_atual.get("id")
    else:
        uid = f"visitante-{uuid.uuid4().hex[:6]}"

    session["usuario"] = {
        "id": uid,
        "nome": "Viajante Convidado",
        "email": "visitante@demo.local",
        "foto": "https://ui-avatars.com/api/?name=Viajante+Convidado&background=0284c7&color=fff",
    }
    return redirect(url_for("index"))


@app.route("/auth/logout", methods=["GET", "POST"])
def logout():
    """Encerra a sessão e descarta a memória de visitante."""
    usuario = session.get("usuario")
    if usuario:
        uid = usuario.get("id", "")
        if uid.startswith("visitante-") and uid in viagens_visitante_memoria:
            viagens_visitante_memoria.pop(uid, None)
    session.clear()
    return redirect(url_for("index"))


@app.route("/viagens/criar", methods=["GET", "POST"])
def criar_viagem():
    """Processa o formulário de criação com deduplicação e orquestração de APIs."""
    if request.method == "GET":
        return redirect(url_for("index"))

    usuario = session.get("usuario")
    if not usuario:
        return redirect(url_for("index"))

    origem_cidade = sanitizar_entrada(request.form.get("origem_cidade", ""))
    origem_uf = sanitizar_entrada(request.form.get("origem_uf", ""), max_len=2).upper()
    destino_cidade = sanitizar_entrada(request.form.get("destino_cidade", ""))
    destino_uf = sanitizar_entrada(request.form.get("destino_uf", ""), max_len=2).upper()

    if not origem_cidade or not destino_cidade:
        return redirect(url_for("index"))

    user_id = usuario.get("id", "anonimo")
    chave_requisicao = (
        f"{user_id}:{origem_cidade.lower()}:{origem_uf}:{destino_cidade.lower()}:{destino_uf}"
    )
    agora = time.time()

    # Mecanismo de bloqueio e deduplicação no backend (Idempotência)
    with lock_requisicoes:
        expiradas = [k for k, t in requisicoes_recentes.items() if agora - t > 60.0]
        for k in expiradas:
            del requisicoes_recentes[k]

        if chave_requisicao in requisicoes_ativas:
            return redirect(url_for("index"))

        if chave_requisicao in requisicoes_recentes and (
            agora - requisicoes_recentes[chave_requisicao] < 2.0
        ):
            return redirect(url_for("index"))

        requisicoes_ativas.add(chave_requisicao)
        requisicoes_recentes[chave_requisicao] = agora

    try:
        # 1. Orquestração de APIs externas com HTTPX
        with httpx.Client(timeout=8.0) as client:
            lat_o, lon_o, nome_origem = buscar_coordenadas(client, origem_cidade, origem_uf)
            lat_d, lon_d, nome_destino = buscar_coordenadas(client, destino_cidade, destino_uf)
            clima = obter_clima(client, lat_d, lon_d)
            percurso = obter_percurso(client, lat_o, lon_o, lat_d, lon_d)

        # 2. IA Generativa com Gemini
        guia_turistico, diag_ia = obter_guia_destino_com_diagnostico(nome_destino)

        # 3. Metadados de diagnóstico dos serviços
        status_geocoding_origem = {
            "status": "sucesso" if (lat_o, lon_o) != (0.0, 0.0) else "erro_nao_localizado",
            "mensagem": "Coordenadas localizadas com sucesso"
            if (lat_o, lon_o) != (0.0, 0.0)
            else f"Origem '{origem_cidade}' não localizada. Coordenadas zeradas.",
        }

        status_geocoding_destino = {
            "status": "sucesso" if (lat_d, lon_d) != (0.0, 0.0) else "erro_nao_localizado",
            "mensagem": "Coordenadas localizadas com sucesso"
            if (lat_d, lon_d) != (0.0, 0.0)
            else f"Destino '{destino_cidade}' não localizado. Coordenadas zeradas.",
        }

        status_clima = {
            "status": "sucesso" if clima.get("temperatura") != "N/D" else "erro_indisponivel",
            "mensagem": "Dados climáticos obtidos com sucesso"
            if clima.get("temperatura") != "N/D"
            else "Falha ao consultar clima (coordenadas inválidas ou timeout).",
        }

        sem_rota = percurso.get("distancia") in ["Sem rota direta", "Indisponível"]
        status_roteamento = {
            "status": "sucesso" if not sem_rota else "aviso_sem_rota_terrestre",
            "mensagem": "Trajeto calculado com sucesso"
            if not sem_rota
            else "Sem ligação viária terrestre direta (considere voos ou barcos).",
        }

        status_servicos = {
            "geocoding_origem": status_geocoding_origem,
            "geocoding_destino": status_geocoding_destino,
            "previsao_tempo": status_clima,
            "roteamento": status_roteamento,
            "inteligencia_artificial": diag_ia,
        }

        houve_erro = any(s.get("status") not in ["sucesso"] for s in status_servicos.values())
        status_geral = "sucesso_com_alertas" if houve_erro else "sucesso"

        novo_item = {
            "id": str(uuid.uuid4())[:8],
            "criado_em": datetime.now().isoformat(),
            "origem": nome_origem,
            "destino": nome_destino,
            "geolocalizacao": {
                "origem": {
                    "cidade": origem_cidade,
                    "uf": origem_uf,
                    "nome_formatado": nome_origem,
                    "latitude": lat_o,
                    "longitude": lon_o,
                },
                "destino": {
                    "cidade": destino_cidade,
                    "uf": destino_uf,
                    "nome_formatado": nome_destino,
                    "latitude": lat_d,
                    "longitude": lon_d,
                },
            },
            "telemetria": {
                "clima": {
                    "temperatura": clima.get("temperatura", "N/D"),
                    "umidade": clima.get("umidade", "N/D"),
                    "vento": clima.get("vento", "N/D"),
                },
                "percurso": {
                    "distancia": percurso.get("distancia", "N/D"),
                    "tempo": percurso.get("tempo", "N/D"),
                    "modal": "carro",
                },
            },
            "clima": clima,
            "percurso": percurso,
            "dicas_destino": guia_turistico,
            "metadados": {
                "status_requisicao": status_geral,
                "status_servicos": status_servicos,
                "provedores": {
                    "geocoding": "Open-Meteo Geocoding API",
                    "previsao_tempo": "Open-Meteo Forecast API",
                    "roteamento": "OSRM Routing API",
                    "ia_generativa": "Google Gemini (gemini-3.6-flash)",
                },
                "maps_url": f"https://www.google.com/maps/dir/?api=1&origin={nome_origem}&destination={nome_destino}&travelmode=driving",
            },
        }

        adicionar_viagem_usuario(user_id, novo_item, perfil_usuario=usuario)
    finally:
        with lock_requisicoes:
            requisicoes_ativas.discard(chave_requisicao)

    return redirect(url_for("index"))


@app.route("/viagens/deletar/<string:viagem_id>", methods=["GET", "POST"])
def deletar_viagem(viagem_id: str):
    """Exclui um roteiro da lista do usuário."""
    if request.method == "GET":
        return redirect(url_for("index"))

    usuario = session.get("usuario")
    if not usuario or not viagem_id:
        return redirect(url_for("index"))

    remover_viagem_usuario(usuario.get("id", ""), viagem_id.strip())
    return redirect(url_for("index"))


@app.route("/viagens/json", methods=["GET"])
@app.route("/api/viagens/json", methods=["GET"])
@app.route("/api/viagens", methods=["GET"])
def ver_viagens_json():
    """Retorna a base consolidada de static/data/viagens.json com suporte dinâmico a visitantes."""
    dados = carregar_dados_viagens_json()
    usuario = session.get("usuario")
    if usuario:
        uid = usuario.get("id", "")
        if uid.startswith("visitante-") and uid in viagens_visitante_memoria:
            dados_copia = json.loads(json.dumps(dados))
            dados_copia.setdefault("usuarios", {})
            dados_copia["usuarios"][uid] = {
                "perfil": usuario,
                "metadados": {
                    "tipo": "sessao_visitante_volatil",
                    "total_roteiros": len(viagens_visitante_memoria[uid]),
                    "atualizado_em": datetime.now().isoformat(),
                },
                "roteiros": viagens_visitante_memoria[uid],
            }
            dados_copia["total_roteiros"] = sum(
                len(u.get("roteiros", []))
                for u in dados_copia["usuarios"].values()
                if isinstance(u, dict)
            )
            return jsonify(dados_copia)

    return jsonify(dados)


# ========================================================
# TRATAMENTOS DE ERRO E FALLBACKS GLOBAIS
# ========================================================
@app.errorhandler(405)
def metodo_nao_permitido(error):
    """Fallback para acessos GET em rotas POST (ex: digitar /viagens/criar na barra de endereços)."""
    return redirect(url_for("index"))


@app.errorhandler(404)
def pagina_nao_encontrada(error):
    """Fallback para rotas inexistentes redirecionando suavemente para a página principal."""
    return redirect(url_for("index"))


if __name__ == "__main__":
    print(f"🌍 Servidor Flask Guia do Turista rodando em http://localhost:{PORT}")
    debug = os.getenv("FLASK_DEBUG", "").strip().lower() in {"1", "true", "yes"}
    app.run(host="0.0.0.0", port=PORT, debug=debug)

# Serviços de integração com APIs externas (Google OAuth, Open-Meteo e OSRM)

import logging
import re
from typing import Any

import httpx

from config import ESTADOS_BRASIL, GOOGLE_CLIENT_ID

logger = logging.getLogger(__name__)


def verificar_token_google(client: httpx.Client, token: str) -> dict[str, Any] | None:
    """Valida o token JWT do Google Identity Services junto aos servidores do Google."""
    if not token or not token.strip():
        return None
    if not GOOGLE_CLIENT_ID:
        logger.error("GOOGLE_CLIENT_ID não configurado; login Google desabilitado.")
        return None

    url = "https://oauth2.googleapis.com/tokeninfo"
    try:
        resp = client.get(url, params={"id_token": token.strip()}, timeout=5.0)
        if resp.status_code == 200:
            dados = resp.json()
            if dados.get("aud") != GOOGLE_CLIENT_ID:
                return None
            if dados.get("iss") not in {"accounts.google.com", "https://accounts.google.com"}:
                return None
            return dados
        logger.warning("Google tokeninfo respondeu com HTTP %s.", resp.status_code)
    except httpx.HTTPError as exc:
        logger.warning("Falha ao validar token Google (%s).", type(exc).__name__)
    return None


def obter_sigla_uf(admin1: str, uf_informada: str = "") -> str:
    """Converte o nome do estado (admin1) ou valida a UF informada para a sigla de 2 letras (ex: 'PI', 'PE')."""
    # 1. Se a API retornou o estado real do município (admin1), prioriza converter o estado real
    if admin1:
        admin1_norm = admin1.strip().lower()
        for sigla, nome in ESTADOS_BRASIL.items():
            if sigla.lower() == admin1_norm or nome.lower() == admin1_norm:
                return sigla
        for sigla, nome in ESTADOS_BRASIL.items():
            if nome.lower() in admin1_norm or admin1_norm in nome.lower():
                return sigla

    # 2. Fallback para a UF informada pelo formulário se for válida
    uf_cand = uf_informada.strip().upper()
    if uf_cand in ESTADOS_BRASIL:
        return uf_cand

    return uf_cand if uf_cand else admin1.strip()


def buscar_coordenadas(client: httpx.Client, cidade: str, uf: str = "") -> tuple[float, float, str]:
    """Obtém (latitude, longitude, nome_formatado) de uma cidade brasileira via Open-Meteo Geocoding."""
    termo = cidade.strip()
    if not termo:
        return 0.0, 0.0, ""

    uf_alvo = uf.strip().upper()

    # Se o usuário digitou "Cidade - UF" no mesmo campo, extrai a UF
    if not uf_alvo and any(sep in termo for sep in ["-", "/", ","]):
        partes = [p.strip() for p in re.split(r"[-/,]", termo) if p.strip()]
        if len(partes) >= 2:
            termo = partes[0]
            possivel_uf = partes[1].upper()
            if possivel_uf in ESTADOS_BRASIL:
                uf_alvo = possivel_uf

    nome_estado = ESTADOS_BRASIL.get(uf_alvo, "").lower()
    url = "https://geocoding-api.open-meteo.com/v1/search"
    params = {
        "name": termo,
        "count": 10,
        "country_codes": "BR",
        "language": "pt",
        "format": "json",
    }

    try:
        resp = client.get(url, params=params, timeout=4.0)
        if resp.status_code == 200:
            resultados = resp.json().get("results", [])
            if resultados:
                item = resultados[0]
                # Se uma UF específica foi solicitada, busca se existe match exato naquele estado
                if nome_estado:
                    for r in resultados:
                        if nome_estado in str(r.get("admin1", "")).lower():
                            item = r
                            break

                admin1 = str(item.get("admin1", "")).strip()
                sigla_uf = obter_sigla_uf(admin1, uf_alvo)
                sufixo_uf = f" - {sigla_uf}" if sigla_uf else ""
                nome_formatado = f"{item['name']}{sufixo_uf}"
                return float(item["latitude"]), float(item["longitude"]), nome_formatado
    except Exception:
        pass

    sufixo_uf = f" - {uf_alvo}" if uf_alvo else ""
    return 0.0, 0.0, f"{cidade.title()}{sufixo_uf}"


def obter_clima(client: httpx.Client, lat: float, lon: float) -> dict[str, str]:
    """Obtém temperatura, umidade e vento atuais na cidade de destino via Open-Meteo Weather."""
    # Validação de limites de coordenadas geográficas
    if (lat == 0.0 and lon == 0.0) or not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return {"temperatura": "N/D", "umidade": "N/D", "vento": "N/D"}

    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": ["temperature_2m", "relative_humidity_2m", "wind_speed_10m"],
    }
    try:
        resp = client.get(url, params=params, timeout=4.0)
        if resp.status_code == 200:
            atual = resp.json().get("current", {})
            temp = atual.get("temperature_2m")
            umid = atual.get("relative_humidity_2m")
            vento = atual.get("wind_speed_10m")
            return {
                "temperatura": f"{temp} °C" if temp is not None else "N/D",
                "umidade": f"{umid}%" if umid is not None else "N/D",
                "vento": f"{vento} km/h" if vento is not None else "N/D",
            }
    except Exception:
        pass
    return {"temperatura": "N/D", "umidade": "N/D", "vento": "N/D"}


def obter_percurso(
    client: httpx.Client, lat_o: float, lon_o: float, lat_d: float, lon_d: float
) -> dict[str, str]:
    """Calcula distância e tempo de viagem de carro via OSRM."""
    if (lat_o, lon_o) == (0.0, 0.0) or (lat_d, lon_d) == (0.0, 0.0):
        return {
            "distancia": "Sem rota direta",
            "tempo": "Indisponível",
        }

    if not (
        -90.0 <= lat_o <= 90.0
        and -180.0 <= lon_o <= 180.0
        and -90.0 <= lat_d <= 90.0
        and -180.0 <= lon_d <= 180.0
    ):
        return {
            "distancia": "Sem rota direta",
            "tempo": "Indisponível",
        }

    url = f"https://router.project-osrm.org/route/v1/driving/{lon_o},{lat_o};{lon_d},{lat_d}?overview=false"

    try:
        resp = client.get(url, timeout=6.0)
        if resp.status_code == 200:
            rotas = resp.json().get("routes", [])
            if rotas:
                rota = rotas[0]
                km = round(rota["distance"] / 1000, 1)
                duracao = rota["duration"]
                horas = int(duracao // 3600)
                minutos = int((duracao % 3600) // 60)
                return {
                    "distancia": f"{km} km",
                    "tempo": f"{horas}h {minutos}min de carro",
                }
    except Exception:
        pass

    return {
        "distancia": "Sem rota direta",
        "tempo": "Considere voos ou barcos",
    }

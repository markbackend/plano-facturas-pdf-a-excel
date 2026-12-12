"""Configuración leída de variables de entorno (y de un archivo .env si existe)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

try:
    from dotenv import dotenv_values
except ImportError:  # python-dotenv es opcional
    dotenv_values = None

# Se aceptan solo estos; los demás dan error con el valor a poner (antes "verdadero" valía False sin avisar)
ACEPTADOS = {"1": True, "true": True, "si": True, "sí": True, "yes": True, "on": True,
             "0": False, "false": False, "no": False, "off": False}
VERDADEROS = {"verdadero", "activado", "activada", "encendido", "encendida",
              "prendido", "prendida", "habilitado", "habilitada", "también", "tambien", "s", "y"}
FALSOS = {"0", "false", "no", "off", "falso", "apagado", "apagada", "desactivado", "desactivada", "deshabilitado",
          "deshabilitada", "ninguno", "nunca", "n"}
SEPARADORES = {"coma": ",", "punto y coma": ";", "puntoycoma": ";", "tab": "\t", "tabulador": "\t", "barra": "|",
               "pipe": "|"}
NIVELES = {"DEBUG", "INFO", "WARNING", "ERROR"}
_NIVELES_ES = {"DETALLADO": "DEBUG", "DEPURACION": "DEBUG", "DEPURACIÓN": "DEBUG", "NORMAL": "INFO",
               "AVISO": "WARNING", "ADVERTENCIA": "WARNING", "WARN": "WARNING", "ERRORES": "ERROR"}
_UNIDADES = [(r"h(?:s|oras?)?\b", 3600), (r"min(?:utos?|s)?\b", 60), (r"s(?:eg(?:undos?)?|egs?)?\b", 1)]


class ErrorConfig(ValueError):
    """Hay valores mal escritos en el .env. El mensaje dice, por cada uno, el valor exacto a poner."""


def _numero_en(texto: str) -> Decimal | None:
    """Primer número del texto, aceptando coma decimal ("1,50") y punto de miles ("1.500")."""
    m = re.search(r"-?\d[\d.,]*", texto)
    if not m:
        return None
    crudo = m.group(0).rstrip(".,")
    if "," in crudo and "." in crudo:
        crudo = crudo.replace(".", "").replace(",", ".") if crudo.rfind(",") > crudo.rfind(".") else crudo.replace(",", "")
    elif "," in crudo:
        crudo = crudo.replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", crudo):
        crudo = crudo.replace(".", "")
    try:
        return Decimal(crudo)
    except InvalidOperation:
        return None


def _texto_numero(numero: Decimal) -> str:
    """Decimal sin ceros de más: 120.0 -> '120', 1.50 -> '1.5'."""
    texto = format(numero.normalize(), "f")
    return texto


def _es_local(url: str) -> bool:
    return (urlsplit(url).hostname or "") in ("localhost", "127.0.0.1", "::1")


@dataclass
class Config:
    anthropic_api_key: str = ""
    anthropic_modelo: str = "claude-haiku-5-5"
    anthropic_url: str = "https://api.anthropic.com"
    ia_habilitada: bool = True
    ia_timeout: float = 60.0
    ia_max_tokens: int = 1500
    ia_reintentos: int = 3
    registro_path: Path = Path("datos/registro.json")
    carpeta_procesadas: Path | None = None  # por defecto: <entrada>/procesadas
    carpeta_errores: Path | None = None  # por defecto: <entrada>/errores
    tolerancia_suma: Decimal = Decimal("0.05")
    webhook_url: str = ""
    webhook_token: str = ""
    webhook_reintentos: int = 3
    webhook_timeout: float = 15.0
    webhook_enviar_revisar: bool = False
    csv_separador: str = ";"
    intervalo_vigilar: float = 10.0
    log_nivel: str = "INFO"

    @classmethod
    def desde_entorno(cls, archivo_env: str | Path | None = ".env") -> "Config":
        """Lee el .env (las variables del sistema tienen prioridad) y valida cada valor.

        Si algo está mal escrito lanza ErrorConfig con un renglón por variable que termina en
        "Arreglo: poné VARIABLE=valor" con el valor exacto (ej. TOLERANCIA_SUMA=1,50 -> TOLERANCIA_SUMA=1.50).
        """
        valores: dict[str, str] = {}
        if dotenv_values and archivo_env and Path(archivo_env).exists():
            valores = {k: v for k, v in dotenv_values(archivo_env).items() if v is not None}
        valores.update(os.environ)
        errores: list[str] = []

        def e(nombre: str, defecto: str = "") -> str:
            return str(valores.get(nombre, defecto) or "").strip()

        def mal(nombre: str, problema: str, arreglo: str) -> None:
            errores.append(f"  {nombre}={e(nombre)}: {problema}. Arreglo: poné {nombre}={arreglo}")

        def ruta(nombre: str) -> Path | None:
            valor = e(nombre)
            return Path(valor) if valor else None

        def pesos(nombre: str, defecto: str) -> Decimal:
            crudo = e(nombre) or defecto
            if re.fullmatch(r"\d+(\.\d{1,2})?", crudo):
                return Decimal(crudo)
            # "1.555": acá un solo punto es decimal (una tolerancia de miles de pesos no tiene sentido)
            numero = Decimal(crudo) if re.fullmatch(r"\d+\.\d+", crudo) else _numero_en(crudo)
            if numero is None:
                mal(nombre, "tiene que ser un número en pesos con punto decimal", defecto)
                return Decimal(defecto)
            if re.search(r"centavo", crudo, re.I) and not re.search(r"peso", crudo, re.I):
                numero = numero / 100
            arreglo = abs(numero).quantize(Decimal("0.01"))
            mal(nombre, "tiene que ser un número en pesos, con punto decimal, sin signos ni unidades", f"{arreglo}")
            return arreglo

        def segundos(nombre: str, defecto: str) -> float:
            crudo = e(nombre) or defecto
            if re.fullmatch(r"\d+(\.\d+)?", crudo):
                return float(crudo)
            numero = _numero_en(crudo)
            if numero is None:
                mal(nombre, "tiene que ser una cantidad de segundos", defecto)
                return float(defecto)
            resto = crudo[re.search(r"\d[\d.,]*", crudo).end():].strip().lower()
            for patron, factor in _UNIDADES:
                if re.match(patron, resto):
                    numero *= factor
                    break
            arreglo = _texto_numero(abs(numero))
            mal(nombre, "tiene que ser una cantidad de SEGUNDOS, solo el número con punto decimal", arreglo)
            return float(arreglo)

        def entero(nombre: str, defecto: str) -> int:
            crudo = e(nombre) or defecto
            if re.fullmatch(r"\d+", crudo):
                return int(crudo)
            numero = _numero_en(crudo)
            arreglo = str(int(abs(numero))) if numero is not None else defecto
            mal(nombre, "tiene que ser un número entero, sin texto", arreglo)
            return int(arreglo)

        def booleano(nombre: str, defecto: bool) -> bool:
            crudo = e(nombre).lower()
            if not crudo:
                return defecto
            if crudo in ACEPTADOS:
                return ACEPTADOS[crudo]
            falso = crudo in FALSOS or re.search(r"apag|desact|desh|^no\b|sin\b|nunca", crudo)
            arreglo = "false" if falso else "true"
            mal(nombre, "tiene que ser true o false", arreglo)
            return arreglo == "true"

        def url(nombre: str, defecto: str = "") -> str:
            valor = e(nombre) or defecto
            if not valor or valor.startswith("https://") or (valor.startswith("http://") and _es_local(valor)):
                return valor
            sin_esquema = re.sub(r"^[a-z]+://", "", valor, flags=re.I)
            mal(nombre, "tiene que empezar con https:// (con http:// el token viaja sin cifrar)", "https://" + sin_esquema)
            return valor

        separador = e("CSV_SEPARADOR", ";") or ";"
        if separador.lower() in SEPARADORES:
            mal("CSV_SEPARADOR", "tiene que ser el carácter, no su nombre", SEPARADORES[separador.lower()])
            separador = SEPARADORES[separador.lower()]
        elif len(separador) != 1:
            mal("CSV_SEPARADOR", "tiene que ser un solo carácter", ";")
            separador = ";"

        nivel = (e("LOG_NIVEL", "INFO") or "INFO").upper()
        if nivel not in NIVELES:
            mal("LOG_NIVEL", "tiene que ser DEBUG, INFO, WARNING o ERROR", _NIVELES_ES.get(nivel, "INFO"))
            nivel = _NIVELES_ES.get(nivel, "INFO")

        config = cls(
            anthropic_api_key=e("ANTHROPIC_API_KEY"),
            anthropic_modelo=e("ANTHROPIC_MODELO") or cls.anthropic_modelo,
            anthropic_url=url("ANTHROPIC_URL", cls.anthropic_url).rstrip("/"),
            ia_habilitada=booleano("IA_HABILITADA", True),
            ia_timeout=segundos("IA_TIMEOUT", "60"),
            ia_max_tokens=entero("IA_MAX_TOKENS", "1500"),
            ia_reintentos=entero("IA_REINTENTOS", "3"),
            registro_path=ruta("REGISTRO_PATH") or cls.registro_path,
            carpeta_procesadas=ruta("CARPETA_PROCESADAS"),
            carpeta_errores=ruta("CARPETA_ERRORES"),
            tolerancia_suma=pesos("TOLERANCIA_SUMA", "0.05"),
            webhook_url=url("WEBHOOK_URL"),
            webhook_token=e("WEBHOOK_TOKEN"),
            webhook_reintentos=entero("WEBHOOK_REINTENTOS", "3"),
            webhook_timeout=segundos("WEBHOOK_TIMEOUT", "15"),
            webhook_enviar_revisar=booleano("WEBHOOK_ENVIAR_REVISAR", False),
            csv_separador=separador,
            intervalo_vigilar=segundos("INTERVALO_VIGILAR", "10"),
            log_nivel=nivel,
        )
        if errores:
            origen = archivo_env if archivo_env and Path(archivo_env).exists() else "las variables de entorno"
            raise ErrorConfig(f"Valores mal escritos en {origen} (corregí cada renglón):\n" + "\n".join(errores))
        return config

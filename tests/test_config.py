"""Config.desde_entorno: valores mal escritos en el .env dan un error que dice EL VALOR EXACTO a poner.

Lección comprobada: quien adapta el plano (persona o modelo local) corrige el error si el mensaje dice el valor
exacto ("Arreglo: poné TOLERANCIA_SUMA=1.50"), y no si solo explica la regla.
"""

from datetime import date
from decimal import Decimal

import pytest

from facturas.cli import main
from facturas.config import Config, ErrorConfig
from facturas.modelo import Factura
from facturas.validaciones import validar

VARIABLES = ("TOLERANCIA_SUMA", "INTERVALO_VIGILAR", "IA_TIMEOUT", "WEBHOOK_TIMEOUT", "IA_MAX_TOKENS", "IA_REINTENTOS",
             "WEBHOOK_REINTENTOS", "IA_HABILITADA", "WEBHOOK_ENVIAR_REVISAR", "WEBHOOK_URL", "CSV_SEPARADOR",
             "LOG_NIVEL", "ANTHROPIC_URL")


@pytest.fixture(autouse=True)
def entorno_limpio(monkeypatch):
    for nombre in VARIABLES:
        monkeypatch.delenv(nombre, raising=False)


def cargar(tmp_path, contenido: str) -> Config:
    env = tmp_path / ".env"
    env.write_text(contenido, encoding="utf-8")
    return Config.desde_entorno(env)


def error(tmp_path, contenido: str) -> str:
    with pytest.raises(ErrorConfig) as e:
        cargar(tmp_path, contenido)
    return str(e.value)


@pytest.mark.parametrize("valor, arreglo", [
    ("1,50", "TOLERANCIA_SUMA=1.50"),
    ("1,5", "TOLERANCIA_SUMA=1.50"),
    ("$ 1,50", "TOLERANCIA_SUMA=1.50"),
    ("1.5 pesos", "TOLERANCIA_SUMA=1.50"),
    ("50 centavos", "TOLERANCIA_SUMA=0.50"),
    ("-1", "TOLERANCIA_SUMA=1.00"),
    ("1.555", "TOLERANCIA_SUMA=1.56"),
    ("un peso", "TOLERANCIA_SUMA=0.05"),
])
def test_tolerancia_mal_escrita_dice_el_valor_exacto(tmp_path, valor, arreglo):
    mensaje = error(tmp_path, f"TOLERANCIA_SUMA={valor}\n")
    assert "TOLERANCIA_SUMA" in mensaje and f"Arreglo: poné {arreglo}" in mensaje
    assert "InvalidOperation" not in mensaje


@pytest.mark.parametrize("valor", ["1.5", "1.50", "0.05", "2", "0"])
def test_tolerancia_bien_escrita(tmp_path, valor):
    assert cargar(tmp_path, f"TOLERANCIA_SUMA={valor}\n").tolerancia_suma == Decimal(valor)


def test_tolerancia_1_5_acepta_1_50_y_rechaza_1_51_y_1_55(tmp_path):
    tolerancia = cargar(tmp_path, "TOLERANCIA_SUMA=1.5\n").tolerancia_suma
    base = dict(tipo="B", punto_venta="00001", numero="00000001", fecha=date(2026, 3, 1), cuit_emisor="30712345671",
                neto_gravado=Decimal("100.00"), cae="76123456789012", vencimiento_cae=date(2026, 3, 10))
    assert validar(Factura(**base, total=Decimal("101.50")), tolerancia) == []
    for total in ("101.51", "101.55", "98.45"):
        problemas = validar(Factura(**base, total=Decimal(total)), tolerancia)
        assert len(problemas) == 1 and "La suma no da" in problemas[0], total


@pytest.mark.parametrize("variable, valor, arreglo", [
    ("INTERVALO_VIGILAR", "2 minutos", "INTERVALO_VIGILAR=120"),
    ("INTERVALO_VIGILAR", "2min", "INTERVALO_VIGILAR=120"),
    ("INTERVALO_VIGILAR", "1 hora", "INTERVALO_VIGILAR=3600"),
    ("INTERVALO_VIGILAR", "30 segundos", "INTERVALO_VIGILAR=30"),
    ("INTERVALO_VIGILAR", "1,5", "INTERVALO_VIGILAR=1.5"),
    ("WEBHOOK_TIMEOUT", "15s", "WEBHOOK_TIMEOUT=15"),
    ("IA_TIMEOUT", "1 minuto", "IA_TIMEOUT=60"),
    ("WEBHOOK_REINTENTOS", "5 reintentos", "WEBHOOK_REINTENTOS=5"),
    ("WEBHOOK_REINTENTOS", "5.0", "WEBHOOK_REINTENTOS=5"),
    ("IA_MAX_TOKENS", "1.500", "IA_MAX_TOKENS=1500"),
    ("IA_HABILITADA", "verdadero", "IA_HABILITADA=true"),
    ("IA_HABILITADA", "apagada", "IA_HABILITADA=false"),
    ("WEBHOOK_ENVIAR_REVISAR", "también", "WEBHOOK_ENVIAR_REVISAR=true"),
    ("WEBHOOK_URL", "http://sistema.ejemplo.com.ar/api/compras", "WEBHOOK_URL=https://sistema.ejemplo.com.ar/api/compras"),
    ("WEBHOOK_URL", "sistema.ejemplo.com.ar/api/compras", "WEBHOOK_URL=https://sistema.ejemplo.com.ar/api/compras"),
    ("CSV_SEPARADOR", "coma", "CSV_SEPARADOR=,"),
    ("CSV_SEPARADOR", "punto y coma", "CSV_SEPARADOR=;"),
    ("LOG_NIVEL", "detallado", "LOG_NIVEL=DEBUG"),
    ("ANTHROPIC_URL", "http://api.anthropic.com", "ANTHROPIC_URL=https://api.anthropic.com"),
])
def test_valor_mal_escrito_dice_el_valor_exacto(tmp_path, variable, valor, arreglo):
    mensaje = error(tmp_path, f"{variable}={valor}\n")
    assert f"Arreglo: poné {arreglo}" in mensaje


def test_varios_errores_juntos_uno_por_renglon(tmp_path):
    mensaje = error(tmp_path, "TOLERANCIA_SUMA=1,50\nINTERVALO_VIGILAR=2 minutos\nWEBHOOK_REINTENTOS=cinco\n")
    renglones = [r for r in mensaje.splitlines() if "Arreglo:" in r]
    assert len(renglones) == 3 and all(r.startswith("  ") for r in renglones)
    assert "WEBHOOK_REINTENTOS=3" in mensaje  # sin número reconocible: el valor por defecto


def test_valores_del_cliente_bien_escritos(tmp_path):
    c = cargar(tmp_path, "IA_HABILITADA=false\nTOLERANCIA_SUMA=1.50\nINTERVALO_VIGILAR=120\nCSV_SEPARADOR=,\n"
                         "WEBHOOK_URL=https://sistema.ejemplo.com.ar/api/compras\nWEBHOOK_REINTENTOS=5\n"
                         "WEBHOOK_ENVIAR_REVISAR=true\nLOG_NIVEL=info\n")
    assert (c.ia_habilitada, c.tolerancia_suma, c.intervalo_vigilar, c.csv_separador) == (False, Decimal("1.50"), 120, ",")
    assert (c.webhook_reintentos, c.webhook_enviar_revisar, c.log_nivel) == (5, True, "INFO")


def test_webhook_local_por_http_se_acepta_para_pruebas(tmp_path):
    assert cargar(tmp_path, "WEBHOOK_URL=http://localhost:8000/api\n").webhook_url == "http://localhost:8000/api"


def test_el_env_example_del_plano_carga():
    from pathlib import Path
    Config.desde_entorno(Path(__file__).resolve().parent.parent / ".env.example")


def test_cli_muestra_el_arreglo_sin_traza(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("TOLERANCIA_SUMA=1,50\n", encoding="utf-8")
    assert main(["--env", str(env), "cuit", "30712345671"]) == 2
    err = capsys.readouterr().err
    assert "Arreglo: poné TOLERANCIA_SUMA=1.50" in err and "Traceback" not in err

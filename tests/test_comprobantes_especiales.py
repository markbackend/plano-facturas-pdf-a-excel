"""Comprobantes que aparecen en clientes reales y que las reglas no leían bien (14/12/2026).

Percepciones abreviadas o sin dos puntos, Factura de Crédito Electrónica MiPyME (COD. 201), Factura E,
notas de crédito (restan y no chocan con la factura del mismo número), facturas en dólares, PDF de varias
páginas, PDF con varias facturas juntas, y errores que el modelo comete al tocar ETIQUETAS_IMPORTE o COLUMNAS.
Los datos son ficticios; los CUIT tienen dígito verificador válido.
"""

from decimal import Decimal

import pytest
from openpyxl import load_workbook
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from facturas import extractor_reglas
from facturas.config import Config
from facturas.exportar import exportar_excel, revisar_columnas
from facturas.extractor_ia import factura_desde_ia
from facturas.extractor_reglas import extraer_de_texto, extraer_pdf, revisar_etiquetas
from facturas.modelo import Factura
from facturas.procesador import Procesador
from facturas.validaciones import validar

from test_formatos_reales import AFIP_A, AFIP_C, SISTEMA_GESTION


def _sin_problemas(f):
    assert validar(f) == [], validar(f)


def _con_percepcion(linea: str, total: str = "1.240,00") -> str:
    return SISTEMA_GESTION.replace("Total a pagar: $ 1.210,00", f"{linea}\nTotal a pagar: $ {total}")


# ---------------------------------------------------------------- percepciones
@pytest.mark.parametrize(
    "linea",
    [
        "Percepción IIBB 3% 30,00",  # sin dos puntos: antes tomaba el último dígito ("0")
        "Percepción IIBB Bs.As. 3,00%: $ 30,00",
        "Perc. IIBB Bs.As.: 30,00",
        "Percep. IVA RG 2408: $ 30,00",
        "Impuestos Internos: $ 30,00",
        "Imp. Internos 30,00",
    ],
)
def test_percepciones_e_impuestos_internos_con_etiquetas_de_sistemas(linea):
    f = extraer_de_texto(_con_percepcion(linea))
    assert f.percepciones == Decimal("30.00"), linea
    _sin_problemas(f)


def test_varias_percepciones_se_suman_y_el_total_de_percepciones_no_se_cuenta_dos_veces():
    lineas = "Percepción IIBB CABA: 20,00\nPercepción IVA: 10,00"
    assert extraer_de_texto(_con_percepcion(lineas)).percepciones == Decimal("30.00")
    con_total = lineas + "\nTotal Percepciones: 30,00"
    assert extraer_de_texto(_con_percepcion(con_total)).percepciones == Decimal("30.00")


def test_agente_de_percepcion_del_encabezado_no_es_un_importe():
    texto = SISTEMA_GESTION.replace("Fecha: 05/03/2026", "Fecha: 05/03/2026\nAgente de Percepción IIBB Nº 901-123456-7")
    f = extraer_de_texto(texto)
    assert f.percepciones == Decimal("0.00")
    _sin_problemas(f)


# ---------------------------------------------------------------- tipos de comprobante
def test_factura_de_credito_electronica_mipyme():
    texto = AFIP_A.replace("COD. 01", "COD. 201").replace(
        "A FACTURA", "A FACTURA DE CRÉDITO ELECTRÓNICA MiPyMEs (FCE)")
    f = extraer_de_texto(texto)
    assert (f.tipo, f.codigo) == ("A", "201")
    assert f.comprobante == "FACTURA DE CREDITO ELECTRONICA"
    _sin_problemas(f)


def test_fce_sin_codigo_se_reconoce_por_el_titulo():
    texto = SISTEMA_GESTION.replace("FACTURA A", "FACTURA DE CRÉDITO ELECTRÓNICA MiPyMEs (FCE) A")
    f = extraer_de_texto(texto)
    assert (f.tipo, f.comprobante) == ("A", "FACTURA DE CREDITO ELECTRONICA")


def test_factura_e_de_exportacion():
    por_codigo = extraer_de_texto(AFIP_C.replace("COD. 011", "COD. 019").replace("C\nFACTURA", "E\nFACTURA"))
    assert (por_codigo.tipo, por_codigo.codigo, por_codigo.comprobante) == ("E", "019", "FACTURA")
    por_letra = extraer_de_texto(SISTEMA_GESTION.replace("FACTURA A", "FACTURA E"))
    assert por_letra.tipo == "E"
    assert factura_desde_ia({"tipo": "E"}).tipo == "E"


def test_nota_de_credito_con_el_mismo_numero_que_una_factura_no_es_duplicado():
    """Cada tipo de comprobante tiene su propia numeración: la NC A 0002-00000123 no repite la Factura A 0002-00000123."""
    factura = extraer_de_texto(AFIP_A)
    nota = extraer_de_texto(AFIP_A.replace("COD. 01", "COD. 03").replace("A FACTURA", "A NOTA DE CRÉDITO"))
    assert nota.comprobante == "NOTA DE CREDITO"
    assert factura.clave and nota.clave and factura.clave != nota.clave


def _factura(numero: int, total: str, comprobante="FACTURA", **extra) -> Factura:
    total = Decimal(total)
    return Factura(archivo=f"f{numero}.pdf", comprobante=comprobante, tipo="C", punto_venta="00001",
                   numero=f"{numero:08d}", neto_gravado=total, total=total, estado="ok", **extra)


def test_resumen_resta_las_notas_de_credito_y_pasa_los_dolares_a_pesos(tmp_path):
    facturas = [
        _factura(1, "1000.00"),
        _factura(2, "300.00", comprobante="NOTA DE CREDITO"),
        _factura(3, "10.00", moneda="USD", cotizacion=Decimal("1050.50")),
    ]
    libro = load_workbook(exportar_excel(facturas, tmp_path / "r.xlsx"))
    resumen = dict(libro["Resumen"].iter_rows(min_row=2, values_only=True))
    assert resumen["Total facturado (OK)"] == pytest.approx(1000 - 300 + 10505.00)
    assert resumen["Neto gravado (OK)"] == pytest.approx(1000 - 300 + 10505.00)
    encabezado = [c.value for c in libro["Facturas"][1]]
    assert "Moneda" in encabezado and "Cotización" in encabezado


# ---------------------------------------------------------------- moneda extranjera
AFIP_C_DOLARES = AFIP_C.replace("$ ", "USD ") + (
    "El total de este comprobante expresado en moneda de curso legal - Pesos Argentinos - considerándose un tipo "
    "de cambio consignado de 1050,500000 asciende a: $ 89292500,00\n"
)


def test_factura_en_dolares_del_comprobante_en_linea():
    f = extraer_de_texto(AFIP_C_DOLARES)
    assert f.total == Decimal("85000.00") and f.neto_gravado == Decimal("85000.00")
    assert f.moneda == "USD" and f.cotizacion == Decimal("1050.5")
    _sin_problemas(f)


def test_moneda_en_el_encabezado_con_importes_sin_simbolo():
    texto = SISTEMA_GESTION.replace("Fecha: 05/03/2026", "Fecha: 05/03/2026\nMoneda: Dólares Cotización: 1.050,50")
    texto = texto.replace("$ ", "")
    f = extraer_de_texto(texto)
    assert (f.moneda, f.cotizacion, f.total) == ("USD", Decimal("1050.5"), Decimal("1210.00"))


def test_factura_en_dolares_sin_cotizacion_queda_para_revisar():
    f = extraer_de_texto(AFIP_C.replace("$ ", "U$S "))
    assert f.moneda == "USD" and f.cotizacion is None
    assert any("Arreglo" in p and "cotización" in p for p in validar(f)), validar(f)


def test_moneda_y_cotizacion_pasan_por_el_registro():
    f = Factura.desde_dict(_factura(1, "10.00", moneda="USD", cotizacion=Decimal("1050.123456")).a_dict())
    assert (f.moneda, f.cotizacion) == ("USD", Decimal("1050.123456"))
    assert Factura.desde_dict({"numero": "1"}).moneda == "ARS"


# ---------------------------------------------------------------- PDF de varias páginas
def _pdf(ruta, paginas: list[str]):
    c = canvas.Canvas(str(ruta), pagesize=A4)
    for texto in paginas:
        y = 800
        for linea in texto.splitlines():
            c.drawString(40, y, linea)
            y -= 14
        c.showPage()
    c.save()
    return ruta


PAGINA_1 = AFIP_A.split("Otros Tributos")[0].replace("Pág. 1/3", "") + "Pág. 1/2\n"
PAGINA_2 = "ORIGINAL\n" + "Otros Tributos" + AFIP_A.split("Otros Tributos", 1)[1].replace("Pág. 1/3", "Pág. 2/2")


def test_factura_de_dos_paginas_con_duplicado(tmp_path):
    copia = [p.replace("ORIGINAL", "DUPLICADO") for p in (PAGINA_1, PAGINA_2)]
    f, _ = extraer_pdf(_pdf(tmp_path / "larga.pdf", [PAGINA_1, PAGINA_2] + copia))
    assert f.numero_completo == "A-00002-00000123" and f.total == Decimal("150020.00")
    assert f.percepciones == Decimal("2500.00")
    _sin_problemas(f)


def test_pdf_con_varias_facturas_juntas_queda_para_revisar(tmp_path):
    otra = AFIP_C.replace("76111222333444", "76111222333555").replace("00000077", "00000078")
    ruta = _pdf(tmp_path / "todas_juntas.pdf", [AFIP_C, otra])
    f = Procesador(Config(registro_path=tmp_path / "r.json")).procesar_archivo(ruta)
    assert f.estado == "revisar"
    assert any("2 comprobantes" in o and "Arreglo" in o for o in f.observaciones), f.observaciones


# ---------------------------------------------------------------- lo que el modelo configura mal
def test_etiqueta_nueva_con_parentesis_de_captura_igual_funciona(monkeypatch):
    etiquetas = dict(extractor_reglas.ETIQUETAS_IMPORTE)
    etiquetas["total"] = [r"(Monto|Importe) final"] + etiquetas["total"]
    monkeypatch.setattr(extractor_reglas, "ETIQUETAS_IMPORTE", etiquetas)
    f = extraer_de_texto(SISTEMA_GESTION.replace("Total a pagar:", "Monto final:"))
    assert f.total == Decimal("1210.00")


def test_clave_mal_escrita_en_etiquetas_dice_el_arreglo():
    with pytest.raises(ValueError) as error:
        revisar_etiquetas({"iva21": [r"IVA 21%"]})
    assert "Arreglo: cambiá 'iva21' por 'iva_21'" in str(error.value)


def test_etiqueta_que_no_es_una_lista_dice_el_arreglo():
    with pytest.raises(ValueError) as error:
        revisar_etiquetas({"total": r"Total final"})
    assert "Arreglo: poné \"total\": [r'Total final']" in str(error.value)


def test_etiqueta_con_expresion_invalida_dice_el_arreglo():
    with pytest.raises(ValueError) as error:
        revisar_etiquetas({"iva_21": [r"IVA (21%"]})
    assert r"Arreglo: poné r'IVA \(21%'" in str(error.value)


def test_columna_mal_escrita_dice_el_arreglo():
    with pytest.raises(ValueError) as error:
        revisar_columnas([("cuit_emisr", "CUIT", "cuit")])
    assert "Arreglo: cambiá 'cuit_emisr' por 'cuit_emisor'" in str(error.value)
    with pytest.raises(ValueError) as error:
        revisar_columnas([("total", "Total", "numero")])
    assert "Arreglo: cambiá 'numero' por 'importe'" in str(error.value)
    with pytest.raises(ValueError) as error:
        revisar_columnas([("total", "Total")])
    assert "(clave, título, tipo)" in str(error.value)


def test_la_configuracion_que_viene_en_el_plano_es_valida():
    revisar_etiquetas()
    revisar_columnas()


def test_campo_nuevo_que_falta_en_el_modelo_dice_donde_agregarlo():
    with pytest.raises(ValueError) as error:
        revisar_etiquetas({"impuestos_municipales": [r"Tasa municipal"]})
    assert 'agregá impuestos_municipales: Decimal = Decimal("0.00") a la clase Factura' in str(error.value)
    with pytest.raises(ValueError) as error:
        revisar_etiquetas({"cae": [r"CAE"]})
    assert 'agregá "cae", a CAMPOS_IMPORTE en facturas/modelo.py' in str(error.value)


def test_etiqueta_propia_de_percepciones_del_cliente(monkeypatch):
    etiquetas = dict(extractor_reglas.ETIQUETAS_IMPORTE, percepciones=[r"Otros cargos"])
    monkeypatch.setattr(extractor_reglas, "ETIQUETAS_IMPORTE", etiquetas)
    f = extraer_de_texto(_con_percepcion("Otros cargos: 30,00"))
    assert f.percepciones == Decimal("30.00")

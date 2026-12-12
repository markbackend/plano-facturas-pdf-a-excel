"""Textos como los que saca pdfplumber de facturas reales (no generadas con reportlab).

Formato del comprobante en línea de AFIP/ARCA (RG 1415 y RG 4291): "COD. 01", "Punto de Venta: 00002 Comp. Nro:
00000123", CUIT sin guiones, importes sin separador de miles ("1210,00"), "IVA 10.5%" con punto, el cuadro de
"Otros Tributos" mezclado en los mismos renglones que los totales, "CAE N°:" y "Fecha de Vto. de CAE:". Desde la
RG 5614 (Ley 27.743) las facturas B traen además "IVA Contenido" y "Otros Impuestos Nacionales Indirectos".
También variantes de sistemas de gestión (Tango, Xubio, Colppy y similares): "Total:" o "Total a pagar:",
"C.A.E. Nro.:", "Fecha:" sola, el importe en el renglón de abajo, espacios duros y saltos de Windows.
Los datos son ficticios; los CUIT tienen dígito verificador válido.
"""

from datetime import date
from decimal import Decimal

from facturas.extractor_reglas import extraer_de_texto
from facturas.validaciones import validar

AFIP_A = """ORIGINAL
EL SOL DISTRIBUCIONES S.A. A FACTURA
COD. 01
Punto de Venta: 00002 Comp. Nro: 00000123
Razón Social: EL SOL DISTRIBUCIONES S.A. Fecha de Emisión: 05/03/2026
Domicilio Comercial: Av. San Martín 1234 - Mendoza CUIT: 30712345671
Ingresos Brutos: 0712345671
Condición frente al IVA: IVA Responsable Inscripto Fecha de Inicio de Actividades: 01/01/2015
Período Facturado Desde: 01/03/2026 Hasta: 31/03/2026 Fecha de Vto. para el pago: 15/03/2026
CUIT: 30709876542 Apellido y Nombre / Razón Social: COMERCIAL NORTE S.R.L.
Condición frente al IVA: IVA Responsable Inscripto Domicilio Comercial: Belgrano 55 - Godoy Cruz
Condición de venta: Cuenta Corriente
Código Producto / Servicio Cantidad U. Medida Precio Unit. % Bonif Subtotal Alícuota IVA Subtotal c/IVA
001 Yerba mate 1 kg 100,00 unidades 1000,00 0,00 100000,00 21% 121000,00
002 Harina 000 50,00 unidades 480,00 0,00 24000,00 10.5% 26520,00
Otros Tributos
Descripción Detalle Alíc. % Importe
Per./Ret. de Impuesto a las Ganancias 0,00 Importe Neto Gravado: $ 124000,00
Per./Ret. de IVA 0,00 IVA 27%: $ 0,00
Per./Ret. Ingresos Brutos Mendoza 2,00 2500,00 IVA 21%: $ 21000,00
Impuestos Internos 0,00 IVA 10.5%: $ 2520,00
Impuestos Municipales 0,00 IVA 5%: $ 0,00
IVA 2.5%: $ 0,00
IVA 0%: $ 0,00
Importe Otros Tributos: $ 2500,00 Importe Otros Tributos: $ 2500,00
Importe Total: $ 150020,00
Pág. 1/3
Comprobante Autorizado CAE N°: 76123456789012
Esta Administración Federal no se responsabiliza por los datos ingresados en el detalle de la operación
Fecha de Vto. de CAE: 15/03/2026
"""

AFIP_B_TRANSPARENCIA = """ORIGINAL
B
FACTURA
COD. 006
Punto de Venta: 00005 Comp. Nro: 00004567
Razón Social: LOS ANDES REPUESTOS S.R.L. Fecha de Emisión: 10/02/2026
Domicilio Comercial: Ruta 40 km 3 - San Juan CUIT: 30715554441
Condición frente al IVA: IVA Responsable Inscripto
DNI: 25123456 Apellido y Nombre / Razón Social: GARCIA JUAN
Condición frente al IVA: Consumidor Final
Condición de venta: Contado
Subtotal: $ 60500,00
Importe Otros Tributos: $ 0,00
Importe Total: $ 60500,00
Régimen de Transparencia Fiscal al Consumidor (Ley 27.743)
IVA Contenido: $ 10500,00
Otros Impuestos Nacionales Indirectos: $ 0,00
CAE N°: 76987654321098
Fecha de Vto. de CAE: 20/02/2026
"""

AFIP_C = """ORIGINAL
C
FACTURA
COD. 011
Punto de Venta: 00001 Comp. Nro: 00000077
Razón Social: PEREZ MARIA LAURA Fecha de Emisión: 28/02/2026
CUIT: 27331234562
Condición frente al IVA: Responsable Monotributo
CUIT: 30712345671 Apellido y Nombre / Razón Social: EL SOL DISTRIBUCIONES S.A.
Subtotal: $ 85000,00
Importe Otros Tributos: $ 0,00
Importe Total: $ 85000,00
CAE N°: 76111222333444
Fecha de Vto. de CAE: 10/03/2026
"""


def _sin_problemas(f):
    assert validar(f) == [], validar(f)


def test_comprobante_en_linea_afip_factura_a():
    f = extraer_de_texto(AFIP_A)
    assert (f.tipo, f.codigo, f.punto_venta, f.numero) == ("A", "001", "00002", "00000123")
    assert f.fecha == date(2026, 3, 5)
    assert (f.cuit_emisor, f.cuit_receptor) == ("30712345671", "30709876542")
    assert f.razon_social_emisor == "EL SOL DISTRIBUCIONES S.A."
    assert f.razon_social_receptor == "COMERCIAL NORTE S.R.L."
    assert f.neto_gravado == Decimal("124000.00")
    assert (f.iva_21, f.iva_10_5, f.iva_27) == (Decimal("21000.00"), Decimal("2520.00"), Decimal("0.00"))
    assert f.percepciones == Decimal("2500.00") and f.total == Decimal("150020.00")
    assert f.cae == "76123456789012" and f.vencimiento_cae == date(2026, 3, 15)
    _sin_problemas(f)


def test_factura_b_con_transparencia_fiscal_no_se_toma_como_iva_discriminado():
    f = extraer_de_texto(AFIP_B_TRANSPARENCIA)
    assert (f.tipo, f.codigo, f.punto_venta, f.numero) == ("B", "006", "00005", "00004567")
    assert f.iva_total == 0 and f.neto_gravado == Decimal("60500.00") and f.total == Decimal("60500.00")
    assert f.percepciones == Decimal("0.00")
    _sin_problemas(f)


def test_factura_c_monotributo():
    f = extraer_de_texto(AFIP_C)
    assert (f.tipo, f.codigo, f.numero) == ("C", "011", "00000077")
    assert f.cuit_emisor == "27331234562" and f.cuit_receptor == "30712345671"
    assert f.total == Decimal("85000.00")
    _sin_problemas(f)


def test_saltos_de_windows_y_espacios_duros():
    texto = AFIP_C.replace("\n", "\r\n").replace("Importe Total: $ ", "Importe Total: $ ")
    texto = texto.replace("CAE N°: ", "CAE  N°:  ")
    f = extraer_de_texto(texto)
    assert f.total == Decimal("85000.00") and f.cae == "76111222333444"
    _sin_problemas(f)


SISTEMA_GESTION = """FACTURA A
Nº 0003-00012345
Fecha: 05/03/2026
Razón Social: EL SOL DISTRIBUCIONES S.A.
C.U.I.T. N°: 30-71234567-1
Fecha de inicio de actividades: 01/01/2015
Cliente: COMERCIAL NORTE S.R.L.
CUIT/CUIL: 30-70987654-2
Neto Gravado: $ 1.000,00
I.V.A. 21 %: $ 210,00
Total a pagar: $ 1.210,00
C.A.E. Nro.: 76123456789012
Fecha Vto. C.A.E.: 15/03/2026
"""


def test_sistema_de_gestion_con_otras_etiquetas():
    f = extraer_de_texto(SISTEMA_GESTION)
    assert (f.tipo, f.punto_venta, f.numero) == ("A", "00003", "00012345")
    assert f.fecha == date(2026, 3, 5)
    assert (f.cuit_emisor, f.cuit_receptor) == ("30712345671", "30709876542")
    assert f.iva_21 == Decimal("210.00") and f.total == Decimal("1210.00")
    assert f.cae == "76123456789012" and f.vencimiento_cae == date(2026, 3, 15)
    _sin_problemas(f)


def test_importe_en_el_renglon_de_abajo():
    """Hay PDF de dos columnas donde pdfplumber deja la etiqueta sola y el importe abajo."""
    texto = AFIP_C.replace("Importe Total: $ 85000,00", "Importe Total:\n$ 85.000,00")
    f = extraer_de_texto(texto)
    assert f.total == Decimal("85000.00")
    _sin_problemas(f)


def test_numero_de_comprobante_como_numero():
    texto = SISTEMA_GESTION.replace("Nº 0003-00012345", "Número: 0003-00012345")
    f = extraer_de_texto(texto)
    assert (f.punto_venta, f.numero) == ("00003", "00012345")


def test_fechas_con_dia_de_un_digito_y_anio_corto():
    texto = SISTEMA_GESTION.replace("Fecha: 05/03/2026", "Fecha: 5/3/2026").replace(
        "Fecha Vto. C.A.E.: 15/03/2026", "Fecha Vto. C.A.E.: 15-03-26")
    f = extraer_de_texto(texto)
    assert f.fecha == date(2026, 3, 5) and f.vencimiento_cae == date(2026, 3, 15)


def test_fecha_sola_no_toma_la_de_inicio_de_actividades():
    texto = SISTEMA_GESTION.replace("Fecha: 05/03/2026\n", "").replace(
        "Fecha de inicio de actividades: 01/01/2015\n", "Fecha de inicio de actividades: 01/01/2015\nFecha: 06/03/2026\n")
    assert extraer_de_texto(texto).fecha == date(2026, 3, 6)


def test_total_solo_y_total_en_mayusculas():
    for etiqueta in ("Total:", "TOTAL", "Total Factura:", "Importe total:"):
        texto = SISTEMA_GESTION.replace("Total a pagar:", etiqueta)
        assert extraer_de_texto(texto).total == Decimal("1210.00"), etiqueta


def test_iva_con_parentesis_y_coma():
    texto = SISTEMA_GESTION.replace("I.V.A. 21 %: $ 210,00", "IVA (21,00%): 210,00")
    assert extraer_de_texto(texto).iva_21 == Decimal("210.00")


def test_iva_contenido_no_cuenta_como_iva_en_factura_a():
    """'IVA Contenido' es informativo (Ley 27.743): no tiene que sumarse a la factura."""
    texto = SISTEMA_GESTION + "IVA Contenido: $ 210,00\n"
    f = extraer_de_texto(texto)
    assert f.iva_21 == Decimal("210.00") and f.iva_total == Decimal("210.00")
    _sin_problemas(f)

"""Extracción por reglas (pdfplumber + expresiones regulares) de facturas electrónicas AFIP."""

from __future__ import annotations

import difflib
import logging
import re
import unicodedata
from dataclasses import fields
from decimal import Decimal
from pathlib import Path

import pdfplumber

from . import cuit as cuit_util
from .importes import parse_fecha, parse_importe
from .modelo import CAMPOS_IMPORTE, CODIGOS_AFIP, Factura

log = logging.getLogger(__name__)


class ErrorLectura(Exception):
    """El archivo no se pudo abrir como PDF."""


# Páginas que son copias (AFIP genera ORIGINAL / DUPLICADO / TRIPLICADO en el mismo PDF)
RE_COPIA = re.compile(r"^\s*(DUPLICADO|TRIPLICADO|CUADRUPLICADO)\s*$", re.M | re.I)

FLAGS = re.I
# Solo espacios horizontales: el importe tiene que estar en la misma línea que la etiqueta
# El símbolo de moneda es opcional: $, U$S, USD, US$, EUR o €
MONEDA = r"(?:U\$[SD]|US\$|USD|EUR|€|\$)?"
IMPORTE = r"[ \t]*:?[ \t]*" + MONEDA + r"[ \t]*(\(?-?\d[\d.,]*\)?)"
FECHA = r"(\d{1,2}[/.-]\d{1,2}[/.-](?:\d{4}|\d{2}))(?!\d)"

RE_CODIGO = re.compile(r"C[OÓ]D(?:IGO)?\.?\s*(?:N[°ºo]\.?)?\s*:?\s*0*(\d{1,3})\b", FLAGS)
FCE = r"FACTURA\s+DE\s+CR[EÉ]DITO\s+ELECTR[OÓ]NICA(?:\s+MiPyMEs?)?(?:\s*\(FCE\))?"
RE_LETRA_FACTURA = re.compile(
    r"\b(?:" + FCE + r"|FACTURA|NOTA\s+DE\s+CR[EÉ]DITO|NOTA\s+DE\s+D[EÉ]BITO)\s+([ABCME])\b", FLAGS)
RE_LETRA_SOLA = re.compile(r"^\s*([ABCME])\s*$", re.M)
RE_COMPROBANTE = re.compile(
    r"\b(FACTURA\s+DE\s+CR[EÉ]DITO\s+ELECTR[OÓ]NICA|FACTURA|NOTA\s+DE\s+CR[EÉ]DITO|NOTA\s+DE\s+D[EÉ]BITO)\b", FLAGS)

RE_NUMERO = [
    # "Punto de Venta: 00003 Comp. Nro: 00001234"
    re.compile(
        r"Punto\s+de\s+Venta\s*:?\s*(\d{1,5})\s+Comp(?:robante)?\.?\s*N(?:ro|[°º]|úmero|umero)\.?\s*:?\s*(\d{1,8})",
        FLAGS,
    ),
    # "Punto de Venta: Comp. Nro: 00003 00001234" (columnas mezcladas al extraer)
    re.compile(
        r"Punto\s+de\s+Venta\s*:?\s*Comp(?:robante)?\.?\s*N(?:ro|[°º]|úmero|umero)\.?\s*:?\s*(\d{1,5})\s+(\d{1,8})",
        FLAGS,
    ),
    # "N° 0003-00001234"
    re.compile(r"N(?:ro|[°º]|úmero|umero)\.?\s*:?\s*(\d{4,5})\s*-\s*(\d{8})\b", FLAGS),
]
RE_FECHA_EMISION = re.compile(r"Fecha\s+(?:de\s+)?Emisi[oó]n\s*:?\s*" + FECHA, FLAGS)
# "Fecha: 05/03/2026" sola (sistemas de gestión). No toma "Fecha de inicio...", "Fecha Vto..." ni "Fecha de Vto...".
RE_FECHA_SOLA = re.compile(r"(?<![\w.])Fecha\s*:\s*" + FECHA, FLAGS)
RE_CUIT = re.compile(
    r"C\.?U\.?I\.?T\.?(?:\s*/\s*C\.?U\.?I\.?L\.?)?\s*(?:N(?:ro|[°º])\.?)?\s*:?\s*(\d{2}-?\d{8}-?\d)\b", FLAGS
)
RE_RAZON_RECEPTOR = re.compile(
    r"(?:Apellido\s+y\s+Nombre\s*/\s*Raz[oó]n\s+Social|Se[ñn]or(?:es)?|Cliente)\s*:\s*(.+)", FLAGS
)
RE_RAZON = re.compile(r"Raz[oó]n\s+Social\s*:\s*(.+)", FLAGS)
RE_CORTE = re.compile(
    r"\s+(?:Fecha\s+de|C\.?U\.?I\.?T|Domicilio|Punto\s+de\s+Venta|Comp\.?\s*Nro|Condici[oó]n|"
    r"Ingresos\s+Brutos|DNI|Apellido\s+y\s+Nombre)\b.*$",
    FLAGS,
)
RE_CAE = re.compile(r"\bC\.?A\.?E\.?\s*(?:N(?:ro|[°ºo])\.?)?\s*:?\s*(\d{14})\b", FLAGS)
RE_VTO_CAE = re.compile(
    r"(?:Fecha\s+de\s+)?V(?:to|encimiento)\.?\s*(?:de(?:l)?\s+)?C\.?A\.?E\.?\s*:?\s*" + FECHA, FLAGS
)

# "IVA 21%", "I.V.A. 21 %", "IVA (21,00%)". "IVA Contenido" (Ley 27.743) es informativo y no entra.
IVA = r"\bI\.?V\.?A\.?\s*\(?\s*"

ETIQUETAS_IMPORTE = {
    "neto_gravado": [r"(?:Importe\s+)?Neto\s+Gravado", r"Subtotal"],
    "no_gravado": [r"(?:Importe\s+)?No\s+Gravado"],
    "exento": [r"(?:Importe\s+)?Exento"],
    "iva_27": [IVA + r"27(?:[.,]0+)?\s*%\s*\)?"],
    "iva_21": [IVA + r"21(?:[.,]0+)?\s*%\s*\)?"],
    "iva_10_5": [IVA + r"10[.,]50*\s*%\s*\)?"],
    "iva_otros": [IVA + r"(?:2[.,]50*|5(?:[.,]0+)?)\s*%\s*\)?"],
    "total": [r"Importe\s+Total", r"\bTotal\s+(?:a\s+pagar|factura|comprobante|general)", r"\bTOTAL"],
}
RE_OTROS_TRIBUTOS = re.compile(r"Importe\s+Otros\s+Tributos" + IMPORTE, FLAGS)
# Sin "Importe Otros Tributos" se suman los renglones de percepciones e impuestos internos
RE_PERCEPCION = re.compile(
    r"\b(?:Percepci[oó]n(?:es)?|Percep\.|Perc\.|Impuestos?\s+Internos|Imp\.\s*Internos)", FLAGS)
RE_TOTAL_PERCEPCIONES = re.compile(r"\bTotal\s+(?:de\s+)?(?:Percepci[oó]n(?:es)?|Percep\.|Perc\.)", FLAGS)
RE_AGENTE = re.compile(r"\bAg(?:ente|\.)\s+de\s+(?:Percepci|Perc)", FLAGS)
# Un importe con 2 decimales que no sea una alícuota ("3,00%") ni parte de otro número ("RG 2408", "901-123")
RE_MONTO = re.compile(r"(?<![\d.,])(-?\d[\d.]*,\d{2}|-?\d[\d,]*\.\d{2})(?![\d.,%]|\s*%)")

# Moneda: "Moneda: Dólares", importes con U$S/USD/EUR, o el renglón de ARCA "tipo de cambio consignado de 1050,500000"
RE_MONEDA = re.compile(r"\bMoneda\s*:?\s*(D[oó]lar|U\$[SD]|US\$|USD|DOL|Euro|EUR|060|Peso|PES|ARS|\$)", FLAGS)
RE_USD = re.compile(r"(?:U\$[SD]|US\$|\bUSD)[ \t]*-?\d", FLAGS)
RE_EUR = re.compile(r"(?:€|\bEUR)[ \t]*-?\d", FLAGS)
RE_COTIZACION = re.compile(
    r"(?:Tipo\s+de\s+cambio(?:\s+consignado)?(?:\s+de)?|Cotizaci[oó]n(?:\s+de\s+la\s+moneda)?)\s*:?\s*\$?\s*(\d[\d.,]*\d)",
    FLAGS,
)


def leer_texto_pdf(ruta: str | Path) -> str:
    """Devuelve el texto del PDF (sin las páginas DUPLICADO/TRIPLICADO). Puede ser '' si es escaneado."""
    try:
        with pdfplumber.open(str(ruta)) as pdf:
            textos = [(pagina.extract_text() or "") for pagina in pdf.pages]
    except Exception as exc:  # pdfplumber/pdfminer lanzan varios tipos distintos
        raise ErrorLectura(f"No se pudo abrir el PDF: {type(exc).__name__}: {exc}") from exc
    if not textos:
        raise ErrorLectura("El PDF no tiene páginas")
    originales = [t for t in textos if not RE_COPIA.search(t)]
    return "\n".join(originales or textos)


# La etiqueta sola al final del renglón y el importe solo en el renglón siguiente (PDF de dos columnas)
IMPORTE_ABAJO = r"[ \t]*:?[ \t]*\$?[ \t]*\n[ \t]*\$?[ \t]*(\(?-?\d[\d.,]*\)?)[ \t]*$"


def normalizar_texto(texto: str) -> str:
    """Saltos de Windows, espacios duros y espacios repetidos que dejan algunos PDF."""
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")
    texto = re.sub(r"[\u00a0\u2007\u202f\u2009]", " ", texto)
    return re.sub(r"[ \t]{2,}", " ", texto)


def _ultimo_importe(texto: str, etiquetas: list[str]) -> Decimal | None:
    """Busca la última aparición de cada etiqueta (el bloque de totales suele estar al final)."""
    for etiqueta in etiquetas:
        coincidencias = list(re.finditer(etiqueta + IMPORTE, texto, FLAGS)) or list(
            re.finditer(etiqueta + IMPORTE_ABAJO, texto, FLAGS | re.M))
        for m in reversed(coincidencias):
            # El importe es siempre el último grupo (si la etiqueta tiene paréntesis propios, no molestan)
            valor = parse_importe(m.group(m.re.groups))
            if valor is not None:
                return valor
    return None


def _percepciones(texto: str) -> Decimal:
    """Suma los renglones de percepciones; si hay un "Total percepciones", usa solo ese."""
    renglones = [linea for linea in texto.splitlines() if RE_PERCEPCION.search(linea) and not RE_AGENTE.search(linea)]
    totales = [linea for linea in renglones if RE_TOTAL_PERCEPCIONES.search(linea)]
    suma = Decimal("0.00")
    for linea in totales[-1:] or renglones:
        etiqueta = (RE_TOTAL_PERCEPCIONES.search(linea) if totales else None) or RE_PERCEPCION.search(linea)
        m = RE_MONTO.search(linea, etiqueta.end())
        if m:
            suma += parse_importe(m.group(1)) or Decimal("0.00")
    return suma


def _moneda(texto: str) -> tuple[str, Decimal | None]:
    m = RE_MONEDA.search(texto)
    if m:
        nombre = m.group(1).upper()
        moneda = "USD" if nombre[:1] in "DU" else "EUR" if nombre[:1] in "E0" else "ARS"
    else:
        moneda = "USD" if RE_USD.search(texto) else "EUR" if RE_EUR.search(texto) else "ARS"
    if moneda == "ARS":
        return moneda, None
    m = RE_COTIZACION.search(texto)
    cotizacion = parse_importe(m.group(1), decimales=6) if m else None
    return moneda, cotizacion if cotizacion and cotizacion > 0 else None


def _sin_acentos(valor: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", valor) if unicodedata.category(c) != "Mn")


def _limpiar_razon(valor: str) -> str:
    return RE_CORTE.sub("", valor).strip(" :-\t")


def extraer_de_texto(texto: str) -> Factura:
    """Aplica las reglas sobre el texto. No valida: solo completa lo que encuentra."""
    f = Factura()
    texto = normalizar_texto(texto)

    # Tipo y código de comprobante
    m = RE_CODIGO.search(texto)
    if m and int(m.group(1)) in CODIGOS_AFIP:
        codigo = int(m.group(1))
        f.comprobante, f.tipo = CODIGOS_AFIP[codigo]
        f.codigo = f"{codigo:03d}"
    else:
        m = RE_LETRA_FACTURA.search(texto) or RE_LETRA_SOLA.search(texto)
        if m:
            f.tipo = m.group(1).upper()
        m = RE_COMPROBANTE.search(texto)
        if m:
            f.comprobante = _sin_acentos(re.sub(r"\s+", " ", m.group(1).upper()))

    # Punto de venta y número
    for patron in RE_NUMERO:
        m = patron.search(texto)
        if m:
            f.punto_venta = m.group(1).zfill(5)
            f.numero = m.group(2).zfill(8)
            break

    m = RE_FECHA_EMISION.search(texto) or RE_FECHA_SOLA.search(texto)
    if m:
        f.fecha = parse_fecha(m.group(1))

    # CUIT: el primero que aparece es el del emisor, el siguiente distinto es el del receptor
    cuits: list[str] = []
    for crudo in RE_CUIT.findall(texto):
        numero = cuit_util.normalizar(crudo)
        if numero not in cuits:
            cuits.append(numero)
    if cuits:
        f.cuit_emisor = cuits[0]
    if len(cuits) > 1:
        f.cuit_receptor = cuits[1]

    # Razón social
    m = RE_RAZON_RECEPTOR.search(texto)
    if m:
        f.razon_social_receptor = _limpiar_razon(m.group(1))
    for linea in texto.splitlines():
        if re.search(r"Apellido\s+y\s+Nombre", linea, FLAGS):
            continue
        m = RE_RAZON.search(linea)
        if m:
            f.razon_social_emisor = _limpiar_razon(m.group(1))
            break

    # Importes
    for campo, etiquetas in ETIQUETAS_IMPORTE.items():
        valor = _ultimo_importe(texto, etiquetas)
        if valor is not None:
            setattr(f, campo, valor)

    m = RE_OTROS_TRIBUTOS.findall(texto)
    if "percepciones" in ETIQUETAS_IMPORTE and f.percepciones:
        pass  # el cliente tiene su propia etiqueta de percepciones y ya se leyó
    elif m:
        f.percepciones = parse_importe(m[-1]) or Decimal("0.00")
    else:
        f.percepciones = _percepciones(texto)
    f.moneda, f.cotizacion = _moneda(texto)

    # CAE
    m = RE_CAE.search(texto)
    if m:
        f.cae = m.group(1)
    m = RE_VTO_CAE.search(texto)
    if m:
        f.vencimiento_cae = parse_fecha(m.group(1))

    log.debug("Reglas extrajeron %s", f.numero_completo or "(sin número)")
    return f


def contar_comprobantes(texto: str) -> list[str]:
    """CAE distintos del texto. Más de uno = el PDF trae varias facturas juntas."""
    return list(dict.fromkeys(RE_CAE.findall(normalizar_texto(texto))))


def extraer_pdf(ruta: str | Path) -> tuple[Factura, str]:
    """Lee el PDF y aplica las reglas. Devuelve (factura, texto)."""
    texto = leer_texto_pdf(ruta)
    return extraer_de_texto(texto) if texto.strip() else Factura(), texto


def revisar_etiquetas(etiquetas: dict | None = None) -> None:
    """Revisa ETIQUETAS_IMPORTE al importar el módulo. Si algo está mal, dice el renglón exacto a poner."""
    etiquetas = ETIQUETAS_IMPORTE if etiquetas is None else etiquetas
    errores: list[str] = []
    for campo, patrones in etiquetas.items():
        if campo not in CAMPOS_IMPORTE:
            parecido = difflib.get_close_matches(str(campo), CAMPOS_IMPORTE, n=1, cutoff=0.5)
            if campo in {c.name for c in fields(Factura)}:
                arreglo = f'agregá "{campo}", a CAMPOS_IMPORTE en facturas/modelo.py'
            elif parecido:
                arreglo = f"cambiá '{campo}' por '{parecido[0]}'"
            else:
                arreglo = (f'agregá {campo}: Decimal = Decimal("0.00") a la clase Factura y "{campo}", '
                           f"a CAMPOS_IMPORTE, los dos en facturas/modelo.py")
            errores.append(f"ETIQUETAS_IMPORTE: '{campo}' no es un campo de importe. Arreglo: {arreglo}")
            continue
        if isinstance(patrones, str):
            errores.append(f"ETIQUETAS_IMPORTE['{campo}'] tiene que ser una lista. Arreglo: poné \"{campo}\": [r'{patrones}'],")
            continue
        for patron in patrones:
            try:
                re.compile(patron + IMPORTE, FLAGS)
            except re.error as exc:
                literal = re.escape(patron).replace("\\ ", " ")
                errores.append(
                    f"ETIQUETAS_IMPORTE['{campo}']: r'{patron}' no es una expresión válida ({exc}). "
                    f"Arreglo: poné r'{literal}' (paréntesis y puntos con barra adelante)"
                )
    if errores:
        raise ValueError("Error en facturas/extractor_reglas.py:\n" + "\n".join(errores))


revisar_etiquetas()

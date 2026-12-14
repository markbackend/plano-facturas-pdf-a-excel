"""Modelo de datos de una factura y conversión a/desde dict (JSON)."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import date
from decimal import Decimal

from .importes import parse_fecha, parse_importe

CAMPOS_IMPORTE = (
    "neto_gravado",
    "no_gravado",
    "exento",
    "iva_21",
    "iva_10_5",
    "iva_27",
    "iva_otros",
    "percepciones",
    "total",
)
CAMPOS_FECHA = ("fecha", "vencimiento_cae")

# Código de comprobante AFIP -> (comprobante, letra)
CODIGOS_AFIP = {
    1: ("FACTURA", "A"),
    2: ("NOTA DE DEBITO", "A"),
    3: ("NOTA DE CREDITO", "A"),
    6: ("FACTURA", "B"),
    7: ("NOTA DE DEBITO", "B"),
    8: ("NOTA DE CREDITO", "B"),
    11: ("FACTURA", "C"),
    12: ("NOTA DE DEBITO", "C"),
    13: ("NOTA DE CREDITO", "C"),
    51: ("FACTURA", "M"),
    52: ("NOTA DE DEBITO", "M"),
    53: ("NOTA DE CREDITO", "M"),
    4: ("RECIBO", "A"),
    9: ("RECIBO", "B"),
    15: ("RECIBO", "C"),
    19: ("FACTURA", "E"),
    20: ("NOTA DE DEBITO", "E"),
    21: ("NOTA DE CREDITO", "E"),
    # Factura de Crédito Electrónica MiPyME (FCE)
    201: ("FACTURA DE CREDITO ELECTRONICA", "A"),
    202: ("NOTA DE DEBITO ELECTRONICA", "A"),
    203: ("NOTA DE CREDITO ELECTRONICA", "A"),
    206: ("FACTURA DE CREDITO ELECTRONICA", "B"),
    207: ("NOTA DE DEBITO ELECTRONICA", "B"),
    208: ("NOTA DE CREDITO ELECTRONICA", "B"),
    211: ("FACTURA DE CREDITO ELECTRONICA", "C"),
    212: ("NOTA DE DEBITO ELECTRONICA", "C"),
    213: ("NOTA DE CREDITO ELECTRONICA", "C"),
}
TIPOS = ("A", "B", "C", "M", "E")
MONEDAS = ("ARS", "USD", "EUR")

ESTADO_OK = "ok"
ESTADO_REVISAR = "revisar"
ESTADO_ERROR = "error"


@dataclass
class Factura:
    archivo: str = ""
    hash: str = ""
    comprobante: str = ""  # FACTURA, NOTA DE CREDITO, NOTA DE DEBITO
    tipo: str = ""  # A, B, C, M o E
    codigo: str = ""  # código AFIP con 3 dígitos: 001, 006, 011...
    punto_venta: str = ""  # 5 dígitos
    numero: str = ""  # 8 dígitos
    fecha: date | None = None
    cuit_emisor: str = ""
    razon_social_emisor: str = ""
    cuit_receptor: str = ""
    razon_social_receptor: str = ""
    neto_gravado: Decimal = Decimal("0.00")  # en B y C: subtotal (el IVA no se discrimina)
    no_gravado: Decimal = Decimal("0.00")
    exento: Decimal = Decimal("0.00")
    iva_21: Decimal = Decimal("0.00")
    iva_10_5: Decimal = Decimal("0.00")
    iva_27: Decimal = Decimal("0.00")
    iva_otros: Decimal = Decimal("0.00")  # 5% y 2,5%
    percepciones: Decimal = Decimal("0.00")  # "Importe Otros Tributos" (percepciones IIBB, IVA, etc.)
    total: Decimal | None = None
    moneda: str = "ARS"  # ARS, USD o EUR (los importes quedan en la moneda de la factura)
    cotizacion: Decimal | None = None  # tipo de cambio a pesos; None si es en pesos
    cae: str = ""
    vencimiento_cae: date | None = None
    estado: str = ESTADO_REVISAR
    origen: str = "reglas"  # reglas | ia
    observaciones: list[str] = field(default_factory=list)
    enviado: bool = False
    procesado_el: str = ""

    @property
    def iva_total(self) -> Decimal:
        return self.iva_21 + self.iva_10_5 + self.iva_27 + self.iva_otros

    @property
    def es_nota_de_credito(self) -> bool:
        return self.comprobante.startswith("NOTA DE CREDITO")

    @property
    def signo(self) -> int:
        """-1 para notas de crédito (restan en los totales), 1 para el resto."""
        return -1 if self.es_nota_de_credito else 1

    @property
    def a_pesos(self) -> Decimal:
        """Factor para pasar los importes a pesos (la cotización, o 1 si es en pesos o no se sabe)."""
        return self.cotizacion if self.moneda != "ARS" and self.cotizacion else Decimal(1)

    @property
    def numero_completo(self) -> str:
        """Ej.: 'A-00003-00001234'."""
        if not (self.tipo and self.punto_venta and self.numero):
            return ""
        return f"{self.tipo}-{self.punto_venta}-{self.numero}"

    @property
    def clave(self) -> str:
        """Identifica el comprobante (para detectar la misma factura en dos PDF distintos)."""
        if not (self.cuit_emisor and self.numero_completo):
            return ""
        # Cada tipo de comprobante tiene su numeración: la NC A 2-123 no repite la Factura A 2-123
        if self.comprobante.startswith("NOTA DE"):
            clase = "NC" if self.es_nota_de_credito else "ND"
            return f"{self.cuit_emisor}|{clase}-{self.numero_completo}"
        return f"{self.cuit_emisor}|{self.numero_completo}"

    def a_dict(self) -> dict:
        """Dict serializable a JSON (fechas ISO, importes como float con 2 decimales)."""
        datos: dict = {}
        for campo in fields(self):
            valor = getattr(self, campo.name)
            if isinstance(valor, Decimal):
                valor = float(valor)
            elif isinstance(valor, date):
                valor = valor.isoformat()
            elif isinstance(valor, list):
                valor = list(valor)
            datos[campo.name] = valor
        datos["iva_total"] = float(self.iva_total)
        datos["numero_completo"] = self.numero_completo
        return datos

    @classmethod
    def desde_dict(cls, datos: dict) -> "Factura":
        nombres = {c.name for c in fields(cls)}
        limpio = {k: v for k, v in datos.items() if k in nombres}
        for campo in CAMPOS_IMPORTE:
            if campo in limpio:
                importe = parse_importe(limpio[campo])
                if importe is None and campo != "total":
                    importe = Decimal("0.00")
                limpio[campo] = importe
        if limpio.get("cotizacion") is not None:
            limpio["cotizacion"] = parse_importe(limpio["cotizacion"], decimales=6)
        if not limpio.get("moneda"):
            limpio.pop("moneda", None)
        for campo in CAMPOS_FECHA:
            if campo in limpio:
                limpio[campo] = parse_fecha(limpio[campo])
        if "observaciones" in limpio and not isinstance(limpio["observaciones"], list):
            limpio["observaciones"] = [str(limpio["observaciones"])]
        return cls(**limpio)

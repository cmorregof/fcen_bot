"""Registro de seguimiento de las solicitudes estudiantiles (Excel).

Pedido de la Vicedecanatura Académica: por área curricular y por programa,
cada solicitud con su fecha de ingreso, el acta del comité asesor que la
trató, la decisión del Consejo y el enlace al acto cuando fue aprobada; y un
tablero con las cifras por modalidad para el informe de fin de año.

Hay tres libros con la misma forma, que salen de la misma consulta: el de la
Facultad, el de un área curricular y el de un programa. Así las cifras de un
programa coinciden en los tres. No usa el modelo.

Reglas (docs/seguimiento-solicitudes.md):
- Una fila por caso de MemorIA, sin descartados. El año es el de la fecha de
  ingreso: la del correo o el formato leída en la ficha; si falta o es
  posterior al registro, la del registro (la misma regla de los indicadores).
- La decisión sale del acta del Consejo confirmada por una persona. Sin ella,
  «Pendiente de acta». La recomendación del comité no es una decisión.
- El enlace al acto (oficio o resolución) sale solo si el Consejo aprobó y el
  PDF firmado está archivado en Drive.
- El libro lleva nombres y documentos. Con `anonimo`, salen sin ellos.
"""

from __future__ import annotations

import io
import json
import statistics
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.worksheet.worksheet import Worksheet

from app.core import solicitudes
from app.core.conexion import Conexion
from app.core.programas import DIRECCIONES, PROGRAMAS
from app.schemas.caso import TITULOS_TIPO, EstadoCaso, Sentido, TipoSolicitud
from app.schemas.consejo import (
    ETIQUETA_SENTIDO_CONSEJO,
    NOMBRE_INSTANCIA,
    Instancia,
    SentidoConsejo,
)
from app.services import documentos
from app.services.drive import cliente as drive
from app.services.indicadores import _DE_CONFIG, _dia_local, _fecha
from app.services.notificaciones import NOMBRE_ACTO

MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FACULTAD = "Facultad de Ciencias Exactas y Naturales"
PENDIENTE_ACTA = "Pendiente de acta"
SIN_PROGRAMA = "sin_programa"
SIN_FICHA = "sin ficha (caso sin leer)"
RECOMENDACION = {
    Sentido.APROBAR: "Recomendar aprobar",
    Sentido.NO_APROBAR: "Recomendar no aprobar",
    Sentido.PENDIENTE: "Pendiente",
}
# Nombres de las hojas: Excel admite 31 caracteres.
NOMBRE_HOJA = {
    "ing_fisica": "Ing. Física",
    "ing_biologica": "Ing. Biológica",
    "mcf": "Maestría Física",
    "matematicas": "Matemáticas",
    "ciencias_computacion": "Ciencias de la Computación",
    "estadistica": "Estadística",
    "mcma": "Maestría Mat. Aplicada",
    "mecen": "MECEN",
    "esp_actuaria": "Esp. Actuaría y Finanzas",
    "esp_estadistica": "Esp. Estadística",
    "dcm": "Doctorado Matemáticas",
    SIN_PROGRAMA: "Sin programa",
}
MESES = (
    "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto",
    "Septiembre", "Octubre", "Noviembre", "Diciembre",
)  # fmt: skip


class AnoInvalido(ValueError):
    """El año pedido no se entiende."""


def ano_de(texto: str, hoy: date) -> int:
    texto = (texto or "").strip()
    if not texto:
        return hoy.year
    if not texto.isdigit() or not 2000 <= int(texto) <= 2100:
        raise AnoInvalido("Escriba el año con cuatro cifras, por ejemplo 2026.")
    return int(texto)


# ---------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Fila:
    caso_id: int
    direccion: str
    programa: str  # clave de PROGRAMAS o SIN_PROGRAMA
    ingreso: date
    estudiante: str
    documento: str
    tipos: tuple[str, ...]  # títulos de los trámites, el principal primero
    acta_comite: str = ""
    sesion: date | None = None
    solicitudes_acta: int | None = None
    oficio_consejo: str = ""
    enlace_acta_comite: str = ""
    recomendacion: str = RECOMENDACION[Sentido.PENDIENTE]
    instancia: str = ""
    acta_consejo: str = ""
    fecha_acta: date | None = None
    decision: str = PENDIENTE_ACTA
    texto_decision: str = ""
    enlace_acta_consejo: str = ""
    acto: str = ""
    numero_acto: str = ""
    fecha_expedicion: date | None = None
    enlace_acto: str = ""
    dias: int | None = None
    observacion: str = ""

    @property
    def modalidad(self) -> str:
        return self.tipos[0] if self.tipos else SIN_FICHA

    @property
    def otros(self) -> str:
        return " · ".join(self.tipos[1:])


def _ficha(texto: str | None) -> tuple[str, str, tuple[str, ...], date | None]:
    try:
        datos = json.loads(texto) if texto else None
    except ValueError:
        datos = None
    if not isinstance(datos, dict):
        return "", "", (), None
    titulos: list[str] = []
    for t in datos.get("tipos") or []:
        try:
            titulos.append(TITULOS_TIPO[TipoSolicitud(t)])
        except ValueError:
            titulos.append(TITULOS_TIPO[TipoSolicitud.OTRO])
    if not titulos:
        titulos.append(TITULOS_TIPO[TipoSolicitud.OTRO])
    return (
        str(datos.get("nombre_estudiante") or ""),
        str(datos.get("documento") or ""),
        tuple(dict.fromkeys(titulos)),
        _fecha(datos.get("fecha_solicitud")),
    )


def _instancia(
    acta: str | None, tipos: tuple[str, ...], config: solicitudes.ConfigSolicitudes
) -> str:
    if acta:
        try:
            return NOMBRE_INSTANCIA[Instancia(acta)]
        except ValueError:
            return acta
    por_titulo = {v: k for k, v in TITULOS_TIPO.items()}
    if not tipos or tipos[0] not in por_titulo:
        return ""
    return _DE_CONFIG[config.ruta(por_titulo[tipos[0]]).decide]


@dataclass(frozen=True)
class _ActaComite:
    etiqueta: str
    sesion: date | None
    casos: int
    radicado: str
    drive_id: str


async def _actas_comite(db: Conexion) -> dict[int, _ActaComite]:
    """Acta del comité de cada caso. Si un caso entró en varias, la última."""
    enlaces = await documentos.actas_comite(db)
    cur = await db.execute(
        "SELECT acta_id, COUNT(*) FROM acta_comite_casos GROUP BY acta_id"
    )
    cuantos = {int(r[0]): int(r[1]) for r in await cur.fetchall()}
    cur = await db.execute(
        "SELECT ac.caso_id, a.id, a.anio, a.numero, a.fecha_sesion, f.radicado"
        " FROM acta_comite_casos ac JOIN actas_comite a ON a.id = ac.acta_id"
        " LEFT JOIN firmas f ON f.id = a.firma_id ORDER BY a.id"
    )
    por_caso: dict[int, _ActaComite] = {}
    for r in await cur.fetchall():
        acta_id = int(r[1])
        etiqueta = f"{int(r[3]):03d}-{r[2]}" if r[3] is not None else "Sin número"
        por_caso[int(r[0])] = _ActaComite(
            etiqueta=etiqueta,
            sesion=_fecha(r[4]),
            casos=cuantos.get(acta_id, 0),
            radicado=str(r[5] or ""),
            drive_id=enlaces.get(acta_id, ""),
        )
    return por_caso


def _observacion(f: Fila, sentido: SentidoConsejo | None, recomendado: bool) -> str:
    if sentido is None:
        if recomendado:
            return "Recomendada; falta el acta del Consejo"
        return "Sin recomendación del comité"
    if sentido == SentidoConsejo.APLAZO:
        return "Aplazada: sigue pendiente de decisión"
    if sentido in (SentidoConsejo.APROBO, SentidoConsejo.NO_APROBO):
        if not f.numero_acto:
            return "Acto sin registrar en Notificaciones"
        if sentido == SentidoConsejo.APROBO and not f.enlace_acto:
            return "Aprobada sin acto archivado en Drive"
    return ""


async def leer(db: Conexion, ano: int, direccion: str | None = None) -> list[Fila]:
    """Solicitudes con fecha de ingreso en el año, de un área o de todas."""
    config = solicitudes.actual()
    actas = await _actas_comite(db)
    actos = await documentos.actos(db)
    actas_consejo = await documentos.actas_consejo(db)
    sql = (
        "SELECT c.id, c.direccion, c.programa, c.extraccion_json, c.sentido,"
        " c.creado, d.sentido, d.instancia, d.acta_numero, d.acta_fecha,"
        " d.texto_decision, d.acta_id, n.acto, n.numero, n.fecha_expedicion"
        " FROM casos c LEFT JOIN decisiones_consejo d ON d.caso_id = c.id"
        " LEFT JOIN notificaciones n ON n.caso_id = c.id WHERE c.estado != ?"
    )
    parametros: list[object] = [EstadoCaso.DESCARTADO.value]
    if direccion is not None:
        sql += " AND c.direccion = ?"
        parametros.append(direccion)
    cur = await db.execute(sql + " ORDER BY c.id", parametros)
    filas: list[Fila] = []
    for r in await cur.fetchall():
        registro = _dia_local(r[5])
        if registro is None:
            continue
        estudiante, documento, tipos, leida = _ficha(r[3])
        # Una fecha leída posterior al registro es una mala lectura.
        ingreso = leida if leida is not None and leida <= registro else registro
        if ingreso.year != ano:
            continue
        caso_id = int(r[0])
        sentido = SentidoConsejo(r[6]) if r[6] else None
        acta = actas.get(caso_id)
        fecha_acta = _fecha(r[9])
        dias = None
        if (
            sentido is not None
            and sentido != SentidoConsejo.APLAZO
            and fecha_acta is not None
            and fecha_acta >= ingreso
        ):
            dias = (fecha_acta - ingreso).days
        acto_drive = actos.get(caso_id, "")
        fila = Fila(
            caso_id=caso_id,
            direccion=str(r[1]),
            programa=r[2] if r[2] in PROGRAMAS else SIN_PROGRAMA,
            ingreso=ingreso,
            estudiante=estudiante,
            documento=documento,
            tipos=tipos,
            acta_comite=acta.etiqueta if acta else "",
            sesion=acta.sesion if acta else None,
            solicitudes_acta=acta.casos if acta else None,
            oficio_consejo=acta.radicado if acta else "",
            enlace_acta_comite=documentos.enlace(acta.drive_id) if acta else "",
            recomendacion=RECOMENDACION[Sentido(r[4])],
            instancia=_instancia(r[7], tipos, config),
            acta_consejo=str(r[8] or ""),
            fecha_acta=fecha_acta,
            decision=ETIQUETA_SENTIDO_CONSEJO[sentido] if sentido else PENDIENTE_ACTA,
            texto_decision=str(r[10] or ""),
            enlace_acta_consejo=documentos.enlace(
                actas_consejo.get(int(r[11])) if r[11] is not None else None
            ),
            acto=NOMBRE_ACTO.get(str(r[12]), "") if r[13] else "",
            numero_acto=str(r[13] or ""),
            fecha_expedicion=_fecha(r[14]),
            # Solo para las aprobadas (pedido de la Vicedecanatura).
            enlace_acto=(
                documentos.enlace(acto_drive)
                if sentido == SentidoConsejo.APROBO
                else ""
            ),
            dias=dias,
        )
        recomendado = Sentido(r[4]) != Sentido.PENDIENTE
        filas.append(
            replace(fila, observacion=_observacion(fila, sentido, recomendado))
        )
    return filas


# ---------------------------------------------------------------------------
# Alcance de un libro
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Alcance:
    """Qué cubre un libro: la Facultad, un área o un programa."""

    titulo: str
    archivo: str
    direccion: str | None = None
    programa: str | None = None

    def programas(self, filas: list[Fila]) -> list[str]:
        if self.programa is not None:
            return [self.programa]
        claves = [
            p
            for d in DIRECCIONES
            for p, prog in PROGRAMAS.items()
            if prog.direccion == d and self.direccion in (None, d)
        ]
        if any(f.programa == SIN_PROGRAMA for f in filas):
            claves.append(SIN_PROGRAMA)
        return claves


def facultad() -> Alcance:
    return Alcance(FACULTAD, "Facultad")


def area(direccion: str) -> Alcance:
    nombre = DIRECCIONES[direccion].nombre
    return Alcance(nombre, nombre.replace("Área Curricular de ", ""), direccion)


def programa(clave: str) -> Alcance:
    p = PROGRAMAS[clave]
    return Alcance(
        f"Programa Curricular de {p.nombre}", p.nombre, p.direccion, programa=clave
    )


def filtrar(filas: list[Fila], alcance: Alcance) -> list[Fila]:
    return [
        f
        for f in filas
        if alcance.direccion in (None, f.direccion)
        and alcance.programa in (None, f.programa)
    ]


def nombre_programa(clave: str) -> str:
    return PROGRAMAS[clave].nombre if clave in PROGRAMAS else "Sin programa asignado"


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------

_AZUL = PatternFill("solid", fgColor="1F4E79")
_AMARILLO = PatternFill("solid", fgColor="FFF2CC")
_BLANCO = Font(bold=True, color="FFFFFF")
_FECHA = "dd/mm/yyyy"


@dataclass(frozen=True)
class _Col:
    titulo: str
    ancho: int
    grupo: str
    personal: bool = False
    fecha: bool = False
    enlace: bool = False


COLUMNAS: tuple[_Col, ...] = (
    _Col("Caso", 7, "Solicitud"),
    _Col("Área curricular", 22, "Solicitud"),
    _Col("Programa", 26, "Solicitud"),
    _Col("Fecha de ingreso", 12, "Solicitud", fecha=True),
    _Col("Mes", 6, "Solicitud"),
    _Col("Estudiante", 24, "Solicitud", personal=True),
    _Col("Documento", 13, "Solicitud", personal=True),
    _Col("Modalidad", 30, "Solicitud"),
    _Col("Otros trámites", 24, "Solicitud"),
    _Col("Acta del comité", 11, "Comité asesor"),
    _Col("Fecha de la sesión", 12, "Comité asesor", fecha=True),
    _Col("Solicitudes en el acta", 11, "Comité asesor"),
    _Col("Oficio al Consejo", 22, "Comité asesor"),
    _Col("Recomendación", 20, "Comité asesor"),
    _Col("Enlace al acta del comité", 14, "Comité asesor", enlace=True),
    _Col("Instancia", 18, "Consejo"),
    _Col("Acta del Consejo", 11, "Consejo"),
    _Col("Fecha del acta", 12, "Consejo", fecha=True),
    _Col("Decisión", 16, "Consejo"),
    _Col("Texto de la decisión", 34, "Consejo"),
    _Col("Enlace al acta del Consejo", 14, "Consejo", enlace=True),
    _Col("Acto", 11, "Respuesta"),
    _Col("Número del acto", 22, "Respuesta"),
    _Col("Fecha de expedición", 12, "Respuesta", fecha=True),
    _Col("Enlace al acto", 14, "Respuesta", enlace=True),
    _Col("Días hasta la decisión", 10, "Respuesta"),
    _Col("Observación", 32, "Respuesta"),
)
_COLOR_GRUPO = {
    "Solicitud": "D9E2F3",
    "Comité asesor": "E2EFDA",
    "Consejo": "FCE4D6",
    "Respuesta": "EDEDED",
}


def _valores(f: Fila) -> dict[str, object]:
    return {
        "Caso": f.caso_id,
        "Área curricular": DIRECCIONES[f.direccion].nombre.replace(
            "Área Curricular de ", ""
        )
        if f.direccion in DIRECCIONES
        else f.direccion,
        "Programa": nombre_programa(f.programa),
        "Fecha de ingreso": f.ingreso,
        "Mes": f.ingreso.month,
        "Estudiante": f.estudiante,
        "Documento": f.documento,
        "Modalidad": f.modalidad,
        "Otros trámites": f.otros,
        "Acta del comité": f.acta_comite,
        "Fecha de la sesión": f.sesion,
        "Solicitudes en el acta": f.solicitudes_acta,
        "Oficio al Consejo": f.oficio_consejo,
        "Recomendación": f.recomendacion,
        "Enlace al acta del comité": f.enlace_acta_comite,
        "Instancia": f.instancia,
        "Acta del Consejo": f.acta_consejo,
        "Fecha del acta": f.fecha_acta,
        "Decisión": f.decision,
        "Texto de la decisión": f.texto_decision,
        "Enlace al acta del Consejo": f.enlace_acta_consejo,
        "Acto": f.acto,
        "Número del acto": f.numero_acto,
        "Fecha de expedición": f.fecha_expedicion,
        "Enlace al acto": f.enlace_acto,
        "Días hasta la decisión": f.dias,
        "Observación": f.observacion,
    }


@dataclass
class _Hojas:
    columnas: list[_Col]
    letra: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.letra = {
            c.titulo: get_column_letter(i) for i, c in enumerate(self.columnas, 1)
        }


def _hoja_datos(ws: Worksheet, filas: list[Fila], h: _Hojas, tabla: str) -> None:
    # Fila 1: grupos de columnas; fila 2: títulos; desde la 3, los datos.
    inicio = 1
    while inicio <= len(h.columnas):
        grupo = h.columnas[inicio - 1].grupo
        fin = inicio
        while fin < len(h.columnas) and h.columnas[fin].grupo == grupo:
            fin += 1
        celda = ws.cell(1, inicio, grupo)
        celda.font = Font(bold=True)
        celda.fill = PatternFill("solid", fgColor=_COLOR_GRUPO[grupo])
        if fin > inicio:
            ws.merge_cells(start_row=1, start_column=inicio, end_row=1, end_column=fin)
        inicio = fin + 1
    for i, c in enumerate(h.columnas, 1):
        celda = ws.cell(2, i, c.titulo)
        celda.font = Font(bold=True)
        celda.alignment = Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions[get_column_letter(i)].width = c.ancho
    ws.row_dimensions[2].height = 45
    for n, f in enumerate(filas, 3):
        valores = _valores(f)
        for i, c in enumerate(h.columnas, 1):
            v = valores[c.titulo]
            celda = ws.cell(n, i, v if v != "" else None)
            if c.fecha:
                celda.number_format = _FECHA
            if c.enlace and v:
                celda.value = "Abrir"
                celda.hyperlink = str(v)
                celda.style = "Hyperlink"
        # Lo que debería estar y falta, en amarillo.
        faltan: list[str] = []
        if f.decision in ("Aprobó", "No aprobó") and not f.numero_acto:
            faltan.append("Número del acto")
        if f.decision == "Aprobó" and not f.enlace_acto:
            faltan += ["Enlace al acto", "Observación"]
        for titulo in faltan:
            ws[f"{h.letra[titulo]}{n}"].fill = _AMARILLO
    ultima = max(len(filas) + 2, 3)
    t = Table(displayName=tabla, ref=f"A2:{get_column_letter(len(h.columnas))}{ultima}")
    t.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=True)
    ws.add_table(t)
    ws.freeze_panes = "D3"


def _titulo(ws: Worksheet, celda: str, texto: str, tamano: int = 12) -> None:
    ws[celda] = texto
    ws[celda].font = Font(bold=True, size=tamano)


def _encabezado(ws: Worksheet, fila: int, textos: list[str]) -> None:
    for i, t in enumerate(textos, 1):
        c = ws.cell(fila, i, t)
        c.font = _BLANCO
        c.fill = _AZUL
        c.alignment = Alignment(wrap_text=True, vertical="center")


def _mediana(valores: list[int]) -> float | None:
    return statistics.median(valores) if valores else None


def _tablero(
    wb: Workbook,
    ws: Worksheet,
    filas: list[Fila],
    alcance: Alcance,
    programas: list[str],
    fuente: str,
    h: _Hojas,
    ano: int,
    corte: date,
) -> None:
    """Cifras con fórmulas sobre la hoja `fuente`, filtradas por el selector
    de programa de la celda B3."""
    n = max(len(filas) + 2, 3)

    def rango(titulo: str) -> str:
        col = h.letra[titulo]
        return f"'{fuente}'!${col}$3:${col}${n}"

    sel = f"{rango('Programa')},$Z$3"

    def cuenta(*criterios: str) -> str:
        return "COUNTIFS(" + ",".join((sel, *criterios)) + ")"

    dec = rango("Decisión")

    def sentido(*crit: str, etiquetas: tuple[str, ...]) -> str:
        return "+".join(cuenta(*crit, dec, f'"{e}"') for e in etiquetas)

    decididas = ("Aprobó", "No aprobó", "Otra decisión")

    _titulo(
        ws,
        "A1",
        f"Seguimiento de solicitudes estudiantiles · {alcance.titulo} · {ano}",
        14,
    )
    ws["A2"] = (
        f"Corte: {corte.strftime('%d/%m/%Y')}. Año por fecha de ingreso de la "
        "solicitud. Definiciones en la hoja «Léeme»."
    )
    ws["A2"].font = Font(italic=True)
    ws["A3"] = "Programa (elija en la lista):"
    ws["A3"].font = Font(bold=True)
    opciones = (["(Todos)"] if len(programas) > 1 else []) + [
        nombre_programa(p) for p in programas
    ]
    ws["B3"] = opciones[0]
    ws["B3"].font = Font(bold=True)
    ws["B3"].fill = _AMARILLO
    ws.merge_cells("B3:E3")
    listas = wb.create_sheet("listas")
    for i, o in enumerate(opciones, 1):
        listas.cell(i, 1, o)
    listas.sheet_state = "hidden"
    dv = DataValidation(type="list", formula1=f"listas!$A$1:$A${len(opciones)}")
    ws.add_data_validation(dv)
    dv.add("B3")
    # Criterio del selector: «*» (cualquier programa) o el elegido.
    ws["Z3"] = '=IF($B$3="(Todos)","*",$B$3)'
    ws.column_dimensions["Z"].hidden = True

    _titulo(ws, "A5", "Resumen del año")
    resumen = [
        ("Solicitudes recibidas", "=" + cuenta()),
        (
            "Con recomendación del comité",
            "=" + cuenta(rango("Recomendación"), '"Recomendar*"'),
        ),
        ("Decididas por el Consejo", "=" + sentido(etiquetas=decididas)),
        ("Aprobadas", "=" + sentido(etiquetas=("Aprobó",))),
        ("No aprobadas", "=" + sentido(etiquetas=("No aprobó",))),
        ("Otra decisión", "=" + sentido(etiquetas=("Otra decisión",))),
        ("Aplazadas", "=" + sentido(etiquetas=("Aplazó",))),
        ("Pendientes de acta del Consejo", "=" + sentido(etiquetas=(PENDIENTE_ACTA,))),
        ("% aprobadas sobre decididas", '=IF(B8=0,"—",B9/B8)'),
        (
            "Aprobadas sin acto archivado",
            "=" + cuenta(dec, '"Aprobó"', rango("Enlace al acto"), '""'),
        ),
        (
            "Días hasta la decisión (promedio)",
            f'=IFERROR(AVERAGEIFS({rango("Días hasta la decisión")},{sel}),"—")',
        ),
    ]
    for i, (texto, formula) in enumerate(resumen, 6):
        ws.cell(i, 1, texto)
        ws.cell(i, 2, formula).font = Font(bold=True)
    ws["B14"].number_format = "0%"
    ws["B16"].number_format = "0"
    ws.column_dimensions["A"].width = 48
    for col in "BCDEFGH":
        ws.column_dimensions[col].width = 13

    f0 = 19
    _titulo(ws, f"A{f0}", "Por modalidad (trámite principal)")
    _encabezado(
        ws,
        f0 + 1,
        [
            "Modalidad",
            "Recibidas",
            "Aprobó",
            "No aprobó",
            "Aplazó u otra",
            "Pendiente de acta",
            "Además como trámite adicional",
        ],
    )
    modalidades = [TITULOS_TIPO[t] for t in TipoSolicitud]
    if any(f.modalidad == SIN_FICHA for f in filas):
        modalidades.append(SIN_FICHA)
    for i, m in enumerate(modalidades):
        r = f0 + 2 + i
        ws.cell(r, 1, m[0].upper() + m[1:])
        crit = (rango("Modalidad"), f'"{m}"')
        ws.cell(r, 2, "=" + cuenta(*crit))
        ws.cell(r, 3, "=" + sentido(*crit, etiquetas=("Aprobó",)))
        ws.cell(r, 4, "=" + sentido(*crit, etiquetas=("No aprobó",)))
        ws.cell(r, 5, "=" + sentido(*crit, etiquetas=("Aplazó", "Otra decisión")))
        ws.cell(r, 6, "=" + sentido(*crit, etiquetas=(PENDIENTE_ACTA,)))
        ws.cell(r, 7, "=" + cuenta(rango("Otros trámites"), f'"*{m}*"'))
    ult = f0 + 1 + len(modalidades)
    ws.cell(ult + 1, 1, "Total").font = Font(bold=True)
    for c in range(2, 8):
        col = get_column_letter(c)
        ws.cell(ult + 1, c, f"=SUM({col}{f0 + 2}:{col}{ult})").font = Font(bold=True)

    r = ult + 4
    if len(programas) > 1:
        g0 = r
        _titulo(ws, f"A{g0}", "Por programa (no depende del selector)")
        _encabezado(
            ws,
            g0 + 1,
            [
                "Programa",
                "Área",
                "Recibidas",
                "Aprobó",
                "No aprobó",
                "Aplazó u otra",
                "Pendiente de acta",
                "Días hasta la decisión (mediana)",
            ],
        )
        r = g0 + 2
        areas: list[str] = []
        for p in programas:
            nombre = nombre_programa(p)
            prog = f'{rango("Programa")},"{nombre}"'
            area_p = (
                DIRECCIONES[PROGRAMAS[p].direccion].nombre.replace(
                    "Área Curricular de ", ""
                )
                if p in PROGRAMAS
                else ""
            )
            ws.cell(r, 1, nombre)
            ws.cell(r, 2, area_p)
            ws.cell(r, 3, f"=COUNTIFS({prog})")
            ws.cell(r, 4, f'=COUNTIFS({prog},{dec},"Aprobó")')
            ws.cell(r, 5, f'=COUNTIFS({prog},{dec},"No aprobó")')
            ws.cell(
                r,
                6,
                f'=COUNTIFS({prog},{dec},"Aplazó")'
                f'+COUNTIFS({prog},{dec},"Otra decisión")',
            )
            ws.cell(r, 7, f'=COUNTIFS({prog},{dec},"{PENDIENTE_ACTA}")')
            # La mediana no se filtra con una fórmula simple: va calculada.
            ws.cell(
                r,
                8,
                _mediana(
                    [f.dias for f in filas if f.programa == p and f.dias is not None]
                ),
            )
            if area_p and area_p not in areas:
                areas.append(area_p)
            r += 1
        if len(areas) > 1:
            fin = r - 1
            for a in areas:
                ws.cell(r, 1, f"Subtotal {a}").font = Font(bold=True)
                for c in range(3, 8):
                    col = get_column_letter(c)
                    ws.cell(
                        r,
                        c,
                        f'=SUMIFS({col}{g0 + 2}:{col}{fin},$B${g0 + 2}:$B${fin},"{a}")',
                    ).font = Font(bold=True)
                r += 1
        r += 2

    _titulo(ws, f"A{r}", "Por mes de ingreso")
    _encabezado(ws, r + 1, ["Mes", "Recibidas", "Decididas por el Consejo"])
    for i, mes in enumerate(MESES, 1):
        fila = r + 1 + i
        crit = (rango("Mes"), str(i))
        ws.cell(fila, 1, mes)
        ws.cell(fila, 2, "=" + cuenta(*crit))
        ws.cell(fila, 3, "=" + sentido(*crit, etiquetas=decididas))

    grafica = BarChart()
    grafica.type = "bar"
    grafica.title = "Solicitudes por modalidad"
    grafica.style = 10
    grafica.legend = None
    grafica.add_data(
        Reference(ws, min_col=2, min_row=f0 + 1, max_row=ult), titles_from_data=True
    )
    grafica.set_categories(Reference(ws, min_col=1, min_row=f0 + 2, max_row=ult))
    grafica.height = 14
    grafica.width = 18
    ws.add_chart(grafica, "J5")


def leeme(alcance: Alcance, ano: int, corte: date, anonimo: bool) -> list[str]:
    lineas = [
        f"Registro de seguimiento de las solicitudes estudiantiles · {alcance.titulo} · {ano}",
        f"Corte: {corte.strftime('%d/%m/%Y')}. Sale de MemorIA (servicio de actas).",
        "",
        "Qué entra",
        "- Una fila por caso de MemorIA, sin los descartados.",
        "- El año es el de la fecha de ingreso de la solicitud: la del correo o del "
        "formato leída en la ficha; si falta o es posterior al registro, la de registro.",
        "- Solo aparecen las solicitudes que pasaron por MemorIA.",
        "",
        "Columnas",
        "- Modalidad: el trámite principal de la ficha (el primero). Los demás van en "
        "«Otros trámites».",
        "- Acta del comité: número y año del acta en la que el comité trató el caso; "
        "«Oficio al Consejo» es el radicado con que se firmó.",
        "- Recomendación: la del comité asesor. No es una decisión: «Recomendar "
        "aprobar» no cuenta como aprobada.",
        "- Decisión: sale del acta del Consejo confirmada por una persona en MemorIA. "
        f"Sin acta, «{PENDIENTE_ACTA}». Un aplazamiento sigue pendiente.",
        "- Texto de la decisión: copia literal del acta, útil para decisiones parciales "
        "(«Otra decisión»).",
        "- Acto: el oficio o la resolución que registró la Secretaría de Facultad.",
        "- Enlace al acto: solo para las aprobadas cuyo PDF firmado está archivado en "
        "Drive. Las negadas se registran sin ese enlace.",
        "- Los enlaces abren para quien tenga acceso a la carpeta MemorIA en Drive.",
        "- Días hasta la decisión: días calendario de la fecha de ingreso a la fecha "
        "del acta del Consejo. Sin aplazados.",
        "- Celdas en amarillo: dato que debería estar y falta.",
        "",
        "Tablero",
        "- Las cifras son fórmulas sobre la hoja de datos. El selector de la celda B3 "
        "las filtra por programa; la tabla «Por programa» no depende de él.",
        "- Por modalidad cuenta el trámite principal, así las filas suman el total. "
        "La última columna cuenta las veces que la modalidad aparece como trámite "
        "adicional.",
        "- Los libros de la Facultad, de cada área y de cada programa salen de la "
        "misma consulta: las cifras de un programa coinciden en los tres.",
        "- El Excel de estadísticas para Calidad cuenta por fecha de la sesión del "
        "Consejo. No se compara con este sin esa salvedad.",
    ]
    if anonimo:
        lineas.insert(2, "Versión sin datos personales: sin estudiante ni documento.")
    else:
        lineas.insert(
            2,
            "Contiene nombres y documentos de estudiantes (Ley 1581 de 2012): "
            "no lo reenvíe ni lo deje en carpetas abiertas.",
        )
    return lineas


def xlsx(
    filas: list[Fila], alcance: Alcance, ano: int, corte: date, anonimo: bool = False
) -> bytes:
    filas = filtrar(filas, alcance)
    programas = alcance.programas(filas)
    h = _Hojas([c for c in COLUMNAS if not (anonimo and c.personal)])
    wb = Workbook()
    tablero = wb.active
    assert tablero is not None
    tablero.title = "Tablero"
    por_programa: dict[str, list[Fila]] = defaultdict(list)
    for f in filas:
        por_programa[f.programa if f.programa in programas else SIN_PROGRAMA].append(f)
    if len(programas) > 1:
        fuente = "Todas"
        _hoja_datos(wb.create_sheet(fuente), filas, h, "Todas")
    else:
        fuente = NOMBRE_HOJA.get(programas[0], programas[0])[:31]
    for p in programas:
        nombre = NOMBRE_HOJA.get(p, p)[:31]
        _hoja_datos(wb.create_sheet(nombre), por_programa[p], h, f"T_{p}")
    _tablero(wb, tablero, filas, alcance, programas, fuente, h, ano, corte)
    ley = wb.create_sheet("Léeme")
    ley.column_dimensions["A"].width = 120
    for linea in leeme(alcance, ano, corte, anonimo):
        ley.append([linea])
    ley["A1"].font = Font(bold=True, size=12)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def nombre_xlsx(alcance: Alcance, ano: int, anonimo: bool = False) -> str:
    sufijo = " (sin datos personales)" if anonimo else ""
    return f"Seguimiento {ano} - {alcance.archivo}{sufijo}.xlsx"


# ---------------------------------------------------------------------------
# Copias vivas en Drive (SEGUIMIENTO_DRIVE_ACTIVO; apagadas por defecto)
# ---------------------------------------------------------------------------

CARPETA_DRIVE = "Seguimiento"


async def publicar_en_drive(
    db: Conexion, cliente: drive.ClienteDrive, raiz: str, hoy: date
) -> list[str]:
    """Reemplaza el libro del año de la Facultad y el de cada área en
    `Seguimiento/<año>/`. Compartir las carpetas lo hace una persona en Drive:
    MemorIA no comparte archivos con datos personales por su cuenta."""
    ano = hoy.year
    filas = await leer(db, ano)
    libros = [(facultad(), [CARPETA_DRIVE, str(ano)])] + [
        (area(d), [CARPETA_DRIVE, str(ano), area(d).archivo]) for d in DIRECCIONES
    ]
    rutas: list[str] = []
    for alcance, partes in libros:
        destino = await drive.carpeta(cliente, raiz, partes)
        nombre = nombre_xlsx(alcance, ano)
        contenido = xlsx(filas, alcance, ano, hoy)
        existente = next(
            (a for a in await cliente.listar(destino) if a.nombre == nombre), None
        )
        if existente:
            await cliente.reemplazar(existente.id, contenido, MIME_XLSX)
        else:
            await cliente.subir(nombre, destino, contenido, MIME_XLSX)
        rutas.append("/".join([*partes, nombre]))
    return rutas

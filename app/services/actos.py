"""Carga en lote de los actos firmados (oficios y resoluciones del Consejo).

La Secretaría sube varios PDF firmados a la vez. Para cada uno:

1. El modelo (`ACTOS_MODELO`, Opus por defecto) copia el número, la fecha, el
   estudiante, el acta del Consejo citada y el texto literal de la decisión
   (`ActoLeido`). Con un PDF con texto, cada fragmento se comprueba literal
   contra ese texto. Un PDF escaneado va como PDF y no hay contra qué
   comprobar: nunca cuenta como cierto.
2. El tipo (oficio o resolución) y la fecha salen de reglas fijas sobre lo
   copiado. El sentido sale del texto literal con la misma regla del acta del
   Consejo (`consejo.sentido_de`), y solo se compara con la decisión ya
   registrada: nunca la cambia.
3. El cruce es determinista. Es **cierto** solo si el documento coincide con
   un único caso decidido por el Consejo de Facultad, el número del acta y el
   sentido coinciden con lo registrado y el caso no tiene ya un acto
   archivado. Todo lo demás queda **en duda**, con sus candidatos.
4. Nada se escribe en el caso hasta que una persona confirma. Al confirmar,
   el PDF se archiva en Drive (las mismas carpetas e índice de siempre), se
   guarda su enlace y, si faltaban, el número y la fecha de expedición en
   Notificaciones. Si ya había otros, no se cambian sin que la persona lo
   pida.

Ver docs/seguimiento-solicitudes.md.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from app.core.conexion import Conexion
from app.core.config import settings
from app.core.programas import PROGRAMAS, normalizar
from app.db import repo
from app.integrations.claude import LectorDocumentos, validar
from app.prompts.actos import SISTEMA_ACTO, mensaje_acto
from app.schemas.acto import ActoLeido, CruceActo, EstadoActo
from app.schemas.caso import EstadoCaso
from app.schemas.consejo import ETIQUETA_SENTIDO_CONSEJO, Instancia, SentidoConsejo
from app.services import documentos, flujo, formatos, notificaciones
from app.services.anexos import get_lector
from app.services.consejo import es_literal, sentido_de
from app.services.drive import archivo
from app.services.drive import cliente as drive

logger = logging.getLogger(__name__)

HERRAMIENTA = "registrar_acto"
# Menos de esto, el PDF se trata como escaneado.
_MIN_TEXTO = 200
_MESES = (
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre "
    "noviembre diciembre"
).split()


class ErrorActos(Exception):
    """El mensaje es para la persona."""


# ---------------------------------------------------------------------------
# Reglas fijas
# ---------------------------------------------------------------------------


def tipo_de(leido: ActoLeido) -> notificaciones.Acto:
    """Resolución si el radicado o el encabezado lo dicen; si no, oficio."""
    numero = normalizar(leido.numero or "")
    if numero.startswith("res") or "resolucion" in normalizar(leido.encabezado or ""):
        return "resolucion"
    return "oficio"


def fecha_de(texto: str | None) -> date | None:
    """«25 de marzo de 2026», «Manizales, 5 de mayo del 2026», «25/03/2026» o
    «2026-03-25». Sin una fecha válida, None: la persona la escribe."""
    t = normalizar(texto or "")
    m = re.search(r"(\d{1,2})\s+de\s+([a-z]+)\s+(?:de\s+|del\s+)?(\d{4})", t)
    try:
        if m and m.group(2) in _MESES:
            return date(int(m.group(3)), _MESES.index(m.group(2)) + 1, int(m.group(1)))
        m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", t)
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return None


def _digitos(texto: str | None) -> str:
    return "".join(c for c in (texto or "") if c.isdigit())


def _mismo_numero(a: str | None, b: str | None) -> bool:
    """«Acta 012» y «12» son la misma acta; sin número en alguno, no."""
    da, db_ = _digitos(a), _digitos(b)
    return bool(da) and bool(db_) and int(da) == int(db_)


def _tokens(nombre: str | None) -> set[str]:
    limpio = re.sub(r"[^a-zñ ]", " ", normalizar(nombre or ""))
    return {t for t in limpio.split() if len(t) > 2}


@dataclass(frozen=True)
class Candidato:
    caso_id: int
    documento: str
    nombre: str
    programa: str | None
    sentido: SentidoConsejo
    acta_numero: str | None
    con_acto: bool


async def _candidatos(db: Conexion) -> list[Candidato]:
    """Casos con decisión del Consejo de Facultad confirmada (sin aplazados):
    los únicos que tienen un oficio o una resolución que archivar."""
    con_acto = set(await documentos.actos(db))
    cur = await db.execute(
        "SELECT c.id, c.extraccion_json, c.programa, d.sentido, d.acta_numero"
        " FROM casos c JOIN decisiones_consejo d ON d.caso_id = c.id"
        " WHERE c.estado != ? AND d.instancia = ? AND d.sentido != ?",
        (
            EstadoCaso.DESCARTADO.value,
            Instancia.FACULTAD.value,
            SentidoConsejo.APLAZO.value,
        ),
    )
    salida: list[Candidato] = []
    for r in await cur.fetchall():
        try:
            ficha = json.loads(r[1]) if r[1] else {}
        except ValueError:
            ficha = {}
        if not isinstance(ficha, dict):
            ficha = {}
        salida.append(
            Candidato(
                caso_id=int(r[0]),
                documento=_digitos(ficha.get("documento")),
                nombre=str(ficha.get("nombre_estudiante") or ""),
                programa=r[2],
                sentido=SentidoConsejo(r[3]),
                acta_numero=r[4],
                con_acto=int(r[0]) in con_acto,
            )
        )
    return salida


@dataclass(frozen=True)
class Propuesta:
    cruce: CruceActo
    motivo: str | None = None
    caso_id: int | None = None
    candidatos: tuple[int, ...] = ()


def cruzar(
    leido: ActoLeido, texto: str | None, candidatos: list[Candidato]
) -> Propuesta:
    """El caso al que corresponde el acto, con una regla fija. `texto` es el
    del PDF (None si es escaneado)."""
    doc = _digitos(leido.documento)
    nombre = _tokens(leido.nombre_estudiante)
    por_doc = [c for c in candidatos if doc and c.documento == doc]
    por_nombre = [c for c in candidatos if nombre and nombre <= _tokens(c.nombre)]
    ids = tuple(sorted({c.caso_id for c in por_doc + por_nombre}))
    if not ids:
        return Propuesta(
            CruceActo.DUDA,
            "No hay un caso decidido por el Consejo con ese documento ni con ese "
            "nombre.",
        )

    def duda(motivo: str, caso: int | None = None) -> Propuesta:
        return Propuesta(CruceActo.DUDA, motivo, caso, ids)

    if not doc:
        return duda("El acto no trae el documento del estudiante: cruce por nombre.")
    if len(por_doc) != 1:
        if not por_doc:
            return duda("Ningún caso decidido tiene ese documento: cruce por nombre.")
        return duda("Hay varios casos decididos con ese documento.")
    caso = por_doc[0]
    if texto is None:
        return duda(
            "PDF escaneado: no hay texto contra el cual comprobar la lectura.",
            caso.caso_id,
        )
    if not es_literal(leido.fragmento, texto):
        return duda("El párrafo leído no aparece literal en el PDF.", caso.caso_id)
    if not leido.texto_decision or not es_literal(
        leido.texto_decision, leido.fragmento
    ):
        return duda("La decisión leída no está dentro del párrafo.", caso.caso_id)
    if not leido.numero or not es_literal(leido.numero, texto):
        return duda("El número del acto no aparece literal en el PDF.", caso.caso_id)
    numeros = {_digitos(m.group()) for m in re.finditer(r"\d(?:[\d.]*\d)?", texto)}
    if doc not in numeros:
        return duda("El documento no aparece en el PDF.", caso.caso_id)
    if fecha_de(leido.fecha) is None:
        return duda("No pude leer la fecha del acto.", caso.caso_id)
    if not _mismo_numero(leido.acta_consejo, caso.acta_numero):
        return duda(
            f"El acto cita el acta «{leido.acta_consejo or 'sin número'}» y la "
            f"decisión registrada es del acta «{caso.acta_numero or 'sin número'}».",
            caso.caso_id,
        )
    sentido = sentido_de(leido.texto_decision)
    if sentido != caso.sentido:
        return duda(
            f"El acto dice «{leido.texto_decision}» ({ETIQUETA_SENTIDO_CONSEJO[sentido]}) "
            f"y la decisión registrada es «{ETIQUETA_SENTIDO_CONSEJO[caso.sentido]}».",
            caso.caso_id,
        )
    if caso.con_acto:
        return duda("Ese caso ya tiene un acto archivado.", caso.caso_id)
    return Propuesta(CruceActo.CIERTO, None, caso.caso_id, ids)


# ---------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------


def pdfs_de(nombre: str, datos: bytes) -> list[tuple[str, bytes]]:
    """Los PDF de un archivo subido: el PDF mismo o los PDF de un ZIP (sin
    carpetas anidadas ni otros tipos)."""
    if nombre.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(io.BytesIO(datos)) as z:
                salida = []
                for info in z.infolist():
                    base = Path(info.filename).name
                    if info.is_dir() or not base.lower().endswith(".pdf"):
                        continue
                    if info.file_size > archivo.MAX_BYTES:
                        raise ErrorActos(f"{base} pesa más de 25 MB.")
                    salida.append((base, z.read(info)))
                return salida
        except zipfile.BadZipFile:
            raise ErrorActos(f"{nombre} no es un ZIP válido.") from None
    if not nombre.lower().endswith(".pdf"):
        raise ErrorActos(f"{nombre}: solo se aceptan PDF o un ZIP con PDF.")
    return [(nombre, datos)]


def _recortar(datos: bytes, paginas: int) -> bytes:
    try:
        lector = PdfReader(io.BytesIO(datos))
        if len(lector.pages) <= paginas:
            return datos
        escritor = PdfWriter()
        for p in lector.pages[:paginas]:
            escritor.add_page(p)
        salida = io.BytesIO()
        escritor.write(salida)
        return salida.getvalue()
    except Exception:
        return datos


@dataclass
class Lectura:
    nombre: str
    datos: bytes
    texto: str | None
    leido: ActoLeido | None = None
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    llamo: bool = False


async def _leer_uno(lector: LectorDocumentos, nombre: str, datos: bytes) -> Lectura:
    texto = await formatos.texto_de_archivo(datos, ".pdf")
    con_texto = len(texto.strip()) >= _MIN_TEXTO
    lectura = Lectura(nombre, datos, texto if con_texto else None)
    resultado = await lector.leer_documento(
        sistema=SISTEMA_ACTO,
        texto=mensaje_acto(nombre, lectura.texto),
        imagenes=[],
        pdf=None if con_texto else _recortar(datos, settings.actos_max_paginas),
        modelo_salida=ActoLeido,
        nombre_herramienta=HERRAMIENTA,
        modelo=settings.actos_modelo,
        max_tokens=settings.actos_max_tokens,
        esfuerzo=settings.actos_esfuerzo,
    )
    lectura.llamo = True
    lectura.input_tokens = resultado.input_tokens
    lectura.output_tokens = resultado.output_tokens
    lectura.leido = validar(resultado, ActoLeido)
    if lectura.leido is None:
        lectura.error = resultado.error or "El modelo no devolvió una lectura."
    return lectura


def _carpeta() -> Path:
    carpeta = settings.media_dir / "actos"
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


@dataclass
class Carga:
    ids: list[int] = field(default_factory=list)
    omitidos: list[str] = field(default_factory=list)


async def cargar(
    db: Conexion, archivos: list[tuple[str, bytes]], subido_por: str
) -> Carga:
    """Lee y cruza cada PDF y deja la propuesta pendiente de confirmar. No
    escribe nada en los casos."""
    pdfs = [p for nombre, datos in archivos for p in pdfs_de(nombre, datos)]
    if not pdfs:
        raise ErrorActos("No llegó ningún PDF.")
    if len(pdfs) > settings.actos_por_carga:
        raise ErrorActos(
            f"Llegaron {len(pdfs)} PDF y el máximo por carga es "
            f"{settings.actos_por_carga}. Súbalos en partes."
        )
    carga = Carga()
    nuevos: list[tuple[str, bytes, str]] = []
    vistos: set[str] = set()
    for nombre, datos in pdfs:
        if len(datos) > archivo.MAX_BYTES:
            carga.omitidos.append(f"{nombre}: pesa más de 25 MB.")
            continue
        sha = hashlib.sha256(datos).hexdigest()
        cur = await db.execute(
            "SELECT estado FROM actos_cargados WHERE sha256 = ? AND estado != ?",
            (sha, EstadoActo.DESCARTADO.value),
        )
        previo = await cur.fetchone()
        if sha in vistos or previo is not None:
            carga.omitidos.append(f"{nombre}: ya estaba cargado.")
            continue
        vistos.add(sha)
        nuevos.append((nombre, datos, sha))
    if not nuevos:
        return carga
    lector = get_lector()
    if lector is None:
        raise ErrorActos("Falta configurar ANTHROPIC_API_KEY.")
    tope = asyncio.Semaphore(4)

    async def una(nombre: str, datos: bytes) -> Lectura:
        async with tope:
            try:
                return await _leer_uno(lector, nombre, datos)
            except Exception as exc:  # noqa: BLE001
                logger.exception("No se pudo leer el acto %s", nombre)
                return Lectura(nombre, datos, None, error=str(exc))

    lecturas = await asyncio.gather(*(una(n, d) for n, d, _ in nuevos))
    candidatos = await _candidatos(db)
    carpeta = _carpeta()
    for (_, _, sha), lec in zip(nuevos, lecturas, strict=True):
        if lec.llamo:
            await repo.registrar_uso(
                db,
                caso_id=None,
                operacion="acto_firmado",
                modelo=settings.actos_modelo,
                input_tokens=lec.input_tokens,
                output_tokens=lec.output_tokens,
            )
        ruta = carpeta / f"{sha}.pdf"
        ruta.write_bytes(lec.datos)
        if lec.leido is None:
            propuesta = Propuesta(CruceActo.SIN_LECTURA, lec.error)
            tipo = numero = fecha = sentido = None
        else:
            propuesta = cruzar(lec.leido, lec.texto, candidatos)
            tipo = tipo_de(lec.leido)
            numero = lec.leido.numero
            f = fecha_de(lec.leido.fecha)
            fecha = f.isoformat() if f else None
            sentido = (
                sentido_de(lec.leido.texto_decision).value
                if lec.leido.texto_decision
                else None
            )
        cur = await db.execute(
            "INSERT INTO actos_cargados (archivo_nombre, ruta, sha256, con_texto,"
            " leido_json, tipo, numero, fecha, sentido, cruce, motivo, candidatos,"
            " caso_id, subido_por) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                lec.nombre,
                str(ruta),
                sha,
                int(lec.texto is not None),
                lec.leido.model_dump_json() if lec.leido else None,
                tipo,
                numero,
                fecha,
                sentido,
                propuesta.cruce.value,
                propuesta.motivo,
                json.dumps(list(propuesta.candidatos)),
                propuesta.caso_id,
                subido_por,
            ),
        )
        carga.ids.append(int(cur.lastrowid or 0))
    await db.commit()
    return carga


# ---------------------------------------------------------------------------
# Revisión
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ActoCargado:
    id: int
    archivo_nombre: str
    ruta: str | None
    con_texto: bool
    leido: ActoLeido | None
    tipo: str | None
    numero: str | None
    fecha: str | None
    sentido: str | None
    cruce: CruceActo
    motivo: str | None
    candidatos: list[int]
    caso_id: int | None
    estado: EstadoActo
    subido_por: str
    creado: str | None
    revisado_por: str | None


_COLUMNAS = (
    "id, archivo_nombre, ruta, con_texto, leido_json, tipo, numero, fecha,"
    " sentido, cruce, motivo, candidatos, caso_id, estado, subido_por, creado,"
    " revisado_por"
)


def _de_fila(r: object) -> ActoCargado:
    f = list(r)  # type: ignore[call-overload]
    return ActoCargado(
        id=int(f[0]),
        archivo_nombre=str(f[1]),
        ruta=f[2],
        con_texto=bool(f[3]),
        leido=ActoLeido.model_validate_json(f[4]) if f[4] else None,
        tipo=f[5],
        numero=f[6],
        fecha=f[7],
        sentido=f[8],
        cruce=CruceActo(f[9]),
        motivo=f[10],
        candidatos=[int(x) for x in json.loads(f[11] or "[]")],
        caso_id=f[12],
        estado=EstadoActo(f[13]),
        subido_por=str(f[14]),
        creado=str(f[15]) if f[15] else None,
        revisado_por=f[16],
    )


async def obtener(db: Conexion, acto_id: int) -> ActoCargado | None:
    cur = await db.execute(
        f"SELECT {_COLUMNAS} FROM actos_cargados WHERE id = ?", (acto_id,)
    )
    r = await cur.fetchone()
    return _de_fila(r) if r else None


async def listar(db: Conexion, *, pendientes: bool = True) -> list[ActoCargado]:
    sql = f"SELECT {_COLUMNAS} FROM actos_cargados"
    if pendientes:
        sql += f" WHERE estado = '{EstadoActo.PENDIENTE.value}'"
    cur = await db.execute(sql + " ORDER BY id DESC LIMIT 300")
    return [_de_fila(r) for r in await cur.fetchall()]


async def _marcar(
    db: Conexion,
    acto_id: int,
    estado: EstadoActo,
    persona: str,
    *,
    caso_id: int | None = None,
    documento_id: int | None = None,
) -> None:
    await db.execute(
        "UPDATE actos_cargados SET estado = ?, revisado_por = ?,"
        " revisado = CURRENT_TIMESTAMP, caso_id = COALESCE(?, caso_id),"
        " documento_id = ?, ruta = NULL WHERE id = ?",
        (estado.value, persona, caso_id, documento_id, acto_id),
    )


def _borrar_pdf(ruta: str | None) -> None:
    if ruta:
        try:
            Path(ruta).unlink(missing_ok=True)
        except OSError:
            logger.warning("No pude borrar %s", ruta)


async def descartar(db: Conexion, acto_id: int, persona: str) -> None:
    acto = await obtener(db, acto_id)
    if acto is None or acto.estado != EstadoActo.PENDIENTE:
        raise ErrorActos("Ese acto ya no está pendiente.")
    await _marcar(db, acto_id, EstadoActo.DESCARTADO, persona)
    await db.commit()
    _borrar_pdf(acto.ruta)


class Conflicto(ErrorActos):
    """Lo leído no coincide con lo que la Secretaría ya registró."""


@dataclass(frozen=True)
class Confirmacion:
    caso_id: int
    tipo: notificaciones.Acto
    numero: str
    fecha: date
    # La persona eligió el número y la fecha del acto sobre lo ya registrado.
    reemplazar: bool = False


async def confirmar(
    db: Conexion,
    acto_id: int,
    c: Confirmacion,
    *,
    persona: str,
    rol: str,
    hoy: date,
) -> str:
    """Archiva el acto en Drive y lo liga al caso. Devuelve el enlace."""
    acto = await obtener(db, acto_id)
    if acto is None or acto.estado != EstadoActo.PENDIENTE:
        raise ErrorActos("Ese acto ya no está pendiente.")
    if not acto.ruta or not Path(acto.ruta).exists():
        raise ErrorActos("El PDF ya no está guardado: súbalo de nuevo.")
    numero = c.numero.strip()
    if not numero:
        raise ErrorActos("Escriba el número del acto.")
    if c.fecha > hoy:
        raise ErrorActos("La fecha del acto no puede ser posterior a hoy.")
    caso = await repo.get_caso(db, c.caso_id)
    if caso is None or caso.programa not in PROGRAMAS:
        raise ErrorActos("No encontré ese caso o no tiene programa.")
    if not await notificaciones.decidido_por_facultad(db, c.caso_id):
        raise ErrorActos(
            "Ese caso no tiene una decisión del Consejo de Facultad confirmada."
        )
    if c.caso_id in await documentos.actos(db):
        raise ErrorActos("Ese caso ya tiene un acto archivado.")
    previo = await notificaciones.registro_de(db, c.caso_id)
    if previo is not None and not c.reemplazar:
        distintos = []
        if previo.numero and previo.numero != numero:
            distintos.append(f"número «{previo.numero}» (el acto dice «{numero}»)")
        if previo.fecha_expedicion and previo.fecha_expedicion != c.fecha:
            distintos.append(
                f"fecha de expedición {previo.fecha_expedicion.isoformat()} "
                f"(el acto dice {c.fecha.isoformat()})"
            )
        if distintos:
            raise Conflicto(
                "La Secretaría ya registró "
                + " y ".join(distintos)
                + ". Elija cuál vale."
            )
    cliente = drive.obtener()
    if cliente is None:
        raise ErrorActos("El archivo en Drive no está configurado.")

    registro = notificaciones.Registro(
        acto=c.tipo,
        numero=numero,
        fecha_ingreso=previo.fecha_ingreso if previo else None,
        fecha_expedicion=c.fecha,
        fecha_notificacion=previo.fecha_notificacion if previo else None,
    )
    error = registro.error(hoy)
    if error:
        raise ErrorActos(error)
    contenido = Path(acto.ruta).read_bytes()
    try:
        # Primero lo que puede fallar en la base, sin commit; luego Drive.
        await notificaciones.escribir(db, c.caso_id, registro, persona, rol=rol)
        hecho = await archivo.archivar_con_id(
            cliente,
            settings.drive_carpeta_id,
            archivo.Documento(
                tipo=c.tipo,
                numero=numero,
                fecha=c.fecha,
                programa=caso.programa,
                contenido=contenido,
                archivado_por=persona,
            ),
            hoy,
        )
    except flujo.TransicionNoPermitida as exc:
        await db.rollback()
        raise ErrorActos(str(exc)) from None
    except (archivo.DocumentoNoValido, archivo.YaArchivado) as exc:
        await db.rollback()
        raise ErrorActos(str(exc)) from None
    except BaseException:
        await db.rollback()
        raise
    documento_id = await documentos.registrar(
        db,
        documentos.Registro(
            tipo=c.tipo,
            numero=numero,
            fecha=c.fecha,
            programa=caso.programa,
            drive_id=hecho.drive_id,
            ruta=hecho.ruta,
            archivado_por=persona,
            contenido=contenido,
        ),
        [c.caso_id],
    )
    try:
        await flujo.archivar(
            db, c.caso_id, rol=rol, persona=persona, detalle=hecho.ruta
        )
    except flujo.TransicionNoPermitida:
        logger.warning("El caso #%s se archivó en Drive fuera de la línea", c.caso_id)
    await _marcar(
        db,
        acto_id,
        EstadoActo.CONFIRMADO,
        persona,
        caso_id=c.caso_id,
        documento_id=documento_id,
    )
    await db.commit()
    _borrar_pdf(acto.ruta)
    return documentos.enlace(hecho.drive_id)


def confirmacion_propuesta(acto: ActoCargado) -> Confirmacion | None:
    """La confirmación que propone la lectura, solo para los ciertos."""
    if (
        acto.cruce != CruceActo.CIERTO
        or acto.caso_id is None
        or not acto.numero
        or not acto.fecha
    ):
        return None
    return Confirmacion(
        caso_id=acto.caso_id,
        tipo="resolucion" if acto.tipo == "resolucion" else "oficio",
        numero=acto.numero,
        fecha=date.fromisoformat(acto.fecha),
    )


async def resumen_casos(db: Conexion, ids: set[int]) -> dict[int, dict[str, object]]:
    """Lo que la persona necesita ver de cada caso para elegir."""
    if not ids:
        return {}
    marcas = ",".join("?" for _ in ids)
    cur = await db.execute(
        "SELECT c.id, c.programa, c.extraccion_json, d.sentido, d.acta_numero,"
        " d.acta_fecha, n.numero, n.fecha_expedicion FROM casos c"
        " LEFT JOIN decisiones_consejo d ON d.caso_id = c.id"
        f" LEFT JOIN notificaciones n ON n.caso_id = c.id WHERE c.id IN ({marcas})",
        tuple(sorted(ids)),
    )
    salida: dict[int, dict[str, object]] = {}
    for r in await cur.fetchall():
        try:
            ficha = json.loads(r[2]) if r[2] else {}
        except ValueError:
            ficha = {}
        if not isinstance(ficha, dict):
            ficha = {}
        salida[int(r[0])] = {
            "id": int(r[0]),
            "programa": PROGRAMAS[r[1]].nombre if r[1] in PROGRAMAS else "",
            "estudiante": ficha.get("nombre_estudiante") or "",
            "documento": ficha.get("documento") or "",
            "decision": ETIQUETA_SENTIDO_CONSEJO[SentidoConsejo(r[3])] if r[3] else "",
            "acta_consejo": r[4] or "",
            "fecha_acta": r[5] or "",
            "numero_registrado": r[6] or "",
            "expedicion_registrada": r[7] or "",
        }
    return salida


async def a_json(db: Conexion, lista: list[ActoCargado]) -> list[dict[str, object]]:
    ids = {i for a in lista for i in a.candidatos} | {
        a.caso_id for a in lista if a.caso_id is not None
    }
    casos = await resumen_casos(db, ids)
    salida: list[dict[str, object]] = []
    for a in lista:
        sentido = SentidoConsejo(a.sentido) if a.sentido else None
        salida.append(
            {
                "id": a.id,
                "archivo": a.archivo_nombre,
                "con_texto": a.con_texto,
                "leido": a.leido.model_dump() if a.leido else None,
                "tipo": a.tipo,
                "numero": a.numero,
                "fecha": a.fecha,
                "sentido": ETIQUETA_SENTIDO_CONSEJO[sentido] if sentido else None,
                "cruce": a.cruce.value,
                "motivo": a.motivo,
                "caso": casos.get(a.caso_id) if a.caso_id is not None else None,
                "candidatos": [casos[i] for i in a.candidatos if i in casos],
                "estado": a.estado.value,
                "subido_por": a.subido_por,
                "creado": a.creado,
            }
        )
    return salida

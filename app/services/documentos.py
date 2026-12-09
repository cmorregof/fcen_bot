"""Documentos firmados archivados en Drive y su enlace.

`archivo.archivar` sube el PDF; aquí se guarda el id que devuelve Drive, para
que el registro de seguimiento (app/services/seguimiento.py) pueda enlazar el
acta del comité, el acta del Consejo y el oficio o la resolución de cada caso.
Ver docs/seguimiento-solicitudes.md.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from app.core.conexion import Conexion

URL_DRIVE = "https://drive.google.com/file/d/{id}/view"

# Tipos de documento: los del archivo oficial y el acta del Consejo.
TIPOS = ("acta", "oficio", "resolucion", "acta_consejo")


def enlace(drive_id: str | None) -> str:
    return URL_DRIVE.format(id=drive_id) if drive_id else ""


def _numero(texto: str) -> int | None:
    """El consecutivo de un acta escrito por una persona: «019», «19» o
    «Acta 19 de 2026» dan 19. Si hay varios números, el primero."""
    m = re.search(r"\d+", texto or "")
    return int(m.group()) if m else None


async def acta_comite_de(
    db: Conexion, programa: str, fecha: date, numero: str
) -> int | None:
    """La fila de `actas_comite` a la que corresponde un acta firmada: el
    mismo programa (o comité), el año de la sesión y el consecutivo. Sin
    coincidencia única, None: el acta se archiva igual, sin ligarla."""
    n = _numero(numero)
    if n is None:
        return None
    cur = await db.execute(
        "SELECT id FROM actas_comite WHERE programa = ? AND anio = ? AND numero = ?",
        (programa, fecha.year, n),
    )
    filas = list(await cur.fetchall())
    return int(filas[0][0]) if len(filas) == 1 else None


@dataclass(frozen=True)
class Registro:
    tipo: str
    numero: str
    fecha: date | None
    programa: str | None
    drive_id: str
    ruta: str
    archivado_por: str
    contenido: bytes = b""
    acta_comite_id: int | None = None
    acta_consejo_id: int | None = None


async def registrar(db: Conexion, r: Registro, caso_ids: Iterable[int] = ()) -> int:
    """Guarda el documento y lo liga a sus casos. No hace commit."""
    if r.tipo not in TIPOS:
        raise ValueError(f"Tipo de documento desconocido: {r.tipo}")
    cur = await db.execute(
        "INSERT INTO documentos_drive (tipo, numero, fecha, programa, drive_id,"
        " ruta, sha256, acta_comite_id, acta_consejo_id, archivado_por)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            r.tipo,
            r.numero,
            r.fecha.isoformat() if r.fecha else None,
            r.programa,
            r.drive_id,
            r.ruta,
            hashlib.sha256(r.contenido).hexdigest() if r.contenido else None,
            r.acta_comite_id,
            r.acta_consejo_id,
            r.archivado_por,
        ),
    )
    assert cur.lastrowid is not None
    documento_id = int(cur.lastrowid)
    for caso_id in sorted(set(caso_ids)):
        await db.execute(
            "INSERT INTO documento_casos (documento_id, caso_id) VALUES (?, ?)"
            " ON CONFLICT DO NOTHING",
            (documento_id, caso_id),
        )
    return documento_id


async def actas_comite(db: Conexion) -> dict[int, str]:
    """Id de Drive del acta firmada de cada fila de `actas_comite`."""
    cur = await db.execute(
        "SELECT acta_comite_id, drive_id FROM documentos_drive"
        " WHERE tipo = 'acta' AND acta_comite_id IS NOT NULL ORDER BY id"
    )
    return {int(r[0]): str(r[1]) for r in await cur.fetchall()}


async def actas_consejo(db: Conexion) -> dict[int, str]:
    """Id de Drive del PDF de cada acta del Consejo archivada."""
    cur = await db.execute(
        "SELECT acta_consejo_id, drive_id FROM documentos_drive"
        " WHERE tipo = 'acta_consejo' AND acta_consejo_id IS NOT NULL ORDER BY id"
    )
    return {int(r[0]): str(r[1]) for r in await cur.fetchall()}


async def actos(db: Conexion) -> dict[int, str]:
    """Id de Drive del oficio o la resolución firmados de cada caso. Si hay
    varios, el último archivado."""
    cur = await db.execute(
        "SELECT dc.caso_id, d.drive_id FROM documento_casos dc"
        " JOIN documentos_drive d ON d.id = dc.documento_id"
        " WHERE d.tipo IN ('oficio', 'resolucion') ORDER BY d.id"
    )
    return {int(r[0]): str(r[1]) for r in await cur.fetchall()}

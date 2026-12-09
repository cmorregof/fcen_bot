"""El PDF del acta del Consejo en Drive, para enlazarlo en el registro de
seguimiento (docs/seguimiento-solicitudes.md).

Al subir el acta, su PDF espera en el disco. Cuando una persona confirma la
primera decisión de esa acta, se archiva en `Actas Consejo/<año>/` y se
guarda su enlace. Un Word no se archiva: no es el documento firmado. Si Drive
no está configurado o falla, la confirmación sigue igual: el enlace es un
complemento, no una condición.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

from app.core.conexion import Conexion
from app.core.config import settings
from app.services import documentos
from app.services.drive import cliente as drive

logger = logging.getLogger(__name__)

CARPETA = "Actas Consejo"
MIME_PDF = "application/pdf"


def _ruta_local(acta_id: int) -> Path:
    return settings.media_dir / "actas_consejo" / f"{acta_id}.pdf"


def guardar_pdf(acta_id: int, datos: bytes) -> None:
    """Guarda el PDF del acta hasta que se archive. Un Word no se guarda."""
    if not datos.startswith(b"%PDF"):
        return
    ruta = _ruta_local(acta_id)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(datos)


def nombre_archivo(numero: str | None, instancia: str, fecha: date) -> str:
    seguro = "".join(c if c.isalnum() or c in "-." else "_" for c in (numero or ""))
    return f"Acta_{seguro or 'sin-numero'}_{instancia}_{fecha:%Y%m%d}.pdf"


async def archivar_si_falta(db: Conexion, acta_id: int, persona: str) -> str | None:
    """Archiva el PDF del acta si aún no está en Drive. Devuelve el enlace, o
    None si no se archivó. Nunca lanza: lo registra en el log."""
    ruta = _ruta_local(acta_id)
    cliente = drive.obtener()
    if cliente is None or not ruta.exists():
        return None
    if acta_id in await documentos.actas_consejo(db):
        return None
    cur = await db.execute(
        "SELECT numero, fecha, instancia, creado FROM actas_consejo WHERE id = ?",
        (acta_id,),
    )
    fila = await cur.fetchone()
    if fila is None:
        return None
    try:
        fecha = date.fromisoformat(str(fila[1] or fila[3])[:10])
    except ValueError:
        fecha = date.today()
    nombre = nombre_archivo(fila[0], str(fila[2]), fecha)
    partes = [CARPETA, str(fecha.year)]
    try:
        destino = await drive.carpeta(cliente, settings.drive_carpeta_id, partes)
        existente = next(
            (a for a in await cliente.listar(destino) if a.nombre == nombre), None
        )
        datos = ruta.read_bytes()
        drive_id = (
            existente.id
            if existente
            else await cliente.subir(nombre, destino, datos, MIME_PDF)
        )
        await documentos.registrar(
            db,
            documentos.Registro(
                tipo="acta_consejo",
                numero=str(fila[0] or ""),
                fecha=fecha,
                programa=None,
                drive_id=drive_id,
                ruta="/".join([*partes, nombre]),
                archivado_por=persona,
                contenido=datos,
                acta_consejo_id=acta_id,
            ),
        )
        await db.commit()
    except Exception:
        logger.exception("No se pudo archivar el acta del Consejo #%s", acta_id)
        await db.rollback()
        return None
    ruta.unlink(missing_ok=True)
    return documentos.enlace(drive_id)

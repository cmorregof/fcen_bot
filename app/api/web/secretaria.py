"""Secretaría de Facultad: fechas de los actos, tiempos de notificación y
estadísticas del Consejo para Calidad."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from app.api.web import auth
from app.api.web.auth import Db, Usuario
from app.db import repo
from app.services import (
    actos,
    estadisticas_consejo,
    flujo,
    indicadores,
    notificaciones,
    oficio_consejo,
)
from app.services.drive import archivo

router = APIRouter(prefix="/actas/secretaria", tags=["secretaria"])

_Registra = Annotated[Usuario, Depends(auth.requiere("secretaria", "admin"))]
_Consulta = Annotated[
    Usuario, Depends(auth.requiere("secretaria", "decanatura", "admin"))
]


def _semestre(texto: str) -> notificaciones.Semestre:
    try:
        return notificaciones.semestre_de(texto, indicadores.hoy_local())
    except notificaciones.PeriodoInvalido as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/notificaciones")
async def ver(_: _Registra, db: Db, semestre: str = "") -> dict[str, object]:
    elegido = _semestre(semestre)
    return notificaciones.a_json(elegido, await notificaciones.listar(db, elegido))


@router.put("/notificaciones/{caso_id}")
async def guardar(
    caso_id: int, cuerpo: notificaciones.Registro, usuario: _Registra, db: Db
) -> dict[str, object]:
    if not await notificaciones.decidido_por_facultad(db, caso_id):
        raise HTTPException(
            404, "Ese caso no tiene una decisión del Consejo de Facultad confirmada."
        )
    error = cuerpo.error(indicadores.hoy_local())
    if error:
        raise HTTPException(422, error)
    try:
        await notificaciones.guardar(
            db, caso_id, cuerpo, usuario.correo, rol=usuario.rol
        )
    except flujo.TransicionNoPermitida as exc:
        raise HTTPException(409, str(exc)) from None
    return {"guardado": True}


@router.get("/notificaciones/xlsx")
async def descargar(_: _Consulta, db: Db, semestre: str = "") -> Response:
    elegido = _semestre(semestre)
    filas = await notificaciones.listar(db, elegido)
    return Response(
        content=notificaciones.xlsx(elegido, filas, indicadores.hoy_local()),
        media_type=notificaciones.MIME_XLSX,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{notificaciones.nombre_xlsx(elegido)}"'
            )
        },
    )


@router.get("/estadisticas/xlsx")
async def estadisticas(_: _Consulta, db: Db, semestre: str = "") -> Response:
    """Solicitudes decididas por el Consejo de Facultad, para Calidad. Acepta
    un semestre (2026-1S, 2026-2S) o un año completo (2026)."""
    hoy = indicadores.hoy_local()
    try:
        periodo = estadisticas_consejo.periodo_de(semestre, hoy)
    except notificaciones.PeriodoInvalido as exc:
        raise HTTPException(422, str(exc)) from None
    r = await estadisticas_consejo.calcular(db, periodo, hoy)
    return Response(
        content=estadisticas_consejo.xlsx(r),
        media_type=estadisticas_consejo.MIME_XLSX,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{estadisticas_consejo.nombre_xlsx(r)}"'
            )
        },
    )


@router.get("/casos/{caso_id}/oficio-consejo")
async def oficio(caso_id: int, usuario: _Registra, db: Db) -> Response:
    """El borrador del oficio o resolución del Consejo, para la Secretaría, que
    es quien lo expide (de cualquier área)."""
    caso = await repo.get_caso(db, caso_id)
    if caso is None:
        raise HTTPException(404, "No encontré ese caso.")
    motivo = oficio_consejo.motivo_sin_oficio(caso)
    if motivo:
        raise HTTPException(409, motivo)
    return Response(
        oficio_consejo.construir_oficio_consejo(caso, elaboro=usuario.nombre or ""),
        media_type=(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
        headers={
            "Content-Disposition": (
                f'attachment; filename="{oficio_consejo.nombre_archivo(caso)}"'
            )
        },
    )


# ---------------------------------------------------------------------------
# Actos firmados en lote (app/services/actos.py): el modelo lee, una regla
# cruza y la Secretaría confirma. Nada se archiva sin su confirmación.
# ---------------------------------------------------------------------------


@router.get("/actos")
async def ver_actos(_: _Registra, db: Db) -> dict[str, object]:
    return {"actos": await actos.a_json(db, await actos.listar(db))}


@router.post("/actos")
async def cargar_actos(
    usuario: _Registra,
    db: Db,
    archivos: Annotated[list[UploadFile], File()],
) -> dict[str, object]:
    recibidos = []
    for a in archivos:
        datos = await a.read(archivo.MAX_BYTES * 4 + 1)
        recibidos.append((a.filename or "acto.pdf", datos))
    try:
        carga = await actos.cargar(db, recibidos, usuario.correo)
    except actos.ErrorActos as exc:
        raise HTTPException(422, str(exc)) from None
    leidos = [a for a in await actos.listar(db, pendientes=False) if a.id in carga.ids]
    return {"actos": await actos.a_json(db, leidos), "omitidos": carga.omitidos}


@router.get("/actos/{acto_id}/pdf")
async def pdf_acto(acto_id: int, _: _Registra, db: Db) -> FileResponse:
    acto = await actos.obtener(db, acto_id)
    if acto is None or not acto.ruta or not Path(acto.ruta).exists():
        raise HTTPException(404, "Ese PDF ya no está guardado.")
    return FileResponse(acto.ruta, media_type="application/pdf")


class CuerpoConfirmar(BaseModel):
    caso_id: int
    tipo: notificaciones.Acto
    numero: str
    fecha: date
    reemplazar: bool = False


@router.post("/actos/{acto_id}/confirmar")
async def confirmar_acto(
    acto_id: int, cuerpo: CuerpoConfirmar, usuario: _Registra, db: Db
) -> dict[str, object]:
    try:
        enlace = await actos.confirmar(
            db,
            acto_id,
            actos.Confirmacion(**cuerpo.model_dump()),
            persona=usuario.correo,
            rol=usuario.rol,
            hoy=indicadores.hoy_local(),
        )
    except actos.Conflicto as exc:
        raise HTTPException(409, str(exc)) from None
    except actos.ErrorActos as exc:
        raise HTTPException(422, str(exc)) from None
    return {"confirmado": True, "enlace": enlace}


class CuerpoCiertos(BaseModel):
    ids: list[int]


@router.post("/actos/confirmar-ciertos")
async def confirmar_ciertos(
    cuerpo: CuerpoCiertos, usuario: _Registra, db: Db
) -> dict[str, object]:
    """Confirma, uno por uno, los que la regla dio por ciertos y la persona
    marcó después de verlos. Los demás se dejan pendientes con su motivo."""
    hechos: list[int] = []
    fallidos: dict[int, str] = {}
    for acto_id in cuerpo.ids:
        acto = await actos.obtener(db, acto_id)
        propuesta = actos.confirmacion_propuesta(acto) if acto else None
        if acto is None or propuesta is None:
            fallidos[acto_id] = "No es un cruce cierto: revíselo uno por uno."
            continue
        try:
            await actos.confirmar(
                db,
                acto_id,
                propuesta,
                persona=usuario.correo,
                rol=usuario.rol,
                hoy=indicadores.hoy_local(),
            )
            hechos.append(acto_id)
        except actos.ErrorActos as exc:
            fallidos[acto_id] = str(exc)
    return {"confirmados": hechos, "fallidos": fallidos}


@router.post("/actos/{acto_id}/descartar")
async def descartar_acto(acto_id: int, usuario: _Registra, db: Db) -> dict[str, object]:
    try:
        await actos.descartar(db, acto_id, usuario.correo)
    except actos.ErrorActos as exc:
        raise HTTPException(422, str(exc)) from None
    return {"descartado": True}

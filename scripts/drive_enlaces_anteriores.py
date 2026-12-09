"""Recupera el enlace de los PDF que se archivaron en Drive antes de que
MemorIA guardara su id (docs/seguimiento-solicitudes.md).

Recorre `Actas/`, `Oficios/` y `Resoluciones/` en la carpeta de MemorIA. El
nombre de cada archivo es determinista (`<Tipo>_<número>_<programa>_<AAAAMMDD>.pdf`,
app/services/drive/archivo.py), así que se cruza sin modelo:

- un acta, con su fila de `actas_comite` (programa, año y consecutivo);
- un oficio o una resolución, con el caso cuyo número registrado en
  Notificaciones y cuyo programa coinciden, si es uno solo.

Lo que no cruza con certeza se lista y no se liga. Se corre una vez, dentro
del contenedor del servicio de actas, desde el repositorio ligado con
`railway link` al servicio fcen_bot:

    railway ssh uv run --no-dev python scripts/drive_enlaces_anteriores.py            # solo muestra
    railway ssh uv run --no-dev python scripts/drive_enlaces_anteriores.py --aplicar  # además guarda
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.conexion import Conexion  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.programas import DIRECCIONES, PROGRAMAS  # noqa: E402
from app.db.session import connect  # noqa: E402
from app.services import documentos  # noqa: E402
from app.services.drive import archivo  # noqa: E402
from app.services.drive import cliente as drive  # noqa: E402

_TIPO = {v: k for k, v in archivo.ETIQUETA_TIPO.items()}
_CLAVES = sorted({*PROGRAMAS, *DIRECCIONES}, key=len, reverse=True)
_NOMBRE = re.compile(
    r"^(?P<tipo>" + "|".join(map(re.escape, _TIPO)) + r")_(?P<numero>.+?)_"
    r"(?P<programa>" + "|".join(map(re.escape, _CLAVES)) + r")_(?P<fecha>\d{8})\.pdf$"
)


def leer_nombre(nombre: str) -> tuple[str, str, str, date] | None:
    m = _NOMBRE.match(nombre)
    if not m:
        return None
    f = m.group("fecha")
    try:
        fecha = date(int(f[:4]), int(f[4:6]), int(f[6:]))
    except ValueError:
        return None
    return _TIPO[m.group("tipo")], m.group("numero"), m.group("programa"), fecha


async def _pdfs(
    cliente: drive.ClienteDrive, carpeta: str, ruta: str
) -> list[tuple[str, str, str]]:
    """(id, nombre, ruta) de cada PDF bajo la carpeta."""
    salida: list[tuple[str, str, str]] = []
    for a in await cliente.listar(carpeta):
        if a.carpeta:
            salida += await _pdfs(cliente, a.id, f"{ruta}/{a.nombre}")
        elif a.nombre.lower().endswith(".pdf"):
            salida.append((a.id, a.nombre, f"{ruta}/{a.nombre}"))
    return salida


async def _caso_del_acto(db: Conexion, numero: str, programa: str) -> int | None:
    cur = await db.execute(
        "SELECT n.caso_id, n.numero FROM notificaciones n JOIN casos c ON c.id = n.caso_id"
        " WHERE c.programa = ? AND n.numero IS NOT NULL",
        (programa,),
    )
    ids = [
        int(r[0]) for r in await cur.fetchall() if archivo._seguro(str(r[1])) == numero
    ]
    return ids[0] if len(ids) == 1 else None


async def _main(aplicar: bool) -> None:
    cliente = drive.obtener()
    if cliente is None:
        sys.exit("Faltan las variables DRIVE_* en este servicio.")
    db = await connect()
    try:
        ya = {
            str(r[0])
            for r in await (
                await db.execute("SELECT drive_id FROM documentos_drive")
            ).fetchall()
        }
        raiz = settings.drive_carpeta_id
        ligados = sin_cruce = 0
        for tipo, carpeta in archivo.CARPETA_TIPO.items():
            existente = next(
                (
                    a
                    for a in await cliente.listar(raiz)
                    if a.carpeta and a.nombre == carpeta
                ),
                None,
            )
            if existente is None:
                continue
            for drive_id, nombre, ruta in await _pdfs(cliente, existente.id, carpeta):
                if drive_id in ya:
                    continue
                datos = leer_nombre(nombre)
                if datos is None or datos[0] != tipo:
                    print(f"  sin cruce (nombre no reconocido): {ruta}")
                    sin_cruce += 1
                    continue
                _, numero, programa, fecha = datos
                acta_id = caso_id = None
                if tipo == "acta":
                    acta_id = await documentos.acta_comite_de(
                        db, programa, fecha, numero
                    )
                    ok = acta_id is not None
                else:
                    caso_id = await _caso_del_acto(db, numero, programa)
                    ok = caso_id is not None
                if not ok:
                    print(f"  sin cruce: {ruta}")
                    sin_cruce += 1
                    continue
                print(f"  {'liga' if aplicar else 'ligaría'}: {ruta}")
                ligados += 1
                if aplicar:
                    await documentos.registrar(
                        db,
                        documentos.Registro(
                            tipo=tipo,
                            numero=numero,
                            fecha=fecha,
                            programa=programa,
                            drive_id=drive_id,
                            ruta=ruta,
                            archivado_por="script drive_enlaces_anteriores",
                            acta_comite_id=acta_id,
                        ),
                        [caso_id] if caso_id is not None else [],
                    )
        if aplicar:
            await db.commit()
        print(
            f"{ligados} {'ligados' if aplicar else 'por ligar'}; {sin_cruce} sin cruce."
        )
    finally:
        await db.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--aplicar", action="store_true", help="guarda los enlaces")
    asyncio.run(_main(p.parse_args().aplicar))

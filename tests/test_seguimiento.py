"""Registro de seguimiento de las solicitudes (Excel). Datos ficticios."""

from __future__ import annotations

import io
import json
from datetime import date
from urllib.parse import unquote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.api.web import crear_router
from app.core.conexion import Conexion
from app.core.config import settings
from app.db.session import connect
from app.services import documentos, seguimiento
from app.services.drive import cliente as drive
from tests.test_drive import DriveFalso, _pdf
from tests.test_drive import configurado as configurado  # noqa: F401
from tests.web.test_web import _token, web  # noqa: F401

CORTE = date(2026, 12, 7)


async def _caso(
    db: Conexion,
    *,
    programa: str = "ing_fisica",
    direccion: str = "ciencias_naturales",
    tipos: list[str] | None = None,
    fecha: str | None = "2026-03-02",
    creado: str = "2026-03-03 15:00:00",
    sentido: str = "aprobar",
    estado: str = "cerrado",
    n: int = 1,
) -> int:
    ficha = {
        "nombre_estudiante": f"Estudiante Ficticio {n:02d}",
        "documento": f"1000000{n:03d}",
        "tipos": tipos if tipos is not None else ["cancelacion"],
        "fecha_solicitud": fecha,
    }
    cur = await db.execute(
        "INSERT INTO casos (chat_id, user_id, direccion, programa, estado, sentido,"
        " extraccion_json, creado) VALUES (1, 1, ?, ?, ?, ?, ?, ?)",
        (direccion, programa, estado, sentido, json.dumps(ficha), creado),
    )
    return int(cur.lastrowid or 0)


async def _decision(
    db: Conexion, caso_id: int, sentido: str, fecha: str = "2026-03-20"
) -> None:
    await db.execute(
        "INSERT INTO decisiones_consejo (caso_id, acta_id, decision_id, instancia,"
        " sentido, texto_decision, acta_numero, acta_fecha, fragmento, confirmado_por)"
        " VALUES (?, 1, 1, 'facultad', ?, 'APROBADO', '012', ?, 'fragmento ficticio',"
        " 'persona@unal.edu.co')",
        (caso_id, sentido, fecha),
    )


async def _acto(db: Conexion, caso_id: int, numero: str | None, drive_id: str) -> None:
    await db.execute(
        "INSERT INTO notificaciones (caso_id, acto, numero, fecha_expedicion,"
        " registrado_por) VALUES (?, 'oficio', ?, '2026-03-25', 's@unal.edu.co')",
        (caso_id, numero),
    )
    if drive_id:
        await documentos.registrar(
            db,
            documentos.Registro(
                tipo="oficio",
                numero=numero or "",
                fecha=date(2026, 3, 25),
                programa="ing_fisica",
                drive_id=drive_id,
                ruta=f"Oficios/2026/{drive_id}.pdf",
                archivado_por="s@unal.edu.co",
            ),
            [caso_id],
        )


@pytest.fixture
async def db():  # type: ignore[no-untyped-def]
    conexion = await connect()
    await conexion.execute(
        "INSERT INTO actas_consejo (id, instancia, numero, fecha, texto, subido_por)"
        " VALUES (1, 'facultad', '012', '2026-03-20', 'acta ficticia', 'x@unal.edu.co')"
    )
    yield conexion
    await conexion.close()


async def _sembrar(db: Conexion) -> dict[str, int]:
    ids = {
        "aprobada": await _caso(db, n=1),
        "negada": await _caso(db, n=2, sentido="no_aprobar"),
        "sin_acto": await _caso(db, n=3, tipos=["homologacion", "cancelacion"]),
        "pendiente": await _caso(db, n=4, tipos=["permiso_academico"]),
        "aplazada": await _caso(db, n=5),
        "matematicas": await _caso(
            db, n=6, programa="matematicas", direccion="matematicas"
        ),
        # Fecha leída posterior al registro: cuenta la del registro.
        "mala_fecha": await _caso(
            db, n=7, fecha="2026-12-30", creado="2026-04-01 15:00:00"
        ),
    }
    # No entran: de otro año, descartado.
    await _caso(db, n=8, fecha="2025-11-20", creado="2025-11-21 15:00:00")
    await _caso(db, n=9, estado="descartado")
    await _decision(db, ids["aprobada"], "aprobo")
    await _decision(db, ids["negada"], "no_aprobo")
    await _decision(db, ids["sin_acto"], "aprobo")
    await _decision(db, ids["aplazada"], "aplazo")
    await _decision(db, ids["matematicas"], "aprobo")
    await _acto(db, ids["aprobada"], "Mz.FCEN.1.004-100-2026", "id-aprobada")
    # La negada tiene su oficio archivado, pero el registro no lo enlaza.
    await _acto(db, ids["negada"], "Mz.FCEN.1.004-101-2026", "id-negada")
    await _acto(db, ids["sin_acto"], "Mz.FCEN.1.004-102-2026", "")
    # Acta 3 de 2026 del comité de Ing. Física, firmada y archivada.
    await db.execute(
        "INSERT INTO firmas (id, direccion, programa, radicado, numero_acta,"
        " fecha_sesion, hora, lugar, caso_ids, firmante, firmado_por, rol, canal,"
        " con_imagen) VALUES (1, 'ciencias_naturales', 'ing_fisica',"
        " 'Mz.FCEN.1.021-050-26', '3', '2026-03-10', '10:00', 'Sala', '[]',"
        " 'Profesor Ficticio', 'a@unal.edu.co', 'administrativa', 'web', 0)"
    )
    await db.execute(
        "INSERT INTO actas_comite (id, direccion, programa, anio, numero,"
        " fecha_sesion, estado, firma_id, canal) VALUES (1, 'ciencias_naturales',"
        " 'ing_fisica', 2026, 3, '2026-03-10', 'firmada', 1, 'web')"
    )
    for clave in ("aprobada", "negada", "sin_acto"):
        await db.execute(
            "INSERT INTO acta_comite_casos (acta_id, caso_id) VALUES (1, ?)",
            (ids[clave],),
        )
    acta = await documentos.acta_comite_de(
        db, "ing_fisica", date(2026, 3, 10), "Acta 003"
    )
    assert acta == 1
    await documentos.registrar(
        db,
        documentos.Registro(
            tipo="acta",
            numero="003",
            fecha=date(2026, 3, 10),
            programa="ing_fisica",
            drive_id="id-acta",
            ruta="Actas/2026/acta.pdf",
            archivado_por="a@unal.edu.co",
            acta_comite_id=acta,
        ),
    )
    await db.commit()
    return ids


async def test_lee_cada_solicitud(db: Conexion) -> None:
    ids = await _sembrar(db)
    filas = {f.caso_id: f for f in await seguimiento.leer(db, 2026)}
    assert set(filas) == set(ids.values())

    a = filas[ids["aprobada"]]
    assert a.ingreso == date(2026, 3, 2)
    assert a.estudiante == "Estudiante Ficticio 01" and a.documento == "1000000001"
    assert a.modalidad == "cancelación de asignaturas"
    assert (a.acta_comite, a.sesion, a.solicitudes_acta) == (
        "003-2026",
        date(2026, 3, 10),
        3,
    )
    assert a.oficio_consejo == "Mz.FCEN.1.021-050-26"
    assert a.enlace_acta_comite == documentos.enlace("id-acta")
    assert a.recomendacion == "Recomendar aprobar"
    assert (a.instancia, a.acta_consejo, a.decision) == (
        "Consejo de Facultad",
        "012",
        "Aprobó",
    )
    assert a.enlace_acto == "https://drive.google.com/file/d/id-aprobada/view"
    assert a.dias == 18 and a.observacion == ""

    negada = filas[ids["negada"]]
    assert negada.decision == "No aprobó"
    assert negada.numero_acto == "Mz.FCEN.1.004-101-2026"
    assert negada.enlace_acto == ""  # sin enlace, como pidió la Vicedecanatura

    sin_acto = filas[ids["sin_acto"]]
    assert sin_acto.otros == "cancelación de asignaturas"
    assert sin_acto.observacion == "Aprobada sin acto archivado en Drive"

    pendiente = filas[ids["pendiente"]]
    assert pendiente.decision == seguimiento.PENDIENTE_ACTA
    assert pendiente.acta_comite == "" and pendiente.dias is None
    assert pendiente.observacion == "Recomendada; falta el acta del Consejo"

    aplazada = filas[ids["aplazada"]]
    assert aplazada.decision == "Aplazó" and aplazada.dias is None
    assert (
        filas[ids["matematicas"]].observacion == "Acto sin registrar en Notificaciones"
    )
    assert filas[ids["mala_fecha"]].ingreso == date(2026, 4, 1)

    solo_area = await seguimiento.leer(db, 2026, "matematicas")
    assert [f.caso_id for f in solo_area] == [ids["matematicas"]]


def _libro(contenido: bytes):  # type: ignore[no-untyped-def]
    return load_workbook(io.BytesIO(contenido))


async def test_tres_libros_con_la_misma_forma(db: Conexion) -> None:
    await _sembrar(db)
    filas = await seguimiento.leer(db, 2026)

    facultad = _libro(seguimiento.xlsx(filas, seguimiento.facultad(), 2026, CORTE))
    assert facultad.sheetnames[:4] == [
        "Tablero",
        "Todas",
        "Ing. Física",
        "Ing. Biológica",
    ]
    assert "Doctorado Matemáticas" in facultad.sheetnames
    assert facultad.sheetnames[-2:] == ["listas", "Léeme"]
    todas = facultad["Todas"]
    assert todas.max_row == 2 + len(filas)
    titulos = [c.value for c in todas[2]]
    assert titulos[:3] == ["Caso", "Área curricular", "Programa"]
    assert "Estudiante" in titulos and "Enlace al acto" in titulos
    enlace = todas.cell(3, titulos.index("Enlace al acto") + 1)
    assert enlace.value == "Abrir"
    assert enlace.hyperlink is not None
    assert enlace.hyperlink.target == documentos.enlace("id-aprobada")

    tablero = facultad["Tablero"]
    assert tablero["B3"].value == "(Todos)"
    assert tablero["Z3"].value == '=IF($B$3="(Todos)","*",$B$3)'
    # «Aprobadas» cuenta sobre la columna «Decisión» de «Todas», con el selector.
    letra_dec = chr(ord("A") + titulos.index("Decisión"))
    letra_prog = chr(ord("A") + titulos.index("Programa"))
    aprobadas = str(tablero["B9"].value)
    assert f"'Todas'!${letra_dec}$3" in aprobadas
    assert f"'Todas'!${letra_prog}$3" in aprobadas and "$Z$3" in aprobadas
    modalidades = [tablero.cell(r, 1).value for r in range(21, 21 + 29)]
    assert modalidades[0] == "Inscripción extemporánea de asignaturas"
    assert modalidades[-1] == "Otras solicitudes"

    area = _libro(seguimiento.xlsx(filas, seguimiento.area("matematicas"), 2026, CORTE))
    assert area.sheetnames == [
        "Tablero",
        "Todas",
        "Matemáticas",
        "Ciencias de la Computación",
        "Estadística",
        "listas",
        "Léeme",
    ]
    assert area["Todas"].max_row == 3
    assert [c.value for c in area["listas"]["A"]] == [
        "(Todos)",
        "Matemáticas",
        "Ciencias de la Computación",
        "Estadística",
    ]

    prog = _libro(
        seguimiento.xlsx(filas, seguimiento.programa("ing_fisica"), 2026, CORTE)
    )
    assert prog.sheetnames == ["Tablero", "Ing. Física", "listas", "Léeme"]
    assert prog["Tablero"]["B3"].value == "Ingeniería Física"
    assert "'Ing. Física'!" in str(prog["Tablero"]["B6"].value)


async def test_sin_datos_personales(db: Conexion) -> None:
    await _sembrar(db)
    filas = await seguimiento.leer(db, 2026)
    libro = _libro(
        seguimiento.xlsx(filas, seguimiento.facultad(), 2026, CORTE, anonimo=True)
    )
    textos = {
        str(c.value) for ws in libro for fila in ws.iter_rows() for c in fila if c.value
    }
    assert not any("Ficticio" in t or "1000000" in t for t in textos)
    assert "Estudiante" not in [c.value for c in libro["Todas"][2]]
    assert seguimiento.nombre_xlsx(seguimiento.facultad(), 2026, True).endswith(
        "(sin datos personales).xlsx"
    )


def test_ano() -> None:
    assert seguimiento.ano_de("", CORTE) == 2026
    assert seguimiento.ano_de("2025", CORTE) == 2025
    with pytest.raises(seguimiento.AnoInvalido):
        seguimiento.ano_de("26", CORTE)


# ---------------------------------------------------------------------------
# Web
# ---------------------------------------------------------------------------


def _web(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(settings, "bot_servicio", "actas")
    app = FastAPI()
    app.include_router(crear_router("actas"))
    return TestClient(app)


def _archivo(r) -> str:  # type: ignore[no-untyped-def]
    cabecera = r.headers["content-disposition"]
    return unquote(cabecera.split("''", 1)[1])


async def test_web_cada_quien_su_libro(
    db: Conexion, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _sembrar(db)
    c = _web(monkeypatch)
    url = "/api/web/actas/seguimiento/xlsx?anio=2026"

    decana = await _token("decana@unal.edu.co", "decanatura")
    r = c.get(url, headers=decana)
    assert r.status_code == 200
    assert _archivo(r) == "Seguimiento 2026 - Facultad.xlsx"
    r = c.get(url + "&area=matematicas", headers=decana)
    assert _archivo(r) == "Seguimiento 2026 - Matemáticas y Estadística.xlsx"

    adm = await _token("adm@unal.edu.co", "administrativa", "ciencias_naturales")
    r = c.get(url, headers=adm)
    assert _archivo(r) == "Seguimiento 2026 - Ciencias Naturales.xlsx"
    assert "Matemáticas" not in _libro(r.content).sheetnames
    r = c.get(url + "&programa=ing_fisica", headers=adm)
    assert _archivo(r) == "Seguimiento 2026 - Ingeniería Física.xlsx"
    assert c.get(url + "&programa=matematicas", headers=adm).status_code == 404
    assert c.get(url + "&area=matematicas", headers=adm).status_code == 404
    assert c.get(url.replace("2026", "26"), headers=adm).status_code == 422

    comite = await _token("comite@unal.edu.co", "comite", "ciencias_naturales")
    assert c.get(url, headers=comite).status_code == 403

    libros = c.get("/api/web/actas/seguimiento", headers=adm).json()["libros"]
    assert libros[0] == {
        "area": "ciencias_naturales",
        "programa": "",
        "nombre": "Área Curricular de Ciencias Naturales",
    }
    assert {x["programa"] for x in libros[1:]} == {"ing_fisica", "ing_biologica", "mcf"}
    libros = c.get("/api/web/actas/seguimiento", headers=decana).json()["libros"]
    assert libros[0]["nombre"] == seguimiento.FACULTAD
    assert len(libros) == 1 + 3 + 11


async def test_archivar_guarda_el_enlace(
    db: Conexion, configurado: DriveFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El acta firmada que sube el área queda ligada a su fila de actas_comite,
    y el oficio de la Secretaría, a su caso."""
    ids = await _sembrar(db)
    await db.execute("DELETE FROM documento_casos")
    await db.execute("DELETE FROM documentos_drive")
    await db.commit()
    c = _web(monkeypatch)
    adm = await _token("adm@unal.edu.co", "administrativa", "ciencias_naturales")
    r = c.post(
        "/api/web/actas/archivo/acta",
        data={"programa": "ing_fisica", "numero": "3", "fecha": "2026-03-10"},
        files={"pdf": ("acta.pdf", _pdf("Acta firmada"), "application/pdf")},
        headers=adm,
    )
    assert r.status_code == 200, r.text
    assert r.json()["enlace"].startswith("https://drive.google.com/file/d/")

    sec = await _token("sec@unal.edu.co", "secretaria")
    r = c.post(
        f"/api/web/actas/secretaria/casos/{ids['aprobada']}/archivo",
        files={"pdf": ("oficio.pdf", _pdf("Oficio firmado"), "application/pdf")},
        headers=sec,
    )
    assert r.status_code == 200, r.text

    filas = {f.caso_id: f for f in await seguimiento.leer(db, 2026)}
    assert filas[ids["aprobada"]].enlace_acta_comite.startswith("https://drive")
    assert filas[ids["aprobada"]].enlace_acto == r.json()["enlace"]
    assert isinstance(drive.obtener(), DriveFalso)


async def test_copias_vivas_en_drive(db: Conexion, configurado: DriveFalso) -> None:
    await _sembrar(db)
    rutas = await seguimiento.publicar_en_drive(db, configurado, "raiz", CORTE)
    assert rutas == [
        "Seguimiento/2026/Seguimiento 2026 - Facultad.xlsx",
        "Seguimiento/2026/Ciencias Naturales/Seguimiento 2026 - Ciencias Naturales.xlsx",
        "Seguimiento/2026/Matemáticas y Estadística/"
        "Seguimiento 2026 - Matemáticas y Estadística.xlsx",
        "Seguimiento/2026/Posgrados de Ciencias Exactas/"
        "Seguimiento 2026 - Posgrados de Ciencias Exactas.xlsx",
    ]
    assert set(configurado.archivos()) == set(rutas)
    # La noche siguiente se reemplazan, no se duplican.
    await seguimiento.publicar_en_drive(db, configurado, "raiz", CORTE)
    assert len(configurado.archivos()) == 4
    assert sum(1 for x in configurado.llamadas if x.startswith("reemplazar")) == 4


async def test_acta_del_consejo_en_drive(
    db: Conexion,
    configurado: DriveFalso,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,  # type: ignore[no-untyped-def]
) -> None:
    from app.services.drive import acta_consejo

    monkeypatch.setattr(settings, "media_dir", tmp_path)
    ids = await _sembrar(db)
    acta_consejo.guardar_pdf(1, b"PK\x03\x04 un docx")  # un Word no se guarda
    assert await acta_consejo.archivar_si_falta(db, 1, "x@unal.edu.co") is None
    acta_consejo.guardar_pdf(1, _pdf("Acta del Consejo firmada"))
    enlace = await acta_consejo.archivar_si_falta(db, 1, "x@unal.edu.co")
    assert enlace and enlace.startswith("https://drive.google.com/file/d/")
    assert set(configurado.archivos()) == {
        "Actas Consejo/2026/Acta_012_facultad_20260320.pdf"
    }
    # La segunda confirmación no lo sube otra vez.
    assert await acta_consejo.archivar_si_falta(db, 1, "x@unal.edu.co") is None
    filas = {f.caso_id: f for f in await seguimiento.leer(db, 2026)}
    assert filas[ids["negada"]].enlace_acta_consejo == enlace
    assert filas[ids["pendiente"]].enlace_acta_consejo == ""


def test_script_lee_los_nombres_del_archivo() -> None:
    import importlib.util
    from pathlib import Path

    ruta = Path(__file__).parents[1] / "scripts" / "drive_enlaces_anteriores.py"
    spec = importlib.util.spec_from_file_location("drive_enlaces_anteriores", ruta)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    assert modulo.leer_nombre("Acta_003_posgrados_matematicas_20261030.pdf") == (
        "acta",
        "003",
        "posgrados_matematicas",
        date(2026, 10, 30),
    )
    assert modulo.leer_nombre(
        "Resolución_Res.CFCEN-012-2026_ing_fisica_20260325.pdf"
    ) == ("resolucion", "Res.CFCEN-012-2026", "ing_fisica", date(2026, 3, 25))
    assert modulo.leer_nombre("Acta_019_ing_fisica_20261331.pdf") is None
    assert modulo.leer_nombre("otro.pdf") is None

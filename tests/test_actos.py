"""Carga en lote de actos firmados: lectura (falsa), cruce y confirmación.
Datos ficticios."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.web import crear_router
from app.core.conexion import Conexion
from app.core.config import settings
from app.db.session import connect
from app.integrations.claude import Resultado
from app.schemas.acto import ActoLeido, CruceActo
from app.schemas.consejo import SentidoConsejo
from app.services import actos, anexos, notificaciones, seguimiento
from tests.test_drive import DriveFalso, _pdf
from tests.test_drive import configurado as configurado  # noqa: F401
from tests.web.test_web import _token, web  # noqa: F401

HOY = date(2026, 4, 10)


def _texto(doc: str, numero: str, decision: str = "APRUEBA", acta: str = "012") -> str:
    """Texto ficticio de un oficio de la Secretaría (más de 200 caracteres)."""
    return (
        f"Manizales, 25 de marzo de 2026\n{numero}\n\nEstudiante Ficticio Uno con "
        f"DNI {doc}\nPrograma Curricular de Ingeniería Física\n\nAsunto: "
        "Cancelación Asignatura sin pérdida de créditos 2026-1S.\n\nEl Consejo de "
        "la Facultad de Ciencias Exactas y Naturales en sesión del 20 de marzo de "
        f"2026, Acta {acta}, {decision} la solicitud de cancelación de la "
        "asignatura Termodinámica en el periodo académico 2026-1S."
    )


def _leido(
    doc: str, numero: str, decision: str = "APRUEBA", acta: str = "012"
) -> ActoLeido:
    texto = _texto(doc, numero, decision, acta)
    fragmento = texto.split("\n\n")[-1]
    return ActoLeido(
        encabezado=None,
        numero=numero,
        fecha="25 de marzo de 2026",
        nombre_estudiante="Estudiante Ficticio Uno",
        documento=doc,
        programa="Ingeniería Física",
        acta_consejo=f"Acta {acta}",
        texto_decision=decision,
        fragmento=fragmento,
    )


class LectorFalso:
    """Devuelve la lectura preparada para cada archivo, por su nombre."""

    def __init__(self) -> None:
        self.lecturas: dict[str, ActoLeido | None] = {}
        self.llamadas: list[dict[str, Any]] = []

    async def leer_documento(self, **kw: Any) -> Resultado:
        self.llamadas.append(kw)
        nombre = kw["texto"].split("(", 1)[1].split(")", 1)[0]
        leido = self.lecturas.get(nombre)
        return Resultado(leido, 100, 20, None if leido else "sin lectura")


@pytest.fixture
def lector(monkeypatch: pytest.MonkeyPatch, tmp_path):  # type: ignore[no-untyped-def]
    falso = LectorFalso()
    anexos.set_lector(falso)  # type: ignore[arg-type]
    monkeypatch.setattr(settings, "media_dir", tmp_path)
    textos: dict[bytes, str] = {}
    monkeypatch.setattr(falso, "textos", textos, raising=False)

    async def texto(datos: bytes, extension: str) -> str:
        return textos.get(datos, "")

    monkeypatch.setattr(actos.formatos, "texto_de_archivo", texto)
    yield falso
    anexos.set_lector(None)


async def _caso(db: Conexion, doc: str, sentido: str = "aprobo", n: int = 1) -> int:
    ficha = {
        "nombre_estudiante": f"Estudiante Ficticio {'Uno' if n == 1 else n}",
        "documento": doc,
        "tipos": ["cancelacion"],
        "fecha_solicitud": "2026-03-02",
    }
    cur = await db.execute(
        "INSERT INTO casos (chat_id, user_id, direccion, programa, estado, sentido,"
        " extraccion_json, creado) VALUES (1, 1, 'ciencias_naturales', 'ing_fisica',"
        " 'decidido_consejo', 'aprobar', ?, '2026-03-03 15:00:00')",
        (json.dumps(ficha),),
    )
    caso_id = int(cur.lastrowid or 0)
    await db.execute(
        "INSERT INTO decisiones_consejo (caso_id, acta_id, decision_id, instancia,"
        " sentido, texto_decision, acta_numero, acta_fecha, fragmento, confirmado_por)"
        " VALUES (?, 1, 1, 'facultad', ?, 'APROBADO', '012', '2026-03-20', 'f',"
        " 'persona@unal.edu.co')",
        (caso_id, sentido),
    )
    await db.commit()
    return caso_id


@pytest.fixture
async def db():  # type: ignore[no-untyped-def]
    conexion = await connect()
    await conexion.execute(
        "INSERT INTO actas_consejo (id, instancia, numero, fecha, texto, subido_por)"
        " VALUES (1, 'facultad', '012', '2026-03-20', 'acta ficticia', 'x@unal.edu.co')"
    )
    await conexion.commit()
    yield conexion
    await conexion.close()


# ---------------------------------------------------------------------------
# Reglas fijas
# ---------------------------------------------------------------------------


def test_tipo_y_fecha() -> None:
    assert actos.tipo_de(ActoLeido(numero="Res.CFCEN-012-2026")) == "resolucion"
    assert (
        actos.tipo_de(ActoLeido(numero="012", encabezado="RESOLUCIÓN")) == "resolucion"
    )
    assert actos.tipo_de(ActoLeido(numero="Mz.FCEN.1.004-245-2026")) == "oficio"
    assert actos.fecha_de("Manizales, 25 de marzo de 2026") == date(2026, 3, 25)
    assert actos.fecha_de("5 de Mayo del 2026") == date(2026, 5, 5)
    assert actos.fecha_de("25/03/2026") == date(2026, 3, 25)
    assert actos.fecha_de("2026-03-25") == date(2026, 3, 25)
    assert actos.fecha_de("31 de febrero de 2026") is None
    assert actos.fecha_de("marzo") is None


def _cand(caso_id: int, doc: str, **kw: Any) -> actos.Candidato:
    base: dict[str, Any] = {
        "caso_id": caso_id,
        "documento": doc,
        "nombre": "Estudiante Ficticio Uno",
        "programa": "ing_fisica",
        "sentido": SentidoConsejo.APROBO,
        "acta_numero": "12",
        "con_acto": False,
    }
    return actos.Candidato(**(base | kw))


def test_cruce() -> None:
    num = "Mz.FCEN.1.004-245-2026"
    leido = _leido("1000000001", num)
    texto = _texto("1000000001", num)
    cierto = actos.cruzar(
        leido, texto, [_cand(1, "1000000001"), _cand(2, "1000000002")]
    )
    assert (cierto.cruce, cierto.caso_id) == (CruceActo.CIERTO, 1)

    def motivo(*cands: actos.Candidato, **kw: Any) -> str | None:
        p = actos.cruzar(kw.get("leido", leido), kw.get("texto", texto), list(cands))
        assert p.cruce == CruceActo.DUDA
        return p.motivo

    assert "escaneado" in str(motivo(_cand(1, "1000000001"), texto=None))
    assert "varios" in str(motivo(_cand(1, "1000000001"), _cand(2, "1000000001")))
    assert "acta" in str(motivo(_cand(1, "1000000001", acta_numero="13")))
    assert "No aprobó" in str(
        motivo(_cand(1, "1000000001", sentido=SentidoConsejo.NO_APROBO))
    )
    assert "ya tiene" in str(motivo(_cand(1, "1000000001", con_acto=True)))
    assert "nombre" in str(motivo(_cand(1, "1000000009")))
    inventado = leido.model_copy(update={"fragmento": "El Consejo APRUEBA todo."})
    assert "literal" in str(motivo(_cand(1, "1000000001"), leido=inventado))
    sin_doc = leido.model_copy(update={"documento": None})
    p = actos.cruzar(sin_doc, texto, [_cand(1, "1000000001")])
    assert p.cruce == CruceActo.DUDA and p.candidatos == (1,)


# ---------------------------------------------------------------------------
# Carga, confirmación y enlace en el registro
# ---------------------------------------------------------------------------


def _web(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(settings, "bot_servicio", "actas")
    app = FastAPI()
    app.include_router(crear_router("actas"))
    return TestClient(app)


def _archivo(lector: LectorFalso, nombre: str, doc: str, numero: str, **kw: Any):  # type: ignore[no-untyped-def]
    datos = _pdf(f"Acto {nombre}")
    lector.textos[datos] = _texto(doc, numero, **kw)  # type: ignore[attr-defined]
    lector.lecturas[nombre] = _leido(doc, numero, **kw)
    return ("archivos", (nombre, datos, "application/pdf"))


async def test_carga_confirma_y_enlaza(
    db: Conexion,
    lector: LectorFalso,
    configurado: DriveFalso,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uno = await _caso(db, "1000000001")
    dos = await _caso(db, "1000000002", sentido="no_aprobo", n=2)
    c = _web(monkeypatch)
    sec = await _token("sec@unal.edu.co", "secretaria")
    archivos = [
        _archivo(lector, "oficio1.pdf", "1000000001", "Mz.FCEN.1.004-245-2026"),
        # El acto dice «APRUEBA» y el Consejo registró «no aprobó»: duda.
        _archivo(lector, "oficio2.pdf", "1000000002", "Mz.FCEN.1.004-246-2026"),
        ("archivos", ("roto.pdf", _pdf("ilegible"), "application/pdf")),
    ]
    r = c.post("/api/web/actas/secretaria/actos", files=archivos, headers=sec)
    assert r.status_code == 200, r.text
    leidos = {a["archivo"]: a for a in r.json()["actos"]}
    assert leidos["oficio1.pdf"]["cruce"] == "cierto"
    assert leidos["oficio1.pdf"]["caso"]["id"] == uno
    assert leidos["oficio2.pdf"]["cruce"] == "duda"
    assert leidos["oficio2.pdf"]["caso"]["id"] == dos
    assert leidos["roto.pdf"]["cruce"] == "sin_lectura"
    assert all(x["modelo"] == settings.actos_modelo for x in lector.llamadas)
    # Nada se escribió todavía en los casos.
    assert await notificaciones.registro_de(db, uno) is None
    assert configurado.archivos() == {}

    # El mismo PDF otra vez: se omite.
    r = c.post("/api/web/actas/secretaria/actos", files=archivos[:1], headers=sec)
    assert r.json()["omitidos"] == ["oficio1.pdf: ya estaba cargado."]

    # Confirmar en bloque solo confirma los ciertos.
    ids = [leidos[n]["id"] for n in ("oficio1.pdf", "oficio2.pdf")]
    r = c.post(
        "/api/web/actas/secretaria/actos/confirmar-ciertos",
        json={"ids": ids},
        headers=sec,
    )
    assert r.json()["confirmados"] == [ids[0]]
    assert ids[1] in {int(k) for k in r.json()["fallidos"]}
    registro = await notificaciones.registro_de(db, uno)
    assert registro is not None
    assert registro.numero == "Mz.FCEN.1.004-245-2026"
    assert registro.fecha_expedicion == date(2026, 3, 25)
    assert any(
        r.endswith(".pdf") and "Oficios/2026" in r for r in configurado.archivos()
    )
    filas = {f.caso_id: f for f in await seguimiento.leer(db, 2026)}
    assert filas[uno].enlace_acto.startswith("https://drive.google.com/file/d/")

    # El dudoso lo asigna una persona; la negada se archiva pero el registro
    # no la enlaza.
    r = c.post(
        f"/api/web/actas/secretaria/actos/{ids[1]}/confirmar",
        json={
            "caso_id": dos,
            "tipo": "oficio",
            "numero": "Mz.FCEN.1.004-246-2026",
            "fecha": "2026-03-25",
        },
        headers=sec,
    )
    assert r.status_code == 200, r.text
    filas = {f.caso_id: f for f in await seguimiento.leer(db, 2026)}
    assert filas[dos].numero_acto == "Mz.FCEN.1.004-246-2026"
    assert filas[dos].enlace_acto == ""

    pendientes = c.get("/api/web/actas/secretaria/actos", headers=sec).json()["actos"]
    assert [a["archivo"] for a in pendientes] == ["roto.pdf"]
    r = c.post(
        f"/api/web/actas/secretaria/actos/{pendientes[0]['id']}/descartar",
        headers=sec,
    )
    assert r.status_code == 200
    assert c.get("/api/web/actas/secretaria/actos", headers=sec).json()["actos"] == []

    adm = await _token("adm@unal.edu.co", "administrativa", "ciencias_naturales")
    assert c.get("/api/web/actas/secretaria/actos", headers=adm).status_code == 403


async def test_no_pisa_lo_registrado(
    db: Conexion,
    lector: LectorFalso,
    configurado: DriveFalso,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uno = await _caso(db, "1000000001")
    await notificaciones.guardar(
        db,
        uno,
        notificaciones.Registro(
            numero="Mz.FCEN.1.004-999-2026", fecha_expedicion=date(2026, 3, 24)
        ),
        "sec@unal.edu.co",
    )
    c = _web(monkeypatch)
    sec = await _token("sec@unal.edu.co", "secretaria")
    archivos = [_archivo(lector, "oficio1.pdf", "1000000001", "Mz.FCEN.1.004-245-2026")]
    acto = c.post(
        "/api/web/actas/secretaria/actos", files=archivos, headers=sec
    ).json()["actos"][0]
    cuerpo = {
        "caso_id": uno,
        "tipo": "oficio",
        "numero": "Mz.FCEN.1.004-245-2026",
        "fecha": "2026-03-25",
    }
    url = f"/api/web/actas/secretaria/actos/{acto['id']}/confirmar"
    r = c.post(url, json=cuerpo, headers=sec)
    assert r.status_code == 409
    assert "Mz.FCEN.1.004-999-2026" in r.json()["detail"]
    assert configurado.archivos() == {}
    r = c.post(url, json={**cuerpo, "reemplazar": True}, headers=sec)
    assert r.status_code == 200, r.text
    registro = await notificaciones.registro_de(db, uno)
    assert registro is not None and registro.numero == "Mz.FCEN.1.004-245-2026"

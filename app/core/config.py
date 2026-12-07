"""Configuración del bot. Todo lo secreto llega por variables de entorno."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import TypeAdapter, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parents[2]


def _es_verdadero(valor: object) -> bool:
    # El mismo parser que usa Pydantic para el campo (acepta y, t, on, 1…).
    try:
        return TypeAdapter(bool).validate_python(valor)
    except ValueError:
        return False


def _ids(valor: str) -> frozenset[int]:
    """Ids de Telegram separados por comas (o punto y coma)."""
    partes = valor.replace(";", ",").split(",")
    return frozenset(int(i) for i in (x.strip() for x in partes) if i.isdigit())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Servicio actual del bot (actas, admision, calidad, oportunidades)
    bot_servicio: Literal["actas", "admision", "calidad", "oportunidades"] = "actas"

    # Entorno de práctica (capacitaciones): base propia en <DATA_DIR>/practica/,
    # sin envíos a Telegram y con datos ficticios. Ver docs/entorno-practica.md.
    memoria_practica: bool = False

    # Telegram
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    # Código que una administrativa envía con /start para registrarse.
    invite_code: str = ""
    max_users: int = 4

    # Rutas internas (cron de GitHub Actions)
    internal_cron_secret: str = ""

    # Decanatura (Decana y vicedecanos): ids de Telegram, separados por comas.
    # Solo ellos reciben /resumen y el resumen semanal.
    decanatura_telegram_ids: str = ""
    # El cron del lunes no envía nada si esto es false.
    resumen_semanal_activo: bool = True
    # Días sin movimiento a partir de los cuales un caso sale como alerta.
    resumen_dias_sin_movimiento: int = 7
    # Secreto compartido por los tres servicios para /internal/cifras; con él,
    # actas pide a calidad y admisión sus conteos agregados (nunca su base).
    resumen_secret: str = ""
    # URL pública de los servicios de calidad y admisión (solo en actas).
    resumen_calidad_url: str = ""
    resumen_admision_url: str = ""
    # Administradores en Telegram: ids separados por comas. Pueden usar
    # /indicadores, igual que la decanatura.
    admin_telegram_ids: str = ""
    # Vicedecanatura Académica: ids de Telegram que reciben el consolidado del
    # reporte mensual de indicadores.
    vicedecanatura_telegram_ids: str = ""
    # El cron del día 1 solo envía el reporte mensual si esto es true. Apagado
    # por defecto: se enciende cuando el área y la Vicedecanatura lo aprueben.
    reporte_mensual_activo: bool = False
    # Columnas del Excel de indicadores (mientras llega la plantilla oficial de
    # Calidad; ver docs/indicadores.md).
    indicadores_path: Path = RAIZ / "config" / "indicadores.yaml"
    # Al confirmar una decisión del acta del Consejo, avisar por Telegram a las
    # personas del área del caso. Apagado por defecto.
    aviso_consejo_telegram: bool = False
    # Firma y datos de contacto del borrador del oficio de notificación del
    # Consejo de Facultad (docs/oficios-consejo.md). Vacíos salen en amarillo
    # para que la Secretaría los complete; los nombres no van en el código.
    secretaria_facultad_nombre: str = ""
    secretaria_facultad_cargo: str = "Secretario(a) de Facultad"
    secretaria_facultad_correo: str = ""
    secretaria_facultad_extension: str = ""
    presidente_consejo_nombre: str = ""
    presidente_consejo_cargo: str = "Presidente(a)"

    # Claude
    anthropic_api_key: str = ""
    # Solo si la API key no pertenece a un workspace de la Console: el ID del
    # workspace al que se cobra (wrkspc_...).
    anthropic_workspace_id: str = ""
    extraction_model: str = "claude-sonnet-5-5"
    correction_model: str = "claude-sonnet-5-5"
    extraction_max_tokens: int = 8000
    # El acta del Consejo trae muchas decisiones: salida más larga.
    acta_consejo_max_tokens: int = 16000
    # Tope del texto del acta que se envía al modelo (unas 40 páginas).
    acta_consejo_max_caracteres: int = 150_000
    extraction_timeout_seconds: float = 90.0
    # Lado mayor de las imágenes antes de enviarlas al modelo (controla tokens).
    max_image_side: int = 1568
    # Lectura de los anexos del estudiante (app/services/anexos.py): modelo,
    # esfuerzo (low, medium, high…) y topes de lo que se le envía.
    anexos_modelo: str = "claude-sonnet-5-5"
    anexos_esfuerzo: str = "medium"
    anexos_max_tokens: int = 8000
    anexos_max_caracteres: int = 30_000
    anexos_max_paginas: int = 10
    # Lectura de los actos firmados que la Secretaría sube en lote
    # (app/services/actos.py): muchos llegan escaneados, con sello y firma
    # encima del texto (docs/seguimiento-solicitudes.md).
    actos_modelo: str = "claude-opus-5-5"
    actos_esfuerzo: str = "medium"
    actos_max_tokens: int = 4000
    actos_max_paginas: int = 6
    actos_por_carga: int = 40
    # Precios en USD por millón de tokens, para el comando /costo.
    precio_input_mtok: float = 2.0
    precio_output_mtok: float = 10.0

    # Periodo académico: con la fecha de inicio de clases se calcula la semana
    # en la que llegó cada solicitud (Acuerdo 027 de 2024).
    periodo_actual: str = "2026-2S"
    periodo_inicio: date | None = None

    # Jurados de Trabajo de Grado que se presentan como mínimo. No es norma:
    # es instrucción del Consejo de Facultad (reunión del 28-oct-2026). El
    # valor por defecto está en config/solicitudes.yaml; si JURADOS_MINIMO se
    # define, tiene prioridad.
    jurados_minimo: int | None = None

    # Rutas de decisión y umbrales de las solicitudes (lo edita la
    # Vicedecanatura Académica; ver docs/solicitudes.md).
    solicitudes_path: Path = RAIZ / "config" / "solicitudes.yaml"

    # Almacenamiento. Si DB_PATH, MEDIA_DIR u OUTPUT_DIR no se definen, se
    # derivan de DATA_DIR por servicio: <DATA_DIR>/<servicio>/... En Docker,
    # DATA_DIR=/data (el volumen).
    data_dir: Path = Path("data")
    db_path: Path = Path("data/actas/fcen.db")
    media_dir: Path = Path("data/actas/media")
    output_dir: Path = Path("data/actas/out")
    # Imágenes de firma de quien firma por cada programa: <clave>.png o .jpg.
    # Viven en el volumen, nunca en el repositorio (docs/integrantes-y-firmas.md).
    firmas_dir: Path = Path("data/actas/firmas")
    # Postgres (opcional). Con DATABASE_URL, la base va a Postgres en el
    # esquema DB_SCHEMA (por defecto, el nombre del servicio; en práctica,
    # practica_<servicio>). Sin ella, SQLite en DB_PATH. media y out siguen en
    # DATA_DIR. Ver docs/base-de-datos.md.
    database_url: str = ""
    db_schema: str = ""

    # Conversión a PDF
    soffice_bin: str = "soffice"
    pdf_timeout_seconds: float = 120.0

    # Google Drive: copia nocturna de la base y archivo oficial de documentos
    # firmados (docs/respaldo-drive.md). Sin las cuatro primeras, apagado.
    drive_client_id: str = ""
    drive_client_secret: str = ""
    drive_refresh_token: str = ""
    drive_carpeta_id: str = ""
    drive_respaldos_conservar: int = 30
    # Serie y subserie documental del índice de actas de comités (por
    # confirmar con la Vicedecanatura; docs/respaldo-drive.md).
    drive_actas_serie: str = "ACTAS"
    drive_actas_subserie: str = "ACTAS DE COMITÉS ASESORES DE PROGRAMAS CURRICULARES"
    # Copia viva del registro de seguimiento (Facultad y cada área) en
    # Drive, reemplazada cada noche (docs/seguimiento-solicitudes.md).
    seguimiento_drive_activo: bool = False

    # Nombre de la representación estudiantil de cada comité que la tiene. Es
    # un dato personal: no va en el repositorio. Formato
    # «clave=Nombre Apellido», separados por punto y coma; por ejemplo
    # REPRESENTANTES_ESTUDIANTILES="matematicas=Persona Ficticia".
    representantes_estudiantiles: str = ""

    timezone: str = "America/Bogota"
    log_level: str = "INFO"

    @property
    def representantes_por_programa(self) -> dict[str, str]:
        pares = (p.partition("=") for p in self.representantes_estudiantiles.split(";"))
        return {
            clave.strip(): " ".join(nombre.split())
            for clave, _, nombre in pares
            if clave.strip() and nombre.strip()
        }

    @property
    def ids_decanatura(self) -> frozenset[int]:
        return _ids(self.decanatura_telegram_ids)

    @property
    def ids_admin(self) -> frozenset[int]:
        return _ids(self.admin_telegram_ids)

    @property
    def ids_vicedecanatura(self) -> frozenset[int]:
        return _ids(self.vicedecanatura_telegram_ids)

    @field_validator("periodo_inicio", mode="before")
    @classmethod
    def _fecha_vacia(cls, valor: object) -> object:
        # En .env.example la variable viene vacía: eso es "sin configurar".
        return None if valor == "" else valor

    @field_validator("jurados_minimo", mode="before")
    @classmethod
    def _entero_vacio(cls, valor: object) -> object:
        return None if valor == "" else valor

    @model_validator(mode="before")
    @classmethod
    def _rutas_por_defecto(cls, datos: Any) -> Any:
        if not isinstance(datos, dict):
            return datos
        datos = dict(datos)
        servicio = str(datos.get("bot_servicio") or "actas")
        data_dir = Path(str(datos.get("data_dir") or "data"))
        practica = _es_verdadero(datos.get("memoria_practica"))
        base = data_dir / "practica" / servicio if practica else data_dir / servicio
        # Actas ya desplegado guardaba todo en <DATA_DIR>/fcen.db, media y out.
        # Si esa base existe y la nueva no, se sigue usando: así un despliegue
        # no deja huérfanos los casos ni los usuarios registrados.
        if (
            not practica
            and servicio == "actas"
            and not datos.get("db_path")
            and (data_dir / "fcen.db").exists()
            and not (base / "fcen.db").exists()
        ):
            base = data_dir
        if not datos.get("db_schema"):
            datos["db_schema"] = f"practica_{servicio}" if practica else servicio
        for campo, nombre in (
            ("db_path", "fcen.db"),
            ("media_dir", "media"),
            ("output_dir", "out"),
            ("firmas_dir", "firmas"),
        ):
            if not datos.get(campo):  # ausente o vacío en el .env
                datos[campo] = base / nombre
        return datos

    @model_validator(mode="after")
    def _aislamiento(self) -> Self:
        if self.memoria_practica:
            # La práctica nunca toca la base de producción ni escribe a Telegram.
            raiz = (self.data_dir / "practica").resolve()
            for ruta in (self.db_path, self.media_dir, self.output_dir):
                if not ruta.resolve().is_relative_to(raiz):
                    raise ValueError(
                        f"MEMORIA_PRACTICA=true exige rutas dentro de {raiz}; "
                        f"recibió {ruta}."
                    )
            # Sin cifras de producción en el resumen.
            self.resumen_secret = ""
            self.resumen_calidad_url = ""
            self.resumen_admision_url = ""
            self.telegram_bot_token = ""
            self.telegram_webhook_secret = ""
        if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", self.db_schema):
            raise ValueError(f"DB_SCHEMA={self.db_schema!r} no es un esquema válido.")
        if self.memoria_practica and not self.db_schema.startswith("practica_"):
            raise ValueError("MEMORIA_PRACTICA=true exige un esquema practica_*.")
        # Un servicio nunca usa la base de actas (AGENTS.md).
        if self.bot_servicio != "actas" and self.db_schema == "actas":
            raise ValueError(
                f"DB_SCHEMA=actas es el esquema de actas; "
                f"el servicio {self.bot_servicio} necesita el suyo."
            )
        if self.bot_servicio != "actas":
            legado = {
                self.data_dir / "fcen.db",
                Path("data/fcen.db"),
                Path("/data/fcen.db"),
            }
            if self.db_path in legado or "actas" in self.db_path.parts:
                raise ValueError(
                    f"DB_PATH={self.db_path} es la base de actas; "
                    f"el servicio {self.bot_servicio} necesita la suya."
                )
        return self


settings = Settings()

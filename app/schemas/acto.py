"""Lectura de un acto firmado (oficio o resolución del Consejo de Facultad).

El modelo solo copia lo que dice el acto. El tipo, la fecha, el sentido y el
caso al que corresponde salen de reglas fijas (app/services/actos.py), y una
persona confirma cada asociación antes de registrarla.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class ActoLeido(BaseModel):
    """Salida estructurada del modelo para un oficio o una resolución."""

    encabezado: str | None = Field(
        default=None,
        description="La palabra que dice qué documento es ('RESOLUCIÓN', 'OFICIO'), "
        "si aparece",
    )
    numero: str | None = Field(
        default=None,
        description="Radicado del acto tal como aparece (p. ej. "
        "'Mz.FCEN.1.004-245-2026' o 'Res.CFCEN-012-2026')",
    )
    fecha: str | None = Field(
        default=None,
        description="Fecha del acto tal como aparece (p. ej. '25 de marzo de 2026')",
    )
    nombre_estudiante: str | None = Field(
        default=None, description="Nombre del estudiante tal como aparece"
    )
    documento: str | None = Field(
        default=None, description="Documento del estudiante; solo dígitos"
    )
    programa: str | None = Field(
        default=None, description="Programa curricular, tal como aparece"
    )
    acta_consejo: str | None = Field(
        default=None,
        description="Número del acta del Consejo que se cita, tal como aparece",
    )
    texto_decision: str = Field(
        default="",
        description="Las palabras exactas que dicen lo decidido (p. ej. 'APRUEBA', "
        "'NO APRUEBA'), copiadas carácter por carácter",
    )
    fragmento: str = Field(
        default="",
        description="El párrafo completo de la decisión, copiado carácter por "
        "carácter, sin resumir ni corregir",
    )


class CruceActo(StrEnum):
    CIERTO = "cierto"  # un solo caso y todo coincide: se confirma en bloque
    DUDA = "duda"  # hay que asignarlo a mano o descartarlo
    SIN_LECTURA = "sin_lectura"  # el modelo no lo pudo leer


class EstadoActo(StrEnum):
    PENDIENTE = "pendiente"
    CONFIRMADO = "confirmado"
    DESCARTADO = "descartado"

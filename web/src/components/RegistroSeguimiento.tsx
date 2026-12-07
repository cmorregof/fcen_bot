"use client";

import { useEffect, useState } from "react";
import { Mensaje } from "@/components/Pantalla";
import { guardarArchivo, llamar } from "@/lib/api";

type Libro = { area: string; programa: string; nombre: string };
type Opciones = { ano: number; libros: Libro[] };

// Registro de seguimiento de las solicitudes (docs/seguimiento-solicitudes.md).
// Cada persona ve solo los libros de su alcance: la Facultad, un área o un
// programa. El libro lleva nombres y documentos, salvo que se pida sin ellos.
export function RegistroSeguimiento({ token }: { token: string | null }) {
  const [opciones, setOpciones] = useState<Opciones | null>(null);
  const [elegido, setElegido] = useState(0);
  const [ano, setAno] = useState("");
  const [anonimo, setAnonimo] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [bajando, setBajando] = useState(false);

  useEffect(() => {
    if (!token) return;
    llamar<Opciones>("actas", "/actas/seguimiento", { token })
      .then((o) => {
        setOpciones(o);
        setAno(String(o.ano));
      })
      .catch((e: Error) => setError(e.message));
  }, [token]);

  const descargar = async () => {
    if (!opciones) return;
    const libro = opciones.libros[elegido];
    const q = new URLSearchParams({ anio: ano, area: libro.area, programa: libro.programa });
    if (anonimo) q.set("anonimo", "true");
    setError(null);
    setBajando(true);
    try {
      const datos = await llamar<Blob>("actas", `/actas/seguimiento/xlsx?${q}`, { token });
      const nombre = libro.nombre.replace("Programa: ", "").replace("Área Curricular de ", "");
      guardarArchivo(datos, `Seguimiento ${ano} - ${nombre}${anonimo ? " (sin datos personales)" : ""}.xlsx`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBajando(false);
    }
  };

  if (!opciones) return error ? <Mensaje tipo="error">{error}</Mensaje> : null;

  return (
    <section>
      <h2>Registro de seguimiento de solicitudes</h2>
      <p className="ayuda">
        Una fila por solicitud, con su acta del comité, la decisión del Consejo y el enlace al acto cuando fue aprobada.
        Trae un tablero con las cifras por modalidad y un selector de programa. Lleva nombres y documentos: no lo
        reenvíe.
      </p>
      <label htmlFor="libro">Libro</label>
      <select id="libro" value={elegido} onChange={(e) => setElegido(Number(e.target.value))}>
        {opciones.libros.map((l, i) => (
          <option key={`${l.area}-${l.programa}`} value={i}>
            {l.nombre}
          </option>
        ))}
      </select>
      <label htmlFor="ano-seguimiento">
        Año
        <span className="ayuda">Cuenta las solicitudes por su fecha de ingreso.</span>
      </label>
      <input id="ano-seguimiento" value={ano} onChange={(e) => setAno(e.target.value)} inputMode="numeric" />
      <label>
        <input type="checkbox" checked={anonimo} onChange={(e) => setAnonimo(e.target.checked)} /> Sin datos
        personales (para anexar a un informe)
      </label>
      <div className="botones">
        <button type="button" className="secundario" onClick={descargar} disabled={bajando}>
          {bajando ? "Preparando…" : "Descargar registro (Excel)"}
        </button>
      </div>
      {error ? <Mensaje tipo="error">{error}</Mensaje> : null}
    </section>
  );
}

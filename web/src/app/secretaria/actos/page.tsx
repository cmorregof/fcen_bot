"use client";

import { useCallback, useEffect, useState } from "react";
import { Mensaje, Pantalla } from "@/components/Pantalla";
import { ErrorApi, llamar } from "@/lib/api";
import { useSesion } from "@/lib/sesion";

type CasoCorto = {
  id: number;
  programa: string;
  estudiante: string;
  documento: string;
  decision: string;
  acta_consejo: string;
  fecha_acta: string;
  numero_registrado: string;
  expedicion_registrada: string;
};

type Acto = {
  id: number;
  archivo: string;
  con_texto: boolean;
  leido: {
    numero: string | null;
    fecha: string | null;
    nombre_estudiante: string | null;
    documento: string | null;
    acta_consejo: string | null;
    texto_decision: string;
    fragmento: string;
  } | null;
  tipo: "oficio" | "resolucion" | null;
  numero: string | null;
  fecha: string | null;
  sentido: string | null;
  cruce: "cierto" | "duda" | "sin_lectura";
  motivo: string | null;
  caso: CasoCorto | null;
  candidatos: CasoCorto[];
};

const casoTexto = (c: CasoCorto) =>
  `#${c.id} Â· ${c.estudiante || "sin nombre"} Â· ${c.documento || "sin documento"} Â· ${c.programa} Â· ${c.decision} (acta ${c.acta_consejo || "â€”"})`;

function Leido({ a }: { a: Acto }) {
  return (
    <ul className="ayuda">
      <li>
        LeÃ­do: {a.tipo === "resolucion" ? "ResoluciÃ³n" : "Oficio"} {a.numero || "sin nÃºmero"}, {a.fecha || "sin fecha"}
        {a.con_texto ? "" : " Â· PDF escaneado"}
      </li>
      {a.leido ? (
        <>
          <li>
            Estudiante: {a.leido.nombre_estudiante || "â€”"} Â· {a.leido.documento || "â€”"} Â· acta del Consejo{" "}
            {a.leido.acta_consejo || "â€”"}
          </li>
          <li>
            DecisiÃ³n: Â«{a.leido.texto_decision}Â» ({a.sentido || "sin sentido"})
          </li>
        </>
      ) : null}
    </ul>
  );
}

function Revisar({
  a,
  token,
  alTerminar,
  verPdf,
}: {
  a: Acto;
  token: string | null;
  alTerminar: (texto: string) => void;
  verPdf: (id: number) => void;
}) {
  const opciones = a.candidatos.length ? a.candidatos : a.caso ? [a.caso] : [];
  const [caso, setCaso] = useState(String(a.caso?.id ?? opciones[0]?.id ?? ""));
  const [tipo, setTipo] = useState(a.tipo ?? "oficio");
  const [numero, setNumero] = useState(a.numero ?? "");
  const [fecha, setFecha] = useState(a.fecha ?? "");
  const [conflicto, setConflicto] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const confirmar = async (reemplazar: boolean) => {
    setError(null);
    try {
      await llamar("actas", `/actas/secretaria/actos/${a.id}/confirmar`, {
        token,
        metodo: "POST",
        json: { caso_id: Number(caso), tipo, numero, fecha, reemplazar },
      });
      alTerminar(`${a.archivo}: archivado y ligado al caso #${caso}.`);
    } catch (e) {
      if (e instanceof ErrorApi && e.estado === 409) setConflicto(e.message);
      else setError((e as Error).message);
    }
  };

  const descartar = async () => {
    try {
      await llamar("actas", `/actas/secretaria/actos/${a.id}/descartar`, { token, metodo: "POST" });
      alTerminar(`${a.archivo}: descartado.`);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div className="tarjeta">
      <strong>{a.archivo}</strong>
      <Mensaje tipo="info">{a.motivo || "Revise la lectura."}</Mensaje>
      <Leido a={a} />
      <label htmlFor={`caso-${a.id}`}>Caso</label>
      {opciones.length ? (
        <select id={`caso-${a.id}`} value={caso} onChange={(e) => setCaso(e.target.value)}>
          {opciones.map((c) => (
            <option key={c.id} value={c.id}>
              {casoTexto(c)}
            </option>
          ))}
        </select>
      ) : (
        <input id={`caso-${a.id}`} value={caso} onChange={(e) => setCaso(e.target.value)} placeholder="NÃºmero del caso" />
      )}
      <label htmlFor={`tipo-${a.id}`}>Acto</label>
      <select id={`tipo-${a.id}`} value={tipo} onChange={(e) => setTipo(e.target.value as "oficio" | "resolucion")}>
        <option value="oficio">Oficio</option>
        <option value="resolucion">ResoluciÃ³n</option>
      </select>
      <label htmlFor={`numero-${a.id}`}>NÃºmero</label>
      <input id={`numero-${a.id}`} value={numero} onChange={(e) => setNumero(e.target.value)} />
      <label htmlFor={`fecha-${a.id}`}>Fecha de expediciÃ³n</label>
      <input id={`fecha-${a.id}`} type="date" value={fecha} onChange={(e) => setFecha(e.target.value)} />
      {conflicto ? (
        <Mensaje tipo="error">
          {conflicto}{" "}
          <button type="button" className="secundario" onClick={() => confirmar(true)}>
            Usar el nÃºmero y la fecha de este acto
          </button>
        </Mensaje>
      ) : null}
      {error ? <Mensaje tipo="error">{error}</Mensaje> : null}
      <div className="botones">
        <button type="button" onClick={() => confirmar(false)} disabled={!caso || !numero || !fecha}>
          Confirmar y archivar
        </button>
        <button type="button" className="secundario" onClick={() => verPdf(a.id)}>
          Ver PDF
        </button>
        <button type="button" className="secundario" onClick={descartar}>
          Descartar
        </button>
      </div>
    </div>
  );
}

export default function PaginaActos() {
  const { token } = useSesion();
  const t = token("actas");
  const [lista, setLista] = useState<Acto[]>([]);
  const [marcados, setMarcados] = useState<Set<number>>(new Set());
  const [reviso, setReviso] = useState(false);
  const [archivos, setArchivos] = useState<FileList | null>(null);
  const [leyendo, setLeyendo] = useState(false);
  const [avisos, setAvisos] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  const cargarLista = useCallback(async () => {
    if (!t) return;
    try {
      const r = await llamar<{ actos: Acto[] }>("actas", "/actas/secretaria/actos", { token: t });
      setLista(r.actos);
      setMarcados(new Set(r.actos.filter((a) => a.cruce === "cierto").map((a) => a.id)));
      setReviso(false);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [t]);

  useEffect(() => {
    cargarLista();
  }, [cargarLista]);

  const leer = async () => {
    if (!archivos?.length) return;
    const form = new FormData();
    Array.from(archivos).forEach((f) => form.append("archivos", f));
    setError(null);
    setLeyendo(true);
    try {
      const r = await llamar<{ omitidos: string[] }>("actas", "/actas/secretaria/actos", { token: t, metodo: "POST", form });
      setAvisos(r.omitidos);
      await cargarLista();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLeyendo(false);
    }
  };

  const confirmarCiertos = async () => {
    setError(null);
    try {
      const r = await llamar<{ confirmados: number[]; fallidos: Record<string, string> }>(
        "actas",
        "/actas/secretaria/actos/confirmar-ciertos",
        { token: t, metodo: "POST", json: { ids: Array.from(marcados) } },
      );
      setAvisos([
        `${r.confirmados.length} actos archivados y ligados a su caso.`,
        ...Object.entries(r.fallidos).map(([id, motivo]) => `Acto ${id}: ${motivo}`),
      ]);
      await cargarLista();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const verPdf = async (id: number) => {
    try {
      const datos = await llamar<Blob>("actas", `/actas/secretaria/actos/${id}/pdf`, { token: t });
      window.open(URL.createObjectURL(datos), "_blank");
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const terminar = (texto: string) => {
    setAvisos([texto]);
    cargarLista();
  };

  const ciertos = lista.filter((a) => a.cruce === "cierto");
  const dudosos = lista.filter((a) => a.cruce !== "cierto");

  return (
    <Pantalla
      titulo="Cargar actos firmados"
      servicio="actas"
      roles={["secretaria", "admin"]}
      hace={[
        "Lee varios oficios o resoluciones firmados a la vez (PDF o un ZIP con PDF).",
        "Propone el caso de cada uno con una regla fija: documento, acta del Consejo y sentido ya registrado.",
        "Al confirmar, archiva el PDF en Drive, guarda su enlace y completa el nÃºmero y la fecha en Notificaciones.",
      ]}
      noHace={[
        "No decide ni cambia la decisiÃ³n del Consejo: solo la compara con el acto.",
        "No archiva nada sin su confirmaciÃ³n.",
        "No cambia un nÃºmero o una fecha ya registrados sin que usted lo elija.",
      ]}
    >
      <label htmlFor="actos">
        Actos firmados
        <span className="ayuda">PDF o ZIP. Un modelo (Opus) copia los datos de cada acto; usted confirma.</span>
      </label>
      <input id="actos" type="file" multiple accept=".pdf,.zip" onChange={(e) => setArchivos(e.target.files)} />
      <div className="botones">
        <button type="button" onClick={leer} disabled={leyendo || !archivos?.length}>
          {leyendo ? "Leyendoâ€¦" : "Leer actos"}
        </button>
      </div>
      {error ? <Mensaje tipo="error">{error}</Mensaje> : null}
      {avisos.length ? (
        <Mensaje tipo="info">
          {avisos.map((a) => (
            <div key={a}>{a}</div>
          ))}
        </Mensaje>
      ) : null}

      <h2>Cruce cierto ({ciertos.length})</h2>
      {ciertos.length === 0 ? (
        <p className="ayuda">Ninguno pendiente.</p>
      ) : (
        <>
          <p className="ayuda">
            El documento, el acta del Consejo y el sentido coinciden con un solo caso. Revise la lista antes de confirmar.
          </p>
          <div className="tabla">
            <table>
              <thead>
                <tr>
                  <th></th>
                  <th>Archivo</th>
                  <th>Acto</th>
                  <th>Caso</th>
                  <th>DecisiÃ³n leÃ­da</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {ciertos.map((a) => (
                  <tr key={a.id}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`Marcar ${a.archivo}`}
                        checked={marcados.has(a.id)}
                        onChange={(e) => {
                          const s = new Set(marcados);
                          if (e.target.checked) s.add(a.id);
                          else s.delete(a.id);
                          setMarcados(s);
                        }}
                      />
                    </td>
                    <td>{a.archivo}</td>
                    <td>
                      {a.tipo === "resolucion" ? "ResoluciÃ³n" : "Oficio"} {a.numero} Â· {a.fecha}
                    </td>
                    <td>{a.caso ? casoTexto(a.caso) : "â€”"}</td>
                    <td>Â«{a.leido?.texto_decision}Â»</td>
                    <td>
                      <button type="button" className="secundario" onClick={() => verPdf(a.id)}>
                        Ver PDF
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <label>
            <input type="checkbox" checked={reviso} onChange={(e) => setReviso(e.target.checked)} /> RevisÃ© la lista
          </label>
          <div className="botones">
            <button type="button" onClick={confirmarCiertos} disabled={!reviso || marcados.size === 0}>
              Confirmar y archivar los marcados ({marcados.size})
            </button>
          </div>
        </>
      )}

      <h2>Para revisar uno por uno ({dudosos.length})</h2>
      {dudosos.length === 0 ? <p className="ayuda">Ninguno pendiente.</p> : null}
      {dudosos.map((a) => (
        <Revisar key={a.id} a={a} token={t} alTerminar={terminar} verPdf={verPdf} />
      ))}
    </Pantalla>
  );
}

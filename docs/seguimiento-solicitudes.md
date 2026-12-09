# Registro de seguimiento de las solicitudes estudiantiles

**Estado: implementado.** El código está en `app/services/seguimiento.py` (libros), `app/services/documentos.py` (enlaces), `app/services/actos.py` (carga de actos firmados) y `app/services/drive/acta_consejo.py` (acta del Consejo en Drive). Las decisiones abiertas se cerraron el 9 de diciembre de 2026 (ver «Decisiones»).

La Vicedecanatura Académica (profesor Francinelli) pidió una hoja de cálculo con el registro de cada solicitud, por área curricular y por programa. Debe traer la fecha de ingreso, el acta del comité asesor que la trató, el sentido de la decisión y el enlace a la resolución cuando fue aprobada. Además pidió un tablero con las cifras por modalidad para el informe de fin de año.

Casi todo el dato ya está en MemorIA. Faltan dos cosas: guardar el enlace de cada documento que se archiva en Drive y una forma rápida de asociar los actos firmados con sus casos. Esta propuesta reutiliza lo que hay y agrega solo eso.

## Qué ya existe y se reutiliza

| Pieza | Dónde | Qué aporta al registro |
|---|---|---|
| Ficha del caso | `casos.extraccion_json` | Estudiante, documento, fecha de la solicitud, trámites |
| Acta del comité | `actas_comite`, `acta_comite_casos` | Número, fecha de la sesión y casos de cada acta |
| Firma | `firmas` | Radicado del oficio del comité al Consejo |
| Acta del Consejo | `decisiones_consejo` (`docs/indicadores.md`) | Instancia, número y fecha del acta, sentido y texto literal de la decisión |
| Notificaciones | `notificaciones` (`docs/notificaciones.md`) | Acto (oficio o resolución), número y fecha de expedición |
| Archivo oficial | `app/services/drive/archivo.py` (`docs/respaldo-drive.md`) | Carpetas por tipo, año, área y programa, con índice electrónico |
| Rutas de decisión | `config/solicitudes.yaml` | Las 29 modalidades y quién decide cada una |
| Excel de estadísticas | `app/services/estadisticas_consejo.py` | Forma de contar los trámites, que se mantiene |

## El Excel

Las estadísticas se las piden a la secretaría de cada programa, y la decanatura y la vicedecanatura necesitan ver toda la Facultad. Por eso hay tres niveles de libro, que salen de la misma consulta y tienen la misma forma:

| Libro | Contenido | Para quién |
|---|---|---|
| **Facultad** (libro madre) | Los 11 programas | Decana, vicedecana, Secretaría de Facultad y admin |
| **Área curricular** | Los programas de esa área | Las administrativas del área |
| **Programa** | Un solo programa | La secretaría de ese programa, si tiene una persona propia |

Como los tres salen de la misma consulta y con el mismo corte, las cifras de un programa son idénticas en su libro, en el del área y en el de la Facultad. Nadie arma su propio conteo.

Cada libro lleva estas hojas, en este orden:

1. **Tablero**, solo cifras. Arriba tiene un selector de programa: «(Todos)» o uno de los programas del libro. Todas las cifras del tablero se filtran con él. Así una administrativa saca las estadísticas de un programa sin pedir otro archivo.
2. **Todas**, con una fila por solicitud del alcance del libro. No va en el libro de un solo programa.
3. **Una hoja por programa**, con las mismas columnas que «Todas». Se ordenan por área curricular.
4. **Léeme**, con la definición y la fuente de cada columna, la fecha de corte y las salvedades.

### Columnas de la base de datos (Todas y cada programa)

Una fila es un caso de MemorIA, porque el Consejo decide caso por caso (`decisiones_consejo` tiene un solo sentido por caso). Si un caso trae varios trámites, el primero es el principal y los demás van en «Otros trámites».

| Grupo | Columna | De dónde sale |
|---|---|---|
| Solicitud | Caso | Número del caso en MemorIA |
| | Área curricular, Programa | `casos.direccion`, `casos.programa` |
| | Fecha de ingreso | Fecha del correo o del formato leída en la ficha. Si falta o es posterior al registro, la fecha de registro (la misma regla de los indicadores) |
| | Estudiante, Documento | Ficha del caso |
| | Modalidad | Trámite principal, con el título de `TITULOS_TIPO` |
| | Otros trámites | Los demás trámites de la ficha |
| Comité asesor | Acta del comité | Número y año, por ejemplo `019-2026` |
| | Fecha de la sesión | `actas_comite.fecha_sesion` |
| | Solicitudes en el acta | Cuántos casos tiene esa acta |
| | Oficio al Consejo | Radicado de la firma, `Mz.FCEN.1.0xx-NNN-AA` |
| | Recomendación | Recomendar aprobar, recomendar no aprobar o pendiente |
| | Enlace al acta del comité | Solo si el acta firmada está archivada en Drive |
| Consejo | Instancia | Del acta confirmada; si no hay, la ruta de `config/solicitudes.yaml` |
| | Acta del Consejo | Número y fecha |
| | Decisión | Aprobó, no aprobó, aplazó, otra decisión o pendiente de acta |
| | Texto de la decisión | El texto literal del acta, para las decisiones parciales |
| Respuesta | Acto | Oficio o resolución, con su número y fecha de expedición |
| | Enlace al acto | Solo si la decisión es «aprobó» y el PDF firmado está archivado |
| | Días hasta la decisión | De la fecha de ingreso a la fecha del acta del Consejo |
| | Observación | Lo que falta, por ejemplo «Aprobada sin acto archivado» |

El enlace sale solo para las aprobadas, como pidió la Vicedecanatura. Una negada se registra con su acta y su decisión, sin enlace. Las celdas que faltan y deberían estar (por ejemplo, una aprobada sin acto) salen en amarillo, como en el Excel de tiempos.

### Tablero

Todas las cifras del tablero son fórmulas `CONTAR.SI.CONJUNTO` sobre la hoja «Todas». Así se puede ver de dónde sale cada número, y si alguien corrige una fila, el tablero se actualiza.

- **Resumen del año:** solicitudes recibidas, con recomendación del comité, decididas por el Consejo, aprobadas, no aprobadas, aplazadas, pendientes de acta, porcentaje de aprobación sobre las decididas y días promedio hasta la decisión. La mediana no admite el filtro del selector con una fórmula simple; en el código se calcula en Python, una por programa.
- **Por modalidad:** las 29 modalidades de `config/solicitudes.yaml`, también las que tienen cero, con recibidas, aprobó, no aprobó, aplazó u otra y pendientes, contadas por trámite principal. Así las filas suman el total de solicitudes. Una columna aparte cuenta las veces que la modalidad aparece como trámite adicional de otro caso.
- **Por programa:** una fila por programa del libro, con subtotales por área en el libro de la Facultad. Esta tabla no depende del selector, para comparar programas.
- **Por mes:** recibidas y decididas.
- **Una gráfica de barras** con las modalidades más frecuentes.

### Qué periodo cuenta

El año es el de la **fecha de ingreso** de la solicitud. Es la misma unidad de los indicadores («casos recibidos») y responde a la pregunta del informe: cuántas solicitudes llegaron este año y qué pasó con ellas. El Excel de estadísticas para Calidad cuenta por fecha de la sesión del Consejo; el Léeme lo advierte para que las cifras no se comparen sin esa salvedad.

## Cómo se genera

1. **Descarga desde la web.** Un botón «Registro de seguimiento (Excel)» en la pantalla «Indicadores», con selector de año. Cada persona recibe el libro de su alcance sin elegirlo: la decanatura, el de la Facultad; una administrativa, el de su área. Con `?programa=` sale el libro de un solo programa, dentro del alcance de quien lo pide. El endpoint es `GET /api/web/actas/seguimiento/xlsx?anio=&area=&programa=&anonimo=`; `GET /api/web/actas/seguimiento` lista los libros que cada persona puede pedir. El botón también está en la pantalla de la Secretaría. No usa el modelo.
2. **Copias vivas en Drive (opcional, apagadas por defecto).** El cron nocturno reemplaza cada noche un libro por nivel:

   ```
   MemorIA/Seguimiento/2026/
   ├── Seguimiento 2026 - Facultad.xlsx
   ├── Ciencias Naturales/Seguimiento 2026 - Ciencias Naturales.xlsx
   ├── Matemáticas y Estadística/Seguimiento 2026 - Matemáticas y Estadística.xlsx
   └── Posgrados de Ciencias Exactas/Seguimiento 2026 - Posgrados de Ciencias Exactas.xlsx
   ```

   Cada carpeta de área se comparte con las personas de esa área, y la carpeta del año con la decanatura y la vicedecanatura. Compartir lo hace una persona en Drive, una sola vez. MemorIA no comparte archivos por su cuenta, porque llevan nombres y documentos. Se enciende con `SEGUIMIENTO_DRIVE_ACTIVO=true`.

No propongo enviarlo por Telegram. El libro trae nombres y documentos, y un adjunto en un chat se reenvía con facilidad.

## Quién lo ve

| Rol en la web | Libro | Puede pedir |
|---|---|---|
| Decanatura (decana y vicedecana) y admin | Facultad | El de cualquier área o programa |
| Secretaría de Facultad | Facultad | El de cualquier área o programa |
| Administrativa | Su área curricular | El de cualquier programa de su área |
| Comité | No lo ve | — |

La vicedecana entra con el rol «decanatura»; basta registrarla con ese rol. En MemorIA, la «secretaría de programa» es la administrativa del área: hoy una persona atiende todos los programas de su área. Si un programa tiene su propia secretaria, se registra como administrativa del área y descarga el libro de su programa.

El libro sí lleva nombres y documentos, a diferencia de los indicadores. Sin ellos el registro no sirve para buscar un caso. Hay una variante **sin datos personales** (`?anonimo=true`) que quita estudiante y documento y deja el resto, para anexar al informe.

## El enlace de cada documento

### Lo que falta hoy

`drive.subir` ya devuelve el id del archivo, pero `archivar` lo descarta y guarda solo la ruta legible en la línea del caso. Por eso hoy no hay enlace que poner en el Excel. Tres cambios lo resuelven:

1. Una tabla `documentos_drive` (tipo, número, fecha, programa, `drive_id`, ruta, SHA-256, quién lo archivó) y otra `documento_casos` (documento, caso). Un documento puede cubrir varios casos, como un acta o una resolución colectiva.
2. «Archivar el acta firmada» y «Archivar firmado (PDF)» guardan ahí el id. El acta queda ligada a su fila de `actas_comite` por programa, año y número.
3. El enlace se arma como `https://drive.google.com/file/d/<id>/view`.

Los documentos archivados antes de este cambio no tienen id. El script `scripts/drive_enlaces_anteriores.py` los busca en Drive por nombre de archivo, que es determinista (`<Tipo>_<número>_<programa>_<AAAAMMDD>.pdf`), y llena la tabla. Un acta se liga con su fila de `actas_comite`; un oficio o una resolución, con el único caso de ese programa que tenga ese número en Notificaciones. Lo que no cruza con certeza se lista y no se liga. Sin `--aplicar` solo muestra lo que haría. Se corre en el servicio de actas: `railway ssh uv run --no-dev python scripts/drive_enlaces_anteriores.py`.

### Carga de actos firmados en lote, con el modelo

Hoy la Secretaría archiva el PDF firmado caso por caso, desde la fila de Notificaciones, y antes debe escribir el número y la fecha a mano. Para varios actos a la vez se agrega la pantalla **«Cargar actos firmados»** (Secretaría y admin):

1. **Sube** varios PDF o un ZIP: oficios, resoluciones o actas del Consejo firmadas.
2. **Lee (Opus 5.5).** Para cada PDF, el modelo copia con una herramienta y sin interpretar: tipo de acto, número, fecha, nombre y documento del estudiante, programa, número y fecha del acta del Consejo citada, las palabras exactas de la decisión («APRUEBA», «NO APRUEBA») y el párrafo completo. Si el PDF tiene texto, se envía el texto y cada fragmento se comprueba literal contra él con `es_literal`, la misma regla del acta del Consejo. Si es escaneado, se envían las páginas como imagen y no hay texto contra el cual comprobar; entonces la fila nunca cuenta como cierta.
3. **Cruza, sin modelo.** El documento del estudiante debe coincidir exacto con un caso que ya tenga decisión del Consejo confirmada. Además deben coincidir el número del acta del Consejo y el sentido, que sale del texto literal con la regla fija de `consejo.py`. Con eso, el cruce es **cierto**. Cualquier otra cosa queda **en duda** con sus candidatos: dos casos con el mismo documento, documento ausente, sentido distinto del registrado, acta distinta o PDF escaneado.
4. **Una persona confirma.** Nada se escribe antes. Los ciertos se confirman en bloque con una casilla y un botón, después de verlos listados. Los dudosos se asignan uno por uno o se descartan.
5. **Al confirmar**, MemorIA archiva el PDF con `archivar` (las mismas carpetas e índice), guarda el id en `documentos_drive` y llena el número y la fecha de expedición en Notificaciones si estaban vacíos. Si ya había otro número, no lo cambia: muestra las dos versiones y la persona elige.

El sentido del caso nunca sale de esta lectura. Lo registra el acta del Consejo confirmada. El acto firmado solo se compara con él, y una diferencia es una duda que resuelve una persona.

Las **actas del Consejo** siguen entrando por «Acta del Consejo», que ya las lee y las cruza. El único cambio es que el PDF subido espera en el disco y, cuando una persona confirma la primera decisión de esa acta, se archiva en `MemorIA/Actas Consejo/<año>/Acta_<número>_<instancia>_<AAAAMMDD>.pdf` con su id. Así la columna «Acta del Consejo» del Excel lleva enlace. Un Word no se archiva, y si Drive falla la confirmación sigue igual.

Los límites de la carga van en variables: `ACTOS_MODELO`, `ACTOS_ESFUERZO`, `ACTOS_MAX_TOKENS`, `ACTOS_MAX_PAGINAS` (páginas que se envían de un PDF escaneado) y `ACTOS_POR_CARGA` (PDF por carga).

## Qué modelo en cada paso

Precios de la tabla del repositorio: Sonnet 5.5, 2 y 10 USD por millón de tokens de entrada y salida; Opus 5.5, 4 y 20.

| Paso | Modelo | Por qué | Costo aproximado |
|---|---|---|---|
| Leer un acto firmado (oficio o resolución) | Opus 5.5 | Son documentos cortos, pero muchos llegan escaneados y con sello o firma encima del texto. Opus lee mejor esas páginas, y el costo por documento es pequeño | 0,02 USD con texto (unos 3.000 tokens de entrada y 500 de salida); 0,04 USD escaneado de 2 páginas. Unos 3 USD por 100 actos |
| Leer el acta del Consejo | Sonnet 5.5, como hoy | Ya funciona y tiene la verificación literal. Se puede pasar a Opus con una variable (`ACTA_CONSEJO_MODELO`) si aparecen errores | 0,15 USD por acta de 40 páginas con Sonnet; 0,30 con Opus |
| Cruce con los casos | Ninguno | Es una regla determinista | 0 |
| Excel y tablero | Ninguno | Son consultas a la base | 0 |

El modelo queda en una variable (`ACTOS_MODELO`, por defecto `claude-opus-5-5`) y su consumo entra en `/costo`, como el resto.

## Lo que falta en los datos

1. **Enlaces de Drive.** No se guardan hoy (ver arriba).
2. **Solicitudes anteriores a MemorIA.** Los casos que no pasaron por MemorIA no aparecen. Para el informe de 2026 el registro empieza cuando cada área empezó a usarlo. El Léeme lo dice, con la fecha del primer caso de cada programa.
3. **Decisiones parciales.** El Consejo decide un sentido por caso. Si aprobó una asignatura y negó otra, el sentido queda como «otra decisión» y la columna «Texto de la decisión» trae el texto literal.
4. **Permisos de Drive.** Los archivos son de la cuenta dueña de MemorIA con el alcance `drive.file`. El enlace abre solo para quien tenga acceso a la carpeta `MemorIA`. Hay que compartir la carpeta con la Vicedecanatura y la Secretaría.
5. **No hay rol de Vicedecanatura en la web.** La vicedecana usa «decanatura». Si la Vicedecanatura necesita un rol propio, es un cambio aparte.

## Decisiones (9 dic 2026)

Carlos aprobó las opciones recomendadas. El código ya las aplica.

1. **El enlace del acto.** El «enlace a la resolución» que pide la Vicedecanatura es el enlace al acto de respuesta, sea oficio o resolución. Casi siempre es un oficio de la Secretaría; solo el reingreso aprobado sale por resolución.
2. **Las negadas.** No llevan enlace al acto. Sí llevan el enlace al acta del Consejo, como toda solicitud decidida, porque esa acta también registra la negación.
3. **El año.** Se cuenta por fecha de ingreso de la solicitud. El Léeme advierte que el Excel de Calidad cuenta por fecha de la sesión del Consejo.
4. **Las copias en Drive.** Quedan apagadas. La descarga desde la web basta para empezar, y encenderlas exige compartir antes cada carpeta de área con sus personas. Se encienden con `SEGUIMIENTO_DRIVE_ACTIVO=true`.
5. **La secretaría de programa.** Hoy es la administrativa del área. Si un programa tiene una secretaria propia, se registra como administrativa del área y descarga el libro de su programa. Si debe ver solo su programa, hace falta un rol nuevo, que es un cambio aparte.

## Fuera de alcance

- Cambiar cómo se lee o se cruza el acta del Consejo.
- Importar solicitudes históricas de otros Excel.
- El servicio de admisión.

# Video tutorial de MemorIA para las administrativas

Receta para grabar y narrar el tutorial con el que las administrativas de área curricular aprenden a usar la web de MemorIA. Parte de la receta del video de Convite (`docs/VIDEO_NARRADO.md` en despachoX), que a su vez viene del video de Hefestus. La técnica es la misma: video mudo, guion aprobado antes de generar audio, voz sintética de ElevenLabs por escena, montaje con ffmpeg y música de fondo. Cambian el formato y el contenido.

## Formato

Una serie de cuatro episodios cortos, uno por tarea, en lugar de un solo video largo. Así cada administrativa vuelve al episodio que necesita sin buscar dentro de un video de diez minutos. Cada episodio dura entre dos y cuatro minutos.

| # | Episodio | Pantallas |
|---|---|---|
| 1 | Entrar y preparar un caso | Ingreso con Google, Inicio, Casos del comité, Preparar un caso nuevo (cuatro pasos) |
| 2 | Registrar lo que dijo el comité | Ficha del caso: Resumen, pestaña Comité (recomendación, nota y conceptos) |
| 3 | Firmar y cerrar el acta | Oficio y acta: borradores, «Firmar y cerrar el acta…» |
| 4 | Registrar la decisión del Consejo | Acta del Consejo: subir, leer, revisar y confirmar; bandeja con los filtros |

## Antes de grabar

- **Se graba en el entorno de práctica**, nunca en producción. Producción tiene casos de estudiantes reales y nada de eso puede salir en el video. El entorno de práctica tiene ocho casos ficticios y se configura como dice `docs/entorno-practica.md`. Antes de grabar, comprueba que `https://<servicio-practica-actas>/api/web/entorno` responda `"practica": true`.
- Si el entorno de práctica no está desplegado, se puede grabar en local con `make web-local`. En ese caso la web se sirve compilada (`npm run build` y `npm start` dentro de `web/`), porque el modo de desarrollo muestra un botón de Next.js en la esquina. El ingreso local usa un correo de prueba en vez de Google: el episodio 1 no puede mostrar el ingreso real si se graba así.
- El banner «ENTORNO DE PRÁCTICA · datos ficticios» sale en todas las pantallas. Se deja: le dice a quien ve el video que los datos no son reales.
- Reinicia la práctica justo antes de grabar: **Usuarios → Reiniciar práctica**, en el servicio de actas.
- La cuenta con la que se graba necesita el rol `administrativa` y un área. Su nombre aparece arriba a la derecha en todas las pantallas. Usa una cuenta cuyo nombre se pueda mostrar.
- Leer un caso nuevo (episodio 1) llama al modelo, y en práctica eso solo funciona si el servicio tiene `ANTHROPIC_API_KEY`. Cuesta centavos de dólar por caso. Sin la clave, el episodio 1 muestra el paso 1 con un correo inventado y continúa con uno de los casos sembrados, que ya traen la lectura hecha.
- El correo y los pantallazos que se peguen en el episodio 1 tienen que ser inventados: nombre, documento y código ficticios, como los de los casos sembrados (documentos 1000000xxx).
- Graba cada episodio mudo, a 1080p y 30 cuadros por segundo, con el navegador a pantalla completa y el zoom al 100 %. Teléfono y notificaciones en silencio. La voz va después.
- Mueve el cursor despacio y deja quieta la pantalla dos segundos después de cada clic. La narración necesita tiempo para explicar lo que se ve.

## Prompt para Claude

Cópialo en Claude Code, abierto en la raíz del repositorio y con el conector de ElevenLabs activo. Se corre una vez por episodio. Cambia lo que está entre corchetes.

```
Quiero narrar el episodio [N] del video tutorial de MemorIA, [RUTA_DEL_VIDEO_MUDO.mp4], con voz sintética y música de fondo. MemorIA es la web con la que las administrativas de las áreas curriculares de la Facultad de Ciencias Exactas y Naturales (UNAL Manizales) preparan los casos estudiantiles de los comités asesores. El público son esas administrativas: conocen bien el trámite y no tienen por qué conocer la herramienta. El episodio dura entre dos y cuatro minutos. La receta completa está en docs/video-tutorial.md.

1. Escenas. Mira el video y arma una lista de escenas con su tiempo de inicio en segundos (un escenas.json con {"t", "escena"}). Una escena es una pantalla o una acción: un clic que cambia lo que se ve abre escena nueva. La última entrada es "end" con la duración total.

2. Guion. Parte del borrador del episodio en docs/video-tutorial.md y ajústalo a lo que de verdad se ve en cada escena. Escribe en español de Colombia un texto por escena, en un guion_narracion.md con una tabla: escena, ventana (s), palabras, habla estimada (s), texto. Calcula unas 2,3 palabras por segundo y marca con ⚠ las escenas cuyo texto no cabe en su ventana.
   Estilo: trata a la administrativa de usted, como la web. Frases cortas y declarativas, una idea por frase, tono sereno y amable, sin superlativos ni mercadeo, sin rayas para incisos y sin «no es X, sino Y». Nombra cada botón y cada pestaña con su texto exacto en pantalla, entre comillas si hace falta. Di qué hace la persona y qué hace MemorIA después.
   Reglas de contenido: MemorIA lee y redacta, pero la recomendación la registra la administrativa con un botón, el comité recomienda y el Consejo decide; el guion nunca dice que MemorIA decide o aprueba. No prometas tiempos ahorrados ni cifras que no estén en pantalla. No leas en voz alta nombres, documentos ni radicados: son ficticios, pero el tutorial no debe enseñar a dictarlos. Menciona una vez, al comienzo, que los datos del video son de práctica.
   Muéstrame el guion y espera mi aprobación antes de generar audio.

3. Voz. Usa el conector de ElevenLabs (creative_generate_speech): voz [NOMBRE] (voice_id [ID], de la tabla de docs/video-tutorial.md), el modelo multilingüe más reciente que ofrezca el conector, una generación por escena, y el texto plano de la escena como prompt, sin etiquetas de emoción. Usa la misma voz en los cuatro episodios. Antes de generar, estima el costo y dímelo. Guarda los audios como n01.mp3, n02.mp3, …

4. Montaje por escena con ffmpeg. Cada audio empieza 0,4 s después del inicio de su escena y deja 0,6 s de cola. Si el audio no cabe, se congela el último cuadro de la escena (tpad=stop_mode=clone); nunca se corta la voz. Video en libx264, crf 20, 30 fps, yuv420p; audio en AAC, 160 kb/s, 44,1 kHz estéreo. Une los segmentos con concat y quita los metadatos (-map_metadata -1). El script está en docs/video-tutorial.md.

5. Volumen de la voz: loudnorm I=-16, TP=-1.5, LRA=11.

6. Música. Busca 2 o 3 pistas instrumentales tranquilas con licencia CC BY (Kevin MacLeod en incompetech.com sirve) y móntalas para que yo elija. Usa la misma pista en los cuatro episodios. Mezcla: la pista en bucle con un crossfade de 4 s hasta cubrir la duración, ganancia 0,25, fade de entrada de 2,5 s y de salida de 5 s, atenuada bajo la voz con sidechaincompress (threshold=0.03, ratio=6, attack=30, release=600), luego amix con normalize=0 y loudnorm I=-16 al final. Deja también una versión sin música.

7. Subtítulos. Genera un .srt en español con el texto de cada escena y los tiempos del montaje final. Parte las líneas en 42 caracteres como máximo y dos líneas por subtítulo.

8. Créditos. Escribe CREDITOS.md con la atribución CC BY de la pista elegida, una nota de que la voz es sintética (ElevenLabs) y otra de que los casos y las personas del video son ficticios.

9. Comprueba que el archivo final pesa menos de 100 MB y dura entre dos y cuatro minutos. Nómbralo MemorIA_tutorial_[N]_[tema].mp4.
```

## Voces en español de Colombia

Salen de la biblioteca de ElevenLabs, consultada el 21 de noviembre de 2026 para el video de Convite. Escucha la muestra de cada una antes de elegir. Para un tutorial conviene una voz clara y pausada antes que una muy expresiva.

| Voz | voice_id | Cómo la describe ElevenLabs |
|---|---|---|
| Robert, colombiano paisa | `AQkGeuTY47dqKKfZBMOO` | Masculina, acento paisa, cálida y conversacional |
| Charlie, profesional y agradable | `35JqiQmWmu3et0NGVNUW` | Masculina, fluida y serena, para contenido informativo |
| Marcus, narración educativa | `xOIP6U1wFJZGZqtVhMKY` | Masculina, seria y explicativa |
| Claudia Isabel | `heUagVbSyc7SphaYWFT3` | Femenina, cálida, para cursos y videos educativos |
| Milena, narradora versátil | `UZPkivpygDffhcwKJsx6` | Femenina, clara y segura |

## Borrador del guion

Las ventanas dependen de la grabación. A 2,3 palabras por segundo, tres minutos admiten unas 400 palabras; deja silencios, porque en un tutorial la persona necesita mirar la pantalla.

### Episodio 1 · Entrar y preparar un caso

| # | Lo que se ve | Texto |
|---|---|---|
| 1 | Portada de MemorIA con el banner de práctica | Este video muestra cómo preparar un caso del comité en MemorIA. Los datos que verá son de práctica. |
| 2 | Ingreso con Google | Entre con su correo institucional, el de unal punto edu punto co. MemorIA no le pide contraseña propia. |
| 3 | Inicio: «Hola, …» y las cuatro tarjetas | En el inicio están sus herramientas. Hoy usaremos «Casos del comité». |
| 4 | Casos del comité: la bandeja | Aquí están los casos de su área curricular. Los filtros de arriba los separan por etapa. |
| 5 | Clic en «Preparar un caso nuevo»; paso 1 de 4 | Para un caso nuevo, pegue el correo del estudiante tal como llegó, con la fecha y el nombre. Debajo adjunte los pantallazos del SIA y los archivos del estudiante. |
| 6 | «Siguiente: leer el caso»; paso 2, «Revisar los datos» | MemorIA lee el correo y los pantallazos y llena los datos. También muestra avisos, por ejemplo una suma del SIA que no cuadra. Revise los datos contra el SIA y corrija lo que esté mal. |
| 7 | Paso 3, «Prerrevisión» | En la prerrevisión usted dice cómo llega la solicitud. «Procedente» la pasa al comité. «Incompleta» la deja esperando el documento o el dato que falta. «Improcedente» la registra como que no procede según la norma. |
| 8 | Paso 4, «Listo para el comité»; el caso en la bandeja | El caso queda listo para el comité y aparece en su bandeja, en la etapa «En comité». |

### Episodio 2 · Registrar lo que dijo el comité

| # | Lo que se ve | Texto |
|---|---|---|
| 1 | Bandeja, filtro «En comité» | Después de la sesión del comité, abra cada caso que se discutió. |
| 2 | Ficha del caso, pestaña «Resumen», recuadro «Lo que sigue» | El recuadro «Lo que sigue» dice qué falta y quién lo hace. |
| 3 | Pestaña «Comité»; marca «Recomendar aprobar» y «Guardar la recomendación» | Marque lo que recomendó el comité y guarde. Si el comité no alcanzó a verlo, déjelo en «Pendiente». |
| 4 | «Nota del comité» | La nota va en el oficio al Consejo. Úsela para lo que el comité quiere que el Consejo lea. |
| 5 | «Agregar un concepto»; elige un integrante y escribe | Los conceptos de los profesores van al acta y no al oficio. Elija al integrante y copie su concepto tal como lo dio. |
| 6 | La ficha con la recomendación registrada | El caso queda con su recomendación y entra al acta del comité. |

### Episodio 3 · Firmar y cerrar el acta

| # | Lo que se ve | Texto |
|---|---|---|
| 1 | Inicio, tarjeta «Oficio y acta» | Cuando el comité terminó, el acta se firma desde «Oficio y acta». |
| 2 | Pantalla con el programa y el acta en curso | Cada programa muestra su acta en curso y cuántos casos tienen recomendación. |
| 3 | «Descargar borradores u otras opciones» | Puede descargar los borradores en Word para revisarlos. Lo resaltado en amarillo es lo que falta completar. |
| 4 | «Firmar y cerrar el acta…»: el resumen | Al firmar, MemorIA muestra primero un resumen: quién firma, qué casos entran y cuáles quedan por fuera. |
| 5 | Radicado y datos de la sesión | Confirme el radicado que se propone, o corríjalo, y escriba el número del acta, la fecha, la hora y el lugar. |
| 6 | Casilla de confirmación y botón | Nada se firma hasta que usted lo confirma. Entonces salen el oficio y el acta definitivos, en Word y en PDF, con la firma. |
| 7 | La bandeja: los casos pasan a «En el Consejo» | Los casos firmados pasan a la etapa «En el Consejo». |

### Episodio 4 · Registrar la decisión del Consejo

| # | Lo que se ve | Texto |
|---|---|---|
| 1 | Inicio, tarjeta «Acta del Consejo» | Cuando llega el acta del Consejo, súbala en «Acta del Consejo». |
| 2 | Subir el archivo; «Instancia» en automático | Sirve un PDF con texto o un Word. Si es un escaneo, pida la versión digital. |
| 3 | «Leer el acta»; la lista de decisiones | MemorIA copia cada decisión con su texto literal y la cruza con sus casos. |
| 4 | Una decisión en duda | Lo que no cruza con certeza queda en duda. Asígnelo a mano o descártelo. |
| 5 | Confirmar | Nada se registra hasta que usted confirma. |
| 6 | Bandeja, filtro «Terminados»; «Marcar los terminados» y «Archivar los marcados» | Los casos decididos quedan como terminados. Cuando ya no los necesite a la vista, archívelos. |
| 7 | Cierre | Si tiene dudas en cualquier pantalla, abra «¿Qué hace esta pantalla?». |

La siembra de práctica (`scripts/sembrar_practica.py`) no trae actas del Consejo. Para el episodio 4 hay que preparar un acta ficticia en Word cuyas decisiones mencionen casos sembrados (número de caso, documento 1000000xxx y nombre), y subirla durante la grabación. Los datos locales de `make web-local` sí traen un acta de ejemplo.

## Montaje por escena (Python y ffmpeg)

`VIDEO_MUDO.mp4` es la grabación del episodio. `escenas.json` y los `nNN.mp3` salen de los pasos 1 y 3.

```python
import json, subprocess
esc = json.load(open('escenas.json'))
t = [e['t'] for e in esc]; t[0] = 0.0          # t[-1] = duración total del video mudo
LEAD, TAIL = 0.4, 0.6
N = len(esc) - 1
dur = [float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration',
       '-of','csv=p=0', f'n{i:02d}.mp3']).decode()) for i in range(1, N+1)]
lst = []
for i in range(N):
    a, b = t[i], t[i+1]; S = b - a; L = max(S, LEAD + dur[i] + TAIL); pad = L - S
    vf = f"trim=start={a}:end={b},setpts=PTS-STARTPTS" + (f",tpad=stop_mode=clone:stop_duration={pad:.3f}" if pad > 0.01 else "")
    af = f"adelay={int(LEAD*1000)}|{int(LEAD*1000)},apad,atrim=0:{L:.3f}"
    out = f'seg{i+1:02d}.mp4'
    subprocess.run(['ffmpeg','-loglevel','error','-y','-i','VIDEO_MUDO.mp4','-i',f'n{i+1:02d}.mp3','-filter_complex',
        f"[0:v]{vf}[v];[1:a]aresample=44100,aformat=channel_layouts=stereo,{af}[a]",'-map','[v]','-map','[a]',
        '-r','30','-c:v','libx264','-crf','20','-preset','medium','-pix_fmt','yuv420p',
        '-c:a','aac','-b:a','160k','-t',f'{L:.3f}', out], check=True)
    lst.append(f"file '{out}'")
open('lista.txt','w').write("\n".join(lst) + "\n")
```

```bash
ffmpeg -y -f concat -safe 0 -i lista.txt -c copy -map_metadata -1 voz.mp4
ffmpeg -y -i voz.mp4 -c:v copy -af loudnorm=I=-16:TP=-1.5:LRA=11,aresample=44100 -c:a aac -b:a 160k -map_metadata -1 tutorial_sin_musica.mp4
```

## Música con atenuación bajo la voz

`L` es la duración del episodio narrado en segundos.

```bash
L=180.0; M=musica/PISTA.mp3
ffmpeg -y -i tutorial_sin_musica.mp4 -i $M -i $M -filter_complex "[1:a][2:a]acrossfade=d=4[mm];[mm]atrim=0:$L,asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=stereo,volume=0.25,afade=t=in:d=2.5,afade=t=out:st=$(python3 -c "print($L-5)"):d=5[mus];[0:a]asplit=2[voz][sc];[mus][sc]sidechaincompress=threshold=0.03:ratio=6:attack=30:release=600[duck];[voz][duck]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=44100[a]" -map 0:v -map "[a]" -c:v copy -c:a aac -b:a 160k -map_metadata -1 tutorial.mp4
```

Si una pista dura menos de la mitad del episodio, el crossfade de dos copias no alcanza: agrega una tercera entrada de la misma pista y otro `acrossfade`.

## Orden recomendado

1. Graba primero el episodio 1, nárralo y muéstralo a una administrativa antes de seguir. Su opinión sobre el ritmo y el vocabulario vale para los otros tres.
2. Graba y narra los episodios 2 a 4 con los ajustes.
3. Sube los videos, la música y los audios a la carpeta del Drive del proyecto. No van al repositorio.

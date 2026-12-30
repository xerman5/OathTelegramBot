# Estado y continuidad del proyecto

Última revisión: **30 de diciembre de 2026**. Este documento resume el estado
observado en la copia de trabajo; no certifica la ejecución remota de Actions.
Actualizarlo cuando cambien el alcance, los datos o las decisiones del usuario.

## Propósito y alcance

El proyecto mantiene el catálogo público de Oath, dos publicaciones en Telegram y
un saludo a quien entra en el grupo.
La carta diaria sale de New Foundations. Crónicas de más allá de las Tierras Fronterizas se
publica los miércoles a las 04:07 UTC (05:07 en España en invierno): Buried Giant primero, Root, Ahoy y
Vast en el radar, creadores, la BGG, una selección de otros juegos y, tras el
texto, un álbum con las fotos de la semana. El 12/12/2026 se publicó la primera
edición real y se probó el álbum en el grupo con `--test-send` (texto y 4 fotos,
sin tocar el historial). Tras la segunda prueba se ajustó la crónica: el título
del boletín no se usa como lugar y cada sitio va por su nombre. El formato se
seguirá puliendo con la edición del miércoles 16/12, que traerá más noticias.
El 12/12/2026 el boletín pasó a llamarse **Crónicas de más allá de las Tierras
Fronterizas** y los créditos de usuarios llevan @. Ese mismo día se aprobó el
vídeo de la edición, que va antes del texto y sustituye al álbum: Gemini escribe
el guion y Actions lo monta con ffmpeg y Chrome, con la sintonía MIDI del
usuario tocada con instrumentos sintéticos. Dura dos minutos como mucho: 3-4 noticias
oficiales, 1-2 diapositivas de breves de la comunidad agrupados, 2-3 del
mundillo y una galería. La primera edición con vídeo es la del miércoles
16/12/2026; tras verla se ajustarán tiempos y contenido.
El 18/12/2026 se decidió que, con vídeo, el mensaje de debajo deje la crónica y
lleve solo los enlaces: una lista numerada en el orden de las diapositivas
(«Oath – Partida IV por Shut Up & Sit Down»), «Más enlaces» con lo que no salió
en el vídeo y la hotness con el top 5, todo plegado bajo «Enlaces del vídeo»
para que el protagonista sea el vídeo. Sin vídeo, el mensaje de siempre.
Ese mismo día el usuario cambió en @BotFather el nombre visible, la foto y los
textos de perfil del bot; el @ sigue igual, porque no se puede cambiar.

La evolución acordada es traducir cartas al español y crear versiones
tradumaquetadas de fans. El trabajo de traducción abarca **New Foundations y
Denizen Pack**. El juego base se conserva en la exportación general. Clockwork
y la reproducción de todos los componentes físicos de la caja quedan fuera del
alcance actual.

El 13/12/2026 se añadió la **bienvenida** (`welcome_new_members.py`, workflow
`welcome.yml`): cada 30 minutos el bot saluda en el tema Bienvenida (el General renombrado), en un solo
mensaje, a quien haya entrado, con el texto que redactó el usuario en singular o
plural. El bot es administrador del grupo y Shieldy controla el spam con un
captcha; por eso las altas de los últimos 5 minutos esperan a la siguiente
ejecución. Los registros solo muestran recuentos, nunca nombres. Los juegos
nombrados enlazan a su tema (Oath no, es el propio grupo; John Company va a «Otros
juegos»). El mismo día se envió al grupo un saludo de prueba (`--test-send`) y el
usuario confirmó que se ve bien, con los enlaces.

El 14/12/2026 la BGG aprobó el uso de su API XML (no comercial, sin coste). El
token está en el secreto `BGG_API_TOKEN` y la vista previa confirmó la hotness.
Como la aplicación es pública, BGG exige mostrar «Powered by BGG»: va como enlace
en el bloque de hotness y como logo al pie del cierre del vídeo. Ese día el vídeo
estrenó la portada con la plantilla de pergamino del usuario, la miniatura de
YouTube y la imagen del juego en las noticias sin foto, plazas reservadas a las
fotos de la BGG y un rótulo de galería más largo. La bienvenida pasó a «Te damos /
Os damos la bienvenida». Gemini estuvo saturado y las vistas previas tardaron
unos 20 minutos en lugar de 7.

Ideas a explorar, sin decidir: dos boletines por semana (el domingo, galería y
partidas recientes; el miércoles, el actual sin galería) y Twitch como fuente
(Análisis Parálisis, Vis Lúdica y Mishi Geek publican allí casi todo; falta que el
usuario cree la aplicación y confirmar los nombres de los canales). 

El 17/12/2026 el vídeo se aligeró de unos 25 MB a unos 5: fotos quietas, 24 fps,
fundidos más cortos y compresión mayor (si pasa de 5 MB, se recomprime). La maqueta local (9 diapositivas y 16 fotos de galería, 117 s) quedó en 4,6 MB;
la música con FluidSynth queda por oír en la próxima vista previa de Actions. Ese día
llegaron los logos de Buried Giant, Leder Games, BGG, Oath, Arcs, Root, Ahoy y Vast,
que el código pone en cada diapositiva según la fuente y el juego nombrado; viven
en `logos/` del repositorio privado, que el workflow de las Crónicas ya descarga.
También se cambió la música por la sintonía MIDI del usuario
(`assets/sintonia_cronicas.mid`), que `digest_music.py` toca con FluidSynth y un
soundfont General MIDI (con instrumentos sintéticos propios si no los hay).

La vista previa del 14/12/2026 con «La BGG opina» leyó 6 debates de 25 hilos con
`/xmlapi2/thread` y dio conclusiones razonables, sin nombres de usuario. Queda
por confirmar una sobre los palos del mazo de Oath con New Foundations (hilo
3808064), que suena a regla: si no lo es, hay que pedir a Gemini que no presente
como regla la opinión de un usuario. «La BGG opina» e «Industria» salen sin foto;
el usuario decidió dejarlo así y pulir tras la edición del miércoles 16/12/2026.

El 14/12/2026 el saludo pasó al tema Bienvenida (el General renombrado, ID 1; se
envía sin `message_thread_id`, que Telegram rechaza con el valor 1). Ese día
quedaron dos problemas abiertos:

- **Alta no detectada.** Nes entró en el grupo (se ve «Nes joined the group»), pero
  la ejecución manual de las 12:25 UTC leyó 3 actualizaciones y detectó 0 altas. Las
  actualizaciones quedaron confirmadas y no se pueden revisar. Se añadió un registro
  con el recuento por tipo de actualización, sin nombres, y se ignoran los espacios
  en `TELEGRAM_CHAT_ID`. Nes sigue en el grupo, así que Shieldy no lo expulsó. El
  diagnóstico (`--check`, input `check`) confirmó que el bot es administrador, que no
  hay webhook, que el ID coincide y que está suscrito a `message` y `chat_member`. A
  las 16:10 UTC un alta nueva se detectó (mensaje de alta y `chat_member`
  left->member) y se saludó: era Nes. Lo más probable es que su primera entrada no
  superase el captcha (Shieldy lo sacó y no se le saludó, como está previsto) y que
  volviera a entrar después. La detección funciona.
- **Retrasos del cron de GitHub.** En 18 horas solo hubo una ejecución programada.
  El cron pasó a los minutos 13 y 43, lo que reduce el problema pero no lo resuelve.
  Del 16 al 29/12 el saludo se ejecutó entre 3 y 6 veces al día de las 48 previstas.
  El 30/12 se eligió cron-job.org como disparador externo; ver
  [Siguiente paso](#siguiente-paso-disparador-externo-cron-joborg).
- **Incidencias del 16/12/2026.** La carta del 15 llegó con unas 20 horas de retraso
  (02:43 UTC del 16) y eligió la carta del 16; la ejecución del 16 (17:42 UTC) la
  repitió. Desde el 17/12 el script no envía si `history.json` ya tiene la fecha de
  hoy. Ese mismo día las Crónicas no salieron: el cambio a las 04:07 UTC se subió a
  las 10:42 UTC, ya pasada la hora nueva, y GitHub descartó la ejecución pendiente
  del horario antiguo. Se lanzó a mano el jueves 17/12 a las 09:45 UTC.
- **Incidencia del 23/12/2026.** La edición programada de las Crónicas empezó a las
  11:20 UTC (7 horas tarde) y falló: los tres modelos de Gemini estaban saturados (503)
  y el script se rindió a los 4 minutos, sin enviar nada ni tocar el historial. Desde
  ese día el resumen, la única llamada sin la que no hay edición, repite la ronda de
  modelos cada 5 minutos mientras no pasen 45 (`GEMINI_PATIENCE`), y el workflow
  admite 90 minutos en lugar de 30. Se relanzó a mano a las 11:29 UTC con el arreglo.
  En la ejecución fallida, las tres fuentes de Shut Up & Sit Down y la de Chris Farrell
  dieron error 403 (ver la incidencia del 30/12).
- **Incidencia del 30/12/2026.** A las 09:58 UTC la edición programada (04:07) seguía
  sin arrancar. Antes, a las 04:50 UTC, se había usado «Re-run» sobre la ejecución del
  23/12 y se abortó: un «Re-run» usa el commit de entonces, con el código y el historial
  viejos. Para publicar a mano hay que usar **Run workflow**, nunca «Re-run». Se lanzó
  así a las 09:58 UTC y salió a las 10:26 (28 minutos por la saturación de Gemini; la
  espera del 23/12 funcionó), con vídeo, 38 enlaces y sin duplicados.
  Los 403 de Shut Up & Sit Down (3 fuentes web) y Chris Farrell se repiten solo desde
  Actions; desde el Mac responden bien. Probablemente Cloudflare filtra los centros de
  datos. No impiden publicar, y los vídeos de Shut Up & Sit Down llegan por YouTube. Se
  recomendó no volver a usar un proxy; la vía limpia sería pedirles permiso.

## Estado por área

| Área | Hecho | Pendiente o límite |
| --- | --- | --- |
| Catálogo diario | Pool de 255: 162 del base conservadas, 33 habitantes de NF y 60 caras de edificios. | Actualización manual de catálogos preservando `translations`. |
| Identificadores | IDs oficiales actuales; 108 referencias antiguas en `legacy_id`. | No reinterpretar IDs históricos sin considerar la migración. |
| Publicación diaria | Carta montada y traducción fan desde `xerman5/oathbot-private`; CDN e inglés como alternativa. | Comprobar la primera ejecución remota. Regenerar el privado si cambian traducciones o catálogo. |
| Bienvenida | Saludo agrupado cada 30 minutos en el tema Bienvenida; mención con @ o enlace al perfil; reintento si falla el envío; espera de 5 minutos por el captcha de Shieldy. | Saludo de prueba enviado y revisado el 13/12/2026. Primer saludo real el 14/12/2026 (Nes, en su segunda entrada). El cron de GitHub se retrasa horas; disparador externo por decidir. Si se configura un webhook en el bot, deja de funcionar. |
| Crónicas de más allá de las Tierras Fronterizas | `send_weekly_digestv3.py` lee las fuentes de `digest_sources.json`, clasifica por claves fijas y usa Gemini sin búsqueda web como editor: crónica inicial de la semana y titulares enlazados sin resumen. Sin emojis; antes del texto, el vídeo de la edición (portada con plantilla, noticias con foto, galería y logo «Powered by BGG»); si el vídeo falla, tras el texto, un álbum con hasta cuatro fotos (oficiales, Kickstarter, comunidad en Bluesky y BGG) elegidas por Gemini a partir de las miniaturas. La búsqueda de Bluesky aporta las fotos de jugadores que antes daba Reddit. | BGG entra por el RSS de cada juego. Reddit cerró sus RSS el 13/11/2026 (volvería con su API oficial, que requiere solicitud). Instagram no tiene acceso público; Twitch sí, con una aplicación gratuita (el usuario la creará; canales iniciales: Análisis Parálisis, Vis Lúdica y Mishi Geek). API de YouTube activa. API de BGG activa desde el 14/12/2026 (`BGG_API_TOKEN`): hotness e imágenes de juegos; las fotos de la comunidad en BGG siguen llegando como miniaturas de 400×300 del RSS; quizá, un buscador para agentes (Brave, Tavily o Exa) tras revisar sus condiciones. |
| Descarga local | Auditoría de 240 caras de NF y 60 cartas del Denizen Pack. `restore_nf_images.py` recupera y verifica los 240 PNG de NF. | La recuperación automática de Denizen y la importación de nuevas versiones siguen pendientes. |
| Integridad | IDs, campos, caras enlazadas y PNG contrastados con fuentes oficiales. | Es una instantánea de la versión consultada; no acredita futuras actualizaciones. |
| Español | Esquema `translations.es-ES`; glosario de 408 propuestas. | Las 300 traducciones tienen `name/text = null`, `status = pending`. |
| Terminología | 89 entradas prioritarias y 55 de certeza baja; fuentes documentadas. | El CSV tiene 408 estados `proposed`; no hay aprobaciones individuales registradas. |
| Tradumaquetación | Objetivo definido como versión fan no oficial. | Sin herramienta, plantilla, revisión visual ni cartas españolas generadas. |
| Reescalado | Hay 300 copias auxiliares en carpetas `upscayl_*`. | No son nuevos originales oficiales ni tienen validación de legibilidad o integración. |

## Documentos y archivos de referencia

| Necesidad | Referencia principal |
| --- | --- |
| Ejecutar o mantener el bot | [README](../README.md), [código diario](../send_daily_card.py) y [workflows](../.github/workflows/) |
| Contribuir o trabajar como agente | [AGENTS.md](../AGENTS.md) |
| Entender los datos locales | [local_cards/README.md](../local_cards/README.md) |
| Consultar cartas originales y traducciones futuras | `local_cards/{new-foundations,denizen-pack}/cards.json` |
| Editar decisiones de terminología | [glossary.csv](../local_cards/translation/glossary.csv) |
| Entender cómo traducir | [GUIA_TRADUCCION.md](../local_cards/translation/GUIA_TRADUCCION.md) |
| Revisar alternativas y su justificación | [PENDIENTES.md](../local_cards/translation/PENDIENTES.md) y [PROPUESTA_TERMINOS.md](../local_cards/translation/PROPUESTA_TERMINOS.md) |
| Comprobar procedencia | [FUENTES.md](../local_cards/translation/FUENTES.md), `sources.json` y `video-evidence.json` |
| Contrastar descarga y recuentos | [VERIFICACION.md](../local_cards/VERIFICACION.md) y [CONTRASTE_CAJA.md](../local_cards/CONTRASTE_CAJA.md) |
| Conocer las transcripciones aportadas | [assets/README.md](../assets/README.md) y [su evaluación](../local_cards/translation/EVALUACION_TRANSCRIPCIONES.md) |

El CSV es editable y canónico para las decisiones, no `GLOSARIO.md` ni
`terminology-context.json`. Los Markdown son vistas que hay que sincronizar;
el JSON de contextos conserva una instantánea inicial con traducciones vacías.
Los manifiestos de auditoría describen comprobaciones fechadas: no son programas
que regeneren o validen automáticamente todos los archivos.

## Decisiones acordadas que deben mantenerse

1. **Terminología habitual de 2Tomatoes.** El usuario ha fijado este criterio;
   no reabrirlo ni inventar sinónimos para términos ya comprobados. La revisión
   humana se concentra en novedades, ambigüedades y títulos no verificados.
2. **Reglas actuales desde el inglés.** El usuario confirma que NF aún no salió
   en español. Conservar nombres conocidos no significa copiar efectos del base.
3. **Originales y traducción separados.** Mantener texto inglés, metadatos,
   `locale: en-US`, IDs, símbolos y relaciones entre caras. El español se guarda
   solo en `translations.es-ES.name/text` con su propio estado de revisión.
4. **Identificadores oficiales.** Conservar `legacy_id` como referencia antigua
   y no reescribir el historial. Algunos IDs fueron reutilizados para otras cartas.
5. **Imágenes fuera del repositorio público.** Originales, referencias y derivados
   quedan excluidos por `.gitignore`. Las cartas montadas y la traducción fan viven en un repositorio privado. Los `image` de los JSON locales apuntan a los originales de cada
   carpeta; una ampliación o una versión española debe ir separada. No sustituir
   originales ni cambiar su procedencia.
6. **Fuentes diferenciadas.** Componentes legibles de 2Tomatoes para nombres;
   reglamento inglés de NF para reglas; ASR como apoyo con errores. El criterio
   editorial aprobado no convierte automáticamente las propuestas o cartas en
   `approved` / `reviewed`.

## Limitaciones que afectan al siguiente trabajo

### Dos formatos de catálogo

El bot diario combina `local_cards/new-foundations/cards.json` con los
habitantes del base de `oath_cards.json` (ver `build_pool()`). Usa `description`
o `text` para el texto original y `source_image` o `image` como URL del CDN. La
selección depende de la fecha y del orden del pool: recorre una permutación por
ciclo, sin repetir dentro de él. `history.json` registra los envíos diarios; si
ya contiene la fecha de hoy, el script no envía nada (evita repetir la carta cuando
GitHub retrasa una ejecución al día siguiente).

`generate_cards.py` exporta por defecto el catálogo público de base y Denizen
Pack. Para actualizar los JSON locales, exportar a una ruta temporal, comparar
y unir por ID oficial, producto e idioma preservando `translations`, los PNG
originales y los metadatos locales. Falta incorporar esa unión al repositorio.

### Integridad y calidad

NF tiene 240 **caras publicadas**, no 240 cartas físicas. Las 42 parejas enlazadas
están completas. El catálogo no incluye todos los tableros, ayudas ni reversos
genéricos; la comparación con la caja no equivale a transcribir todo su material.

Los PNG actuales se contrastaron byte a byte con el repositorio oficial en la
revisión `c9ef9b6f75c4979fad00da31622519556d444ae8`. La primera auditoría de
conversiones WebP es histórica; para los PNG actuales consultar
`original-png-audit.json`. El formato PNG no implica más resolución: las copias
oficiales tienen la resolución publicada, y las versiones `upscayl_*` son derivados.

### Fuentes españolas

No se consiguió el PDF completo de 2Tomatoes. La traducción antigua de Manuel
Suffo se revisó y descartó como norma actual porque describe reglas anteriores.
Los vídeos aportados ayudan con vocabulario, pero no se han cotejado audio ni
fotogramas. Cuatro archivos corresponden a tres vídeos: las dos transcripciones
del primero son idénticas. Los candidatos de títulos siguen distinguidos de
equivalencias comprobadas; Exploradores corresponde en el ejemplo a Scouts,
no a Outriders.

## Siguiente paso: disparador externo (cron-job.org)

**Punto de partida de la próxima sesión (parado el 30/12/2026).** Todavía no hay nada
configurado. El usuario no ha usado nunca cron-job.org y necesita guía paso a paso.
El cron de GitHub se mantiene como respaldo.

1. **Antes de activar la carta y las Crónicas:** proponer al usuario que el checkout de
   `daily_card.yml` y `weekly_digest.yml` lea siempre la punta de la rama
   (`ref: ${{ github.ref_name }}`). Sin eso, una ejecución encolada mientras otra publica
   usaría el historial anterior y podría duplicar el envío. No está aprobado ni hecho.
2. **Token de GitHub (usuario):** de tipo *fine-grained*, solo para este repositorio, con
   «Actions: Read and write» y un año de caducidad. Se pega en cron-job.org; nunca en el
   repositorio ni en el chat. Anotar aquí la fecha de caducidad.
3. **Cuenta en cron-job.org (usuario):** con verificación en dos pasos y zona horaria
   Europe/Madrid.
4. **Tres tareas** `POST` a
   `https://api.github.com/repos/xerman5/OathTelegramBot/actions/workflows/<archivo>/dispatches`,
   con aviso si fallan y las cabeceras `Authorization: Bearer <token>`,
   `Accept: application/vnd.github+json` y `Content-Type: application/json`:

   | Tarea | Archivo | Hora de España | Cuerpo |
   |---|---|---|---|
   | Bienvenida | `welcome.yml` | minutos 13 y 43 de cada hora | `{"ref":"main"}` |
   | Carta del día | `daily_card.yml` | 08:00 (propuesta, sin confirmar) | `{"ref":"main"}` |
   | Crónicas | `weekly_digest.yml` | miércoles 06:10 | `{"ref":"main","inputs":{"preview":"false","test_send":"false"}}` |

   Las Crónicas no deben lanzarse antes de las 06:07: en verano la edición se cierra a
   esa hora y saldría la de la semana anterior o nada.
5. **Prueba:** empezar por la Bienvenida con «Test run» (200 o 204 es correcto) y comprobar
   que la ejecución aparece en Actions. No probar así las otras dos: publican de verdad.
6. **Limpieza (usuario):** borrar en su panel de Cloudflare el Worker antiguo del resumen.
   Ningún workflow lo usa.

## Orden recomendado para continuar

1. Leer esta página, la guía y las decisiones pendientes; conservar las decisiones
   existentes. Cerrar términos nuevos y comprobar títulos con sus IDs y efectos.
2. Incorporar un proceso reproducible de actualización local antes de renovar
   los catálogos, preservando traducciones e imágenes originales.
3. Traducir por lotes y revisar reglas, referencias y los 24 tokens de símbolos.
   No hay un traductor automático de cartas implementado ni una herramienta elegida.
4. Diseñar la maquetación, mantener derivados separados y revisar cada imagen.
5. Integrar la selección de traducción e imagen maquetada en el bot y probar el envío
   en un destino de pruebas cuando forme parte de la tarea autorizada.

## Versionado y comprobaciones

La reconstrucción del generador y el catálogo actualizado se incorporaron en
`99a2457`. Esta entrega incorpora los JSON locales, glosario, transcripciones,
documentación y auditorías de texto. **Ninguna imagen debe incorporarse al
repositorio público**, ni siquiera las referencias o los derivados. Comprobar
el contenido preparado con `git diff --cached --name-only` antes de comitear;
no forzar la inclusión de archivos ignorados.

Un clon nuevo conserva las rutas y los hashes de los PNG. Para recuperar los
originales de New Foundations en la revisión auditada, ejecutar
`python3 restore_nf_images.py`. El [README](../README.md#carta-del-día-pool-y-recursos-privados)
recoge el repositorio privado de la carta del día y su acceso desde Actions.

Ejecutar las [comprobaciones locales del README](../README.md#comprobaciones-locales).
Las pruebas cubren el generador, la carta del día, la bienvenida y la selección del resumen sin
publicar en Telegram. Al cambiar datos o documentación de traducción, sincronizar
vistas y recuentos, comprobar enlaces y actualizar los hashes de
`translation/revision-audit.json` solo después de verificar lo que se declara.

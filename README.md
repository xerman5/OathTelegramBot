# Oath — La Carta del Día 🃏

Bot de Telegram para una comunidad española de [Oath](https://ledergames.com/products/oath),
ejecutado con Python 3.12 y GitHub Actions, sin servidor propio.

El proyecto tiene tres partes:

1. **Generar el catálogo** desde la biblioteca pública de Buried Giant Studios.
2. **Publicar una carta diaria de New Foundations** con imagen, texto y símbolos convertidos a emojis.
   La selección es determinista según la fecha y no repite carta hasta recorrer
   todo el pool.
3. **Publicar Crónicas de más allá de las Tierras Fronterizas** una vez por semana:
   Buried Giant y los juegos de Cole Wehrle primero, Root, Ahoy y Vast siempre en
   el radar, lo que publican los creadores, lo más animado de BoardGameGeek y una
   selección de piezas sobre otros juegos. Gemini elige y resume en español el material leído de los feeds.

La carta diaria envía la carta montada sobre una plantilla fotográfica y su
traducción fan al español, ambas guardadas en un repositorio privado. Si no están
disponibles, envía la imagen del CDN de Buried Giant y el texto en inglés.

**El repositorio es público: no se versiona ninguna imagen.** Originales,
referencias y reescalados están excluidos por `.gitignore`. Los catálogos, rutas, URLs y auditorías de texto sí se versionan;
una copia recién clonada no incluye los PNG.

## Por dónde empezar

- [Estado del proyecto](docs/ESTADO_PROYECTO.md): alcance, decisiones acordadas,
  limitaciones, trabajo pendiente y situación de los archivos locales.
- [AGENTS.md](AGENTS.md): pautas para agentes y colaboradores.
- [Catálogos locales](local_cards/README.md): datos, originales PNG y esquema español.
- [Guía de traducción](local_cards/translation/GUIA_TRADUCCION.md): glosario editable,
  criterio de 2Tomatoes y uso de las fuentes.
- [Transcripciones aportadas](assets/README.md): inventario y límites del material de apoyo.

## Estructura del repo

```
send_daily_card.py          ← script principal (stdlib puro, sin pip)
restore_nf_images.py        ← recupera y verifica los PNG de New Foundations
generate_cards.py           ← reconstruye y actualiza el catálogo público
send_weekly_digestv3.py     ← versión activa del resumen semanal
make_digest_video.py        ← monta el vídeo del resumen (ffmpeg + Chrome)
digest_music.py             ← música sintética del vídeo
welcome_new_members.py      ← saludo a quien entra en el grupo
send_weekly_digest.py       ← implementación anterior
send_weekly_digestv2.py     ← implementación anterior
oath_cards.json             ← exportación de 330 cartas del juego base y Denizen Pack
history.json                ← historial de cartas enviadas (se autogenera)
digest_history.json         ← historial de resúmenes (se crea con el primer envío)
digest_sources.json         ← fuentes del resumen (editable)
tests/                      ← pruebas sin acceso a red
.github/
  workflows/
    daily_card.yml          ← cron de GitHub Actions
    weekly_digest.yml       ← resumen semanal con send_weekly_digestv3.py
    welcome.yml             ← bienvenida cada 30 minutos
docs/ESTADO_PROYECTO.md     ← estado y continuidad del trabajo
local_cards/               ← catálogos NF + Denizen y guías; las imágenes son solo locales
assets/                    ← transcripciones automáticas de vídeos de 2Tomatoes
```

---

## Estado actual — 12/12/2026

| Área | Estado comprobado en esta copia local |
| --- | --- |
| Generador | Exporta las 330 cartas de base y Denizen Pack, 108 con `legacy_id`. |
| Carta del día | Pool de 255 cartas de New Foundations (162 del base conservadas, 33 habitantes de NF y 60 caras de edificios), sin sitios ni reliquias. Imagen montada y traducción desde el repositorio privado. |
| Crónicas de más allá de las Tierras Fronterizas | Edición semanal con 58 fuentes (13 de BGG), búsqueda opcional en YouTube y cinco secciones. Vista previa remota con Gemini comprobada. |
| Bienvenida | Saludo agrupado cada 30 minutos en el tema Bienvenida, con espera de 5 minutos por el captcha de Shieldy. El cron de GitHub se retrasa; ver el estado del proyecto. |
| Preparación del español | Esquema en los JSON y 408 propuestas terminológicas. Las 300 traducciones siguen vacías. |
| GitHub Actions | Llave de despliegue de solo lectura y secreto configurados. Falta comprobar la primera ejecución remota. |

La carta diaria combina [el catálogo de New Foundations](local_cards/new-foundations/cards.json)
con los habitantes del juego base de `oath_cards.json` que New Foundations no retira. La procedencia
está detallada en [ESTADO_PROYECTO.md](docs/ESTADO_PROYECTO.md).

---

## Generar y actualizar el catálogo

Desde la raíz del repositorio, con Python 3.12 y sin dependencias externas:

```bash
python3 generate_cards.py --dry-run  # consultar y validar sin escribir
python3 generate_cards.py            # actualizar oath_cards.json
python3 -m unittest discover -s tests -v
```

La [biblioteca pública](https://cards.buriedgiant.com/search?q=game:oath%20product:%22denizen-deck%22)
es una aplicación JavaScript. El generador utiliza los mismos datos: consulta
[`version.json`](https://cardcdn.buriedgiant.com/version.json), descarga
[`cards.min.json`](https://cardcdn.buriedgiant.com/cards.min.json) con esa versión
y decodifica su formato `compress-json` (tabla de valores con referencias en base 62).
No necesita navegador, scraping de HTML ni claves de API.

Por defecto selecciona solo `game=oath`, `locale=en-US` y los productos
`oathbasegame` y `denizen-deck`: actualmente **270 + 60 cartas**. Descarta el idioma
de prueba `te-ST`. New Foundations y Clockwork se pueden exportar por separado:

```bash
python3 generate_cards.py --products denizen-deck --output denizen_cards.json
python3 generate_cards.py --products oath-newfoundations --output foundations_cards.json
python3 generate_cards.py --products oath-clockwork --output clockwork_cards.json
python3 generate_cards.py --input /ruta/cards.min.json --output catalogo_local.json
```

El campo público `text` se guarda como `description`, conservando Markdown y
símbolos del juego. Se mantienen `image`, `name`, `id` y `tags`, y se añaden
`game`, `product` y `locale` para identificar el origen de cada carta. Las imágenes
siguen siendo las URLs originales, normalmente WebP. Este generador no descarga
PNG, añade traducciones ni conserva campos arbitrarios de un archivo anterior.
**No usar su salida para sobrescribir los JSON de `local_cards/`**: perderían
metadatos locales y el campo `translations`. Los PNG originales de New Foundations
se pueden recuperar con `python3 restore_nf_images.py`.

### Identificadores e historial

El catálogo utiliza los **IDs oficiales actuales**. Buried Giant ha reasignado
algunos: por ejemplo, `OATH-199` era *Sprawling Rampart* en nuestro JSON antiguo y
ahora corresponde a *Golem Legions*. *Sprawling Rampart* pasa a `OATH-E01-OG` y
conserva `"legacy_id": "OATH-199"`. La migración compara nombre, producto e idioma,
no IDs reutilizados, y mantiene esa referencia en actualizaciones posteriores.

`history.json` se conserva intacto: sus entradas anteriores a esta migración
utilizan los IDs antiguos. Para interpretarlas, consulta `legacy_id` y el catálogo
anterior en Git; un mismo ID puede significar cartas distintas antes y después.

El generador valida los productos solicitados, los campos obligatorios y la
unicidad de IDs antes de sustituir el archivo de forma atómica. Si una actualización
eliminaría cartas existentes, se detiene: revisa la fuente y los filtros o usa
`--allow-removals` si la eliminación es intencionada. La actualización se ejecuta
manualmente. Para revisar una versión nueva de New Foundations, exporta a un
archivo temporal y compara por ID antes de incorporar cambios al catálogo diario.

---

## Puesta en marcha

### 1. Crear el bot en Telegram

1. Abre [@BotFather](https://t.me/BotFather) → `/newbot`
2. Sigue los pasos y copia el **token** (`123456789:ABC-DEF...`)
3. El nombre visible, la foto y los textos de perfil se cambian cuando se quiera
   desde @BotFather (`/setname`, `/setuserpic`, `/setdescription`, `/setabouttext`)
   sin tocar el código ni el token. El usuario con @ no se puede cambiar: haría falta
   un bot nuevo, con su token en `TELEGRAM_BOT_TOKEN`, o un usuario de Fragment.

### 2. Obtener el Chat ID del canal/grupo

- **Canal público**: usa `@nombre_del_canal` directamente.
- **Canal privado o grupo**: añade el bot como admin, envía un mensaje y visita:
  ```
  https://api.telegram.org/bot<TOKEN>/getUpdates
  ```
  Busca `"chat": {"id": -1001234567890 ...}` en la respuesta.

> En canales, el bot debe ser **administrador** con permiso para publicar mensajes.

### 3. Preparar el repositorio en GitHub

Usa este repositorio o un fork y habilita Actions. Los archivos de trabajo local
pueden no estar versionados: comprueba `git status --short` antes de preparar
un cambio. El inventario distingue originales de copias reescaladas auxiliares.

### 4. Añadir los Secrets en GitHub

En tu repo: **Settings → Secrets and variables → Actions → New repository secret**

| Nombre                | Valor                          |
|-----------------------|--------------------------------|
| `TELEGRAM_BOT_TOKEN`  | `123456789:ABC-DEF...`         |
| `TELEGRAM_CHAT_ID`    | `@tu_canal` o `-1001234567890` |
| `TELEGRAM_THREAD_ID`  | ID del tema del grupo (General), opcional; la bienvenida no lo usa |
| `GEMINI_API_KEY`      | Clave de Gemini, necesaria para el resumen semanal |
| `YOUTUBE_API_KEY`     | Opcional. Clave de YouTube Data API v3 para buscar vídeos por tema en el resumen |
| `BGG_API_TOKEN`       | Opcional. Token de la API XML de BGG (aprobada el 14/12/2026, uso no comercial): hotness e imagen del juego en las noticias del vídeo sin foto |

No imprimas credenciales ni URLs que las contengan en los logs.

### 5. Ejecutar una publicación manual

En tu repo: **Actions → Carta del Día → Run workflow**

Esto envía un mensaje real. Para verificar cambios sin publicar, usa las
[comprobaciones locales](#comprobaciones-locales). El script diario no dispone
de modo `--dry-run`; esa opción corresponde al generador.

---

## Horario

El workflow diario está configurado a las **7:00 UTC**:

- Invierno (CET = UTC+1): **8:00** en España peninsular.
- Verano (CEST = UTC+2): **9:00** en España peninsular.

Para ajustarlo edita `.github/workflows/daily_card.yml`:

```yaml
- cron: "0 7 * * *"
```

**Crónicas de más allá de las Tierras Fronterizas** se ejecuta los **miércoles a las
04:07 UTC** (05:07 en invierno y 06:07 en verano en España peninsular): de madrugada,
cuando GitHub retrasa menos las ejecuciones programadas.
La **bienvenida** se ejecuta cada 30 minutos: lee las altas pendientes y envía
un único saludo con todas al tema Bienvenida (el General del grupo renombrado), con singular o
plural según cuántas sean. Los juegos nombrados enlazan a su tema si figuran en
`GAME_TOPICS` (solo el número del tema; el enlace se forma con `TELEGRAM_CHAT_ID`). Telegram guarda las altas 24 horas y solo se confirman
tras saludar, así que un envío fallido se reintenta en la siguiente ejecución.
Detecta el mensaje «X se ha unido»; si el bot es administrador, también las altas
que el grupo oculte. Las altas de los últimos 5 minutos esperan a la siguiente
ejecución, para no saludar a quien Shieldy expulse por no resolver el captcha.
No funciona si el bot tiene un webhook configurado.
El cron (minutos 13 y 43) depende de GitHub, que no garantiza la hora: puede
retrasarse horas o saltarse ejecuciones. El registro de cada ejecución muestra el
recuento por tipo de actualización (alta, salida, cambio de estado, otro chat), sin
nombres. **Actions → Bienvenida → Run workflow** con **Diagnóstico** marcada
(`--check`) comprueba bot, webhook, grupo y suscripción sin leer ni confirmar altas.
`python3 welcome_new_members.py --dry-run` muestra el saludo sin enviarlo ni
confirmar nada (imprime nombres: no usarlo en Actions). Para ver el saludo en el
grupo, lanzar **Actions → Bienvenida → Run workflow** con **Prueba** marcada
(`--test-send`): envía un saludo de ejemplo dirigido al propio bot sin leer ni
confirmar las altas pendientes.

Los tres workflows admiten ejecución manual desde Actions. GitHub puede retrasar
las ejecuciones programadas, sobre todo a las horas en punto y por la tarde en
Europa; por eso el resumen usa un minuto impar y la madrugada. Ojo al cambiar un
cron: GitHub descarta la ejecución pendiente del horario antiguo, y si la hora nueva
ya pasó, esa semana no sale; hay que lanzarla a mano (sin vista previa ni prueba). Para
eso se usa **Run workflow**, no «Re-run», que repite con el código y el historial antiguos.
Está pendiente un disparador externo; ver
[el siguiente paso](docs/ESTADO_PROYECTO.md#siguiente-paso-disparador-externo-cron-joborg). Los registros de
Actions se conservan 30 días (lo exigen las políticas de la API de YouTube).

## Carta del día: pool y recursos privados

**Pool.** `build_pool()` reúne, en orden estable, los habitantes del juego base
(`OATH-001` a `OATH-198`) que New Foundations no retira, los habitantes propios de
NF sin los objetivos de Oathkeeper y las 60 caras de edificios. Una carta
`OATH-NNN-NF` retira la `OATH-NNN` del base; 94, 110 y 174 pasan a ser edificios.
Sitios, reliquias, legados, visiones, estandartes, crónicas y preparación quedan fuera.

**Recursos privados.** La traducción es fan y no se publica aquí. El repositorio
privado `xerman5/oathbot-private` contiene:

- `cards/<ID>.jpg`: la carta montada sobre la plantilla;
- `translations.json`: `{"cards": {"<ID>": {"name": ..., "text": ...}}}`;
- `tools/build.py`: genera ambos desde el proyecto de traducción, que solo lee.

Actions lo descarga en `private/` (ignorado por Git) con una **llave de despliegue
de solo lectura** limitada a ese repositorio, guardada en el secreto
`PRIVATE_ASSETS_DEPLOY_KEY`. Los secretos no aparecen en el código ni en los
registros y no se entregan a workflows de forks. Los workflows solo se lanzan por
horario o a mano. Los registros de Actions son públicos: el bot nunca registra la
traducción, solo el ID y el nombre inglés.

**Orden de envío.**

1. Carta montada del repositorio privado, con el texto en español y la nota
   *(traducción fanmade xer, puede tener errores)*.
2. Si falta o Telegram la rechaza, URL del CDN de Buried Giant.
3. Si Telegram rechaza la URL, descarga del CDN y subida como archivo.

Sin traducción disponible, el comentario sale en inglés.

## Crónicas de más allá de las Tierras Fronterizas

Las fuentes están en `digest_sources.json` (RSS/Atom, Bluesky y Backerkit) y se
editan sin tocar el código. Cada una pertenece a un grupo:

- `official`: blog, YouTube, Bluesky y Kickstarter de Buried Giant, y el Bluesky de Cole Wehrle.
- `leder`: blog, YouTube, Bluesky de Leder Games y de Patrick Leder, Kickstarter de Root y de Kart, Backerkit de Ahoy y el pódcast Romp.
- `bgg`: el RSS de cada juego en BoardGameGeek (`/rss/thing/ID`): foros, reseñas,
  partidas, archivos, vídeos, fotos y blogs. El script agrupa las respuestas por
  hilo y las fotos por juego, y descarta los foros de buscar jugadores y compraventa.
  Con `BGG_API_TOKEN`, los 8 hilos de foro con más mensajes nuevos se leen enteros con
  `/xmlapi2/thread` (sin citas; primer mensaje y los 39 últimos, 500 caracteres cada
  uno). Solo siguen los que tienen 6 mensajes o más: son los «debates». Las preguntas
  sueltas quedan fuera (decisión del usuario: sin contexto ni respuesta no aportan).
  Reseñas, partidas, archivos, blogs y vídeos de la BGG siguen como siempre.
- `creator`: creadores y medios en español e inglés (AP, Misut Meeple, Heavy Cardboard,
  Shut Up & Sit Down, Space-Biff!…).
- `artist`: cuentas que solo aportan fotos al álbum, sin noticias (el Bluesky de Kyle Ferrin).

La edición abre con una crónica de la semana escrita por Gemini (un párrafo de
3 a 5 frases, solo con hechos del material; nombra cada sitio por su nombre, sin
usar «Tierras Fronterizas» como lugar; si llega sin tildes ni eñes, se pide
a otro modelo) y sigue con el listado por secciones:
cada entrada es solo un titular enlazado, sin resumen, para que el mensaje sea
compacto. Unas palabras clave fijas del script reparten cada novedad en su sección:

| Sección | Contenido |
| --- | --- |
| Buried Giant | Todo lo oficial de Buried Giant y Cole Wehrle (Oath, Arcs, John Company, Pax Pamir, Molly House, Infamous Traffic). |
| Root · Ahoy · Vast | Leder sobre esos juegos, más dos noticias de Leder como máximo. |
| Creadores | Creadores que hablan de los juegos anteriores. |
| En la BGG | Reseñas, partidas y archivos de BoardGameGeek, y los debates del foro con su conclusión debajo del titular («Se comentó el mejor número de jugadores de Arcs» / «Hay opiniones para todo, pero la mayoría prefiere jugar a 3»). Un debate sin conclusión no se publica. |
| Lo más caliente en la BGG | Con `BGG_API_TOKEN`: top 5 de la hotness (el vídeo enseña el top 10) con su movimiento semanal (↑, ↓, = o «nuevo»), nuestros juegos de más abajo aparte, con su puesto, y todos en negrita; una frase de Gemini (que ve también esos juegos; sin tildes se rechaza) y el enlace «Powered by BGG», obligatorio para las aplicaciones públicas de la API. |
| También en la mesa | De 4 a 5 enlaces breves a piezas de creadores sobre otros juegos. |

El mensaje no lleva emojis. Tras él va un álbum, «Imágenes de la semana», con
hasta cuatro fotos; cada una lleva su enlace y su crédito, con @ delante cuando es
de un usuario («@pxlcrow en Bluesky», «@catforscale en la BGG»). Las candidatas, como mucho 48 y dos por publicación, salen por
este orden de:

1. las cuentas oficiales: Bluesky de Buried Giant, Cole Wehrle y Leder, e imágenes
   de las actualizaciones de Kickstarter;
2. el Bluesky de Kyle Ferrin;
3. la comunidad en Bluesky: el script busca frases exactas («"New Foundations"»,
   «"Molly House"», «#boardgames Oath»…) en el buscador público de Bluesky
   (`api.bsky.app`; `public.api.bsky.app` no permite buscar sin cuenta) y se queda
   con las 12 publicaciones con fotos y nuestras palabras clave que más «me gusta»
   tienen;
4. las fotos que la comunidad sube a BGG (en la miniatura mayor que da el RSS, 400×300),
   con 12 plazas reservadas: antes, las de Bluesky llenaban el cupo y las dejaban fuera.

Gemini mira las miniaturas y elige las que merecen la pena, o ninguna, y descarta
anuncios y coincidencias de nombre. Cada foto lleva su autor y el enlace al original. Si Telegram rechaza el
álbum, la edición sigue siendo válida y esas fotos no se guardan en el historial.

Con `YOUTUBE_API_KEY`, el script hace además 13 búsquedas fijas en la API de
YouTube (unas 1.300 unidades por edición, de 10.000 gratuitas al día) y añade a
Creadores los vídeos de la semana que nombran nuestros juegos, de cualquier canal. El
registro lista los canales encontrados que no están en `digest_sources.json`,
para añadir los buenos. Por las políticas de la API, el historial borra esos
vídeos a los 30 días. La cuota da para unas siete ejecuciones al día: solo se
agota con muchas pruebas seguidas, y entonces el script deja de buscar y la
edición sale con los vídeos de los feeds. La cuota se renueva a medianoche
de California.

Gemini (`gemini-3.8-flash`, con `gemini-3.6-flash` y `gemini-3.5-flash-lite` de respaldo) solo elige y
resume lo que el script ha leído; no usa la búsqueda de Google, cuyas condiciones
no permiten republicar sus resultados. El script valida que cada elección exista
y pertenezca a su sección. Si no hay noticias principales, la edición sale igual
con «Sin novedades» y «También en la mesa».


Cada edición toma noticias entre el corte anterior y el actual, según su fecha
de publicación original. Al completar un envío, Actions guarda las noticias
publicadas en `digest_history.json`. Esto excluye los enlaces y titulares
repetidos y evita volver a publicar el mismo corte. Gemini compara con las
últimas seis ediciones para evitar que una noticia vuelva con otro titular.
Si un envío falla, el siguiente corte recupera novedades del intervalo
anterior, hasta un máximo de catorce días.

### Vídeo de la edición

Cada edición abre con un vídeo vertical (4:5, dos minutos como mucho) que va
antes del texto y sustituye al álbum. Con vídeo, el mensaje de debajo no repite
la crónica (`build_video_message`, decisión del usuario del 18/12/2026). El
vídeo es lo que nos distingue y debe ser el protagonista: a la vista solo queda
«Enlaces del vídeo», y lo demás va en una cita plegada (`<blockquote expandable>`)
que se abre al tocarla; el título y la fecha ya van en el pie del vídeo. Dentro:

- «En el vídeo»: una lista numerada en el orden de las diapositivas, para que
  quien vio algo en el vídeo encuentre su enlace. Cada noticia lleva el texto
  «Juego – qué – de quién» que escribe Gemini en el guion («Oath – Partida IV por
  Shut Up & Sit Down»); «La BGG opina» lleva un enlace por debate, debajo del
  titular de la diapositiva; las noticias del grupo, la ficha del juego en la BGG.
- «Más enlaces»: hasta 8 titulares elegidos que no salieron en el vídeo.
- «Lo más caliente en la BGG», con el top 5. «Powered by BGG» queda fuera del
  pliegue, a la vista.

Si el vídeo falla, sale el mensaje de siempre, con la crónica y las secciones, y
el álbum. El vídeo tiene estas partes:

1. Portada sobre la plantilla de pergamino con mapa (`assets/portada_cronicas.jpg`, del
   usuario): fecha arriba a la izquierda, en dos líneas, y título y resumen en el hueco
   central; un resumen de más de 150 caracteres va con letra menor. Sin la plantilla,
   la cabecera clásica sobre una foto de la semana.
2. Hasta 10 diapositivas en tres bloques:
   - oficiales (3 o 4): Buried Giant, Cole Wehrle, Leder Games y Patrick Leder;
   - «La BGG opina» (una diapositiva, si hay): hasta dos debates de la BGG con su
     conclusión, solo de hilos leídos enteros con la API;
   - mundillo (3 a 5): noticias del sector (2 o 3, aunque sean de otros juegos si
     son notables), reseñas, análisis y vídeos de creadores y medios.

   Desde el 14/12/2026 el vídeo no lleva breves de la comunidad (preguntas sueltas
   de la BGG, decisión del usuario); «La BGG opina» usa su mismo diseño (30
   caracteres por segundo).

   Cada noticia lleva sección, titular y una o dos frases, con sus fotos quietas
   encadenadas con fundidos. Al pie, centrados, van los logos de la fuente
   (Buried Giant, Leder Games o BGG) y del juego nombrado (Oath, Arcs, Root, Ahoy
   o Vast); los pone el código, no Gemini (`add_logos`). «La BGG opina» lleva el de
   BGG. Los logos son
   marcas ajenas: viven en `logos/` del repositorio privado y, sin él, el vídeo sale
   sin logos. Los vídeos de YouTube aportan su miniatura
   (máxima resolución o, si no existe, 480×360), solo para el vídeo, no para el
   álbum. Si Gemini no asigna foto a una noticia y hay `BGG_API_TOKEN`, lleva la
   imagen del juego del que habla (`/xmlapi2/thing`, juego detectado por los nombres
   de los RSS de BGG en `digest_sources.json`). Sin foto, el texto sale más grande
   sobre una foto desenfocada de la galería. Los usuarios llevan @.
3. Con `BGG_API_TOKEN`, «Lo más caliente en la BGG» (8 s): el top 10 con su
   movimiento, nuestros juegos en granate, los del top 50 debajo, la frase de
   Gemini y el logo «Powered by BGG».
4. Galería: un rótulo de 2,5 s y de 8 a 16 fotos de los juegos, de unos 2,8 s, con
   crédito; tantas como quepan para no pasar de dos minutos.
5. Cierre: los enlaces están en el mensaje de abajo, con el logo «Powered by BGG»
   (`assets/powered_by_bgg.png`) al pie.

Gemini escribe el guion (`write_video_script`, nivel gratuito de Flash): lee las
novedades, con hasta ocho mensajes de cada hilo de la BGG y su autor, y mira
hasta 48 miniaturas para asignar fotos a cada noticia y elegir la galería. El
script valida el guion (identificadores reales, bloques, fotos sin repetir,
longitudes y tildes) y, si el texto no cabe en unos 80 s de lectura, quita la
última diapositiva del bloque más largo; si no es válido, prueba otro modelo.
`make_digest_video.py` lo monta: Chrome sin ventana dibuja los rótulos en HTML
(fondo de pergamino, serifa tipo Palatino) y ffmpeg une las escenas con
fundidos. Desde el 17/12/2026 las fotos van quietas (sin zoom ni desplazamiento):
los primeros vídeos ocupaban unos 25 MB y ahora unos 5. Lo que más ocupa son los
fundidos, así que el vídeo va a 24 fotogramas por segundo, con fundidos de 0,3 a
0,5 s, H.264 con `-tune stillimage` y CRF 29 y audio AAC a 64 kb/s; si pasa de 5 MB,
se vuelve a comprimir con CRF 32 y, si hace falta, 35. `digest_music.py` toca la
sintonía MIDI del usuario (`assets/sintonia_cronicas.mid`, «boardgame news upbeat
lofi»: 16 compases a 118 pulsaciones, unos 32 s) con FluidSynth y el soundfont
General MIDI libre FluidR3 (paquetes `fluidsynth` y `fluid-soundfont-gm`, que el
workflow instala), como cualquier reproductor de MIDI, y la repite en bucle
durante todo el vídeo. Sin FluidSynth (o con otro soundfont en `SOUNDFONT`), usa
instrumentos sintéticos propios según el programa General MIDI de cada pista.

En Actions la edición con vídeo tarda unos 7 minutos; si Gemini está saturado (503 y
tiempos agotados, como el 14/12/2026), los reintentos la alargan a unos 20. El resumen es la única llamada
imprescindible: si fallan por saturación todos los modelos, como el 23/12/2026, el script repite la ronda cada
5 minutos mientras no pasen 45 (`GEMINI_PATIENCE`); el workflow admite 90. Si aun así falla, no se envía nada ni
cambia el historial: se relanza desde Actions con «Run workflow», desmarcando la vista previa. El workflow instala `ffmpeg` y la
tipografía (`fonts-urw-base35`); Chrome ya viene en el runner. Cada captura de Chrome y cada paso de ffmpeg tienen un
límite de tiempo. Si falla el guion, el montaje o el envío, la edición sale como siempre: texto y álbum. Las
fotos del vídeo se guardan en el historial para no repetirlas. El vídeo se activa
con `DIGEST_VIDEO=1`, que el workflow ya define.

Para montar un guion a mano (por ejemplo, para probar el diseño):

```bash
python3 make_digest_video.py guion.json salida.mp4   # SIN_MUSICA=1 para quitar la música
```

Reddit cerró sus feeds RSS el 13 de noviembre de 2026, así que el resumen ya no
lo consulta. Volvería solo con acceso aprobado a su API oficial.

Para consultar los candidatos por sección sin enviar un mensaje ni usar Gemini:

```bash
python3 send_weekly_digestv3.py --dry-run
```

Para ver el mensaje completo generado por Gemini sin enviarlo ni tocar el
historial, ejecuta el workflow a mano con la casilla **Vista previa** marcada
(viene marcada por defecto) o, con `GEMINI_API_KEY` en el entorno:

```bash
python3 send_weekly_digestv3.py --preview
```

La vista previa también lista el pie y las URL del álbum de fotos y, con
`DIGEST_VIDEO=1`, el guion del vídeo; el vídeo queda en `video_preview.mp4`. En
Actions se descarga como artefacto `video-cronicas` de la ejecución (7 días).

Para comprobar en Telegram cómo se ve una edición completa (vídeo y texto),
ejecuta el workflow a mano con **Vista previa** desmarcada y **Prueba** marcada,
o usa `--test-send` con las credenciales en el entorno. Envía la edición actual
aunque ya esté publicada, sin las noticias que ya salieron, y no guarda
historial: la edición siguiente no cambia. Llega al grupo real.

```bash
python3 send_weekly_digestv3.py --test-send
```

## Historial automático

Después de un envío correcto, el workflow añade la fecha UTC y el ID a
`history.json` y hace commit si hay cambios:

```json
[
  {"date": "2026-06-08", "card_id": "OATH-042"},
  {"date": "2026-06-09", "card_id": "OATH-117"}
]
```

El historial lo escribe el workflow, no el script diario por sí solo. Antes de
enviar, el script consulta `history.json`: si ya hay una carta con la fecha UTC de
hoy, no envía nada ni imprime ID, y el workflow omite el paso del historial. Así una
ejecución programada que GitHub retrase al día siguiente no repite la carta de ese
día (el 16/12/2026 salió dos veces); a cambio, el día cuya ejecución llegue tarde se
queda sin carta. Para reenviar a propósito hay que quitar antes la entrada de hoy.
El workflow no deja correr dos envíos a la vez (`concurrency`). Tampoco evita
que una carta vuelva a salir otro día. La selección depende de la fecha del
entorno y de la lista y orden actuales del catálogo.

## Comprobaciones locales

Estos comandos no envían mensajes ni necesitan claves:

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile *.py
python3 -m json.tool oath_cards.json > /dev/null
python3 -m json.tool history.json > /dev/null
python3 -m json.tool local_cards/new-foundations/cards.json > /dev/null
python3 -m json.tool local_cards/denizen-pack/cards.json > /dev/null
```

Las pruebas cubren el generador, el pool y el orden de envío de la carta del día
y la selección, clasificación y formato del resumen. Usan respuestas simuladas para Telegram.

---

## Dependencias

Los scripts usan solo la biblioteca estándar de Python 3.12. No hay
`requirements.txt` ni es necesario ejecutar `pip install`. El vídeo necesita
además `ffmpeg` y Chrome o Chromium (`CHROME_BIN` si no está en su ruta
habitual). La actualización
del catálogo, las fuentes del resumen, Gemini y Telegram requieren red.

---

## Próximo trabajo

1. Revisar las decisiones terminológicas nuevas y los títulos todavía dudosos,
   conservando la traducción oficial de 2Tomatoes para conceptos habituales.
2. Incorporar una actualización reproducible de las copias locales que conserve
   traducciones y relacione los PNG por ID oficial y producto.
3. Traducir y revisar las cartas; después, crear versiones tradumaquetadas de fans.
4. Adaptar el bot para cargar las traducciones revisadas y las versiones maquetadas.

El objetivo es evitar depender del CDN para las imágenes durante la publicación.
La actualización del catálogo, Telegram y el resumen semanal siguen necesitando
servicios externos. Los criterios y tareas están desarrollados en
[ESTADO_PROYECTO.md](docs/ESTADO_PROYECTO.md).

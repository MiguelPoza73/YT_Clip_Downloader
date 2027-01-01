# Clips de YouTube: diseño

Estado: aprobado el 2026-12-23. Cambio posterior pedido por el usuario: solo clips, nunca se descarga el vídeo completo. Lo marcado con **(propuesta)** es decisión de Claude, no algo que hayas pedido.

## Para qué

Obtener clips de vídeos de YouTube, de 1 minuto como máximo y con la máxima calidad posible, indicando de qué minuto a qué minuto (por ejemplo, del 1:20 al 2:05) y viéndolos antes de descargarlos.

## Qué verás

```
┌──────────────────────────────────────────────┐
│ Enlace: [ youtube.com/watch?v=...  ] [Cargar] │
│ ┌──────────────────────────────────────────┐ │
│ │              vista previa  ▶             │ │
│ └──────────────────────────────────────────┘ │
│ Título del vídeo · 12:34 · hasta 2160p60      │
│                                              │
│ Clip 1  Inicio [1:20] Fin [2:05]  0:45  [▶][x]│
│ Clip 2  Inicio [4:00] Fin [4:30]  0:30  [▶][x]│
│ [+ Añadir otro clip]                          │
│                                              │
│ [Descargar clips]                             │
│ Clip 1 ████████░░ 80 %                        │
└──────────────────────────────────────────────┘
```

1. Doble clic en `iniciar.bat`: se abre la página en el navegador. Al cerrar la ventana negra que la acompaña, se apaga.
2. Pegas el enlace y pulsas Cargar.
3. Escribes inicio y fin, o usas el momento actual del reproductor **(propuesta)**.
4. ▶ reproduce solo ese tramo.
5. Descargas, ves el progreso y abres la carpeta con un botón **(propuesta)**.

## Reglas

- Cada clip dura entre 1 segundo y 1 minuto. Si no cumple, o el fin supera la duración del vídeo, se avisa y no se descarga.
- Tiempos válidos: `80`, `1:20`, `1:02:05`.
- Varios clips por vídeo, cada uno en su archivo **(propuesta)**.
- Si un clip falla, los demás siguen, y se muestra el motivo en lenguaje claro.
- Los archivos van a `Descargas\Clips YouTube`, con título y tiempos en el nombre. Nunca se sobrescribe uno existente **(propuesta)**.

## Calidad

- Siempre se eligen la mayor resolución y los mayores fotogramas por segundo que ofrezca YouTube, más su mejor audio. No se amplía ni se reduce la imagen, y no se usan las versiones que YouTube amplía con IA.
- Si al pedir o al sacar un clip YouTube ofrece menos calidad de la que anuncia la página, se vuelve a consultar una vez y, si sigue igual, no se saca y se avisa. Al cargar el vídeo otra vez se ve la calidad que hay ahora, y con ella se puede pedir.
- **Clips (propuesta):** corte exacto, recodificado a MP4 (H.264) con pérdida visualmente inapreciable. Solo se descarga el tramo; el vídeo completo no se descarga nunca, tampoco como solución de reserva. En vídeos HDR se usa la versión normal (SDR).
- Tiempo medido en el PC donde se probó (4 núcleos), para un clip de 1 minuto: 250 s en 4K a 60 fps y 67 s en 1080p a 60 fps, sin contar la consulta.
- La vista previa puede verse con menos calidad que el archivo descargado, porque es el reproductor de YouTube.

## Formas consideradas

1. **Página local en tu PC: elegida.** Vista previa inmediata y menos trabajo. A cambio, algunos vídeos no permiten verse fuera de YouTube.
2. **Programa de escritorio:** ventana propia, pero más trabajo y un archivo pesado.
3. **Web pública o Vercel: descartada.** Es probable que YouTube bloquee las descargas desde servidores, y hay límites de tiempo y tamaño.

## Cómo se construye (propuesta)

- Python 3.12 o más nuevo (ya instalado) con un servidor pequeño, accesible solo desde tu PC, y una página sencilla.
- yt-dlp para obtener las direcciones de vídeo y audio. Usa Node.js 22 o más nuevo, ya instalado, para tratar con YouTube.
- ffmpeg propio del proyecto, sin depender de las copias que hay en carpetas de otros proyectos.
- Todo se instala dentro de la carpeta del proyecto.
- YouTube cambia a menudo y rompe las descargas: `actualizar.bat` pone yt-dlp al día.

Piezas separadas: validación de tiempos, consulta del vídeo, descarga y corte, servidor y página. La validación y los nombres de archivo se prueban automáticamente; la descarga y el corte se comprueban además con un vídeo real, midiendo duración y resolución.

## Errores previstos

- El vídeo no permite vista previa: se avisa y se pueden escribir los tiempos igualmente.
- Enlace no válido, vídeo privado o eliminado, sin conexión, disco lleno: mensaje claro.
- YouTube rechaza la descarga: se sugiere usar `actualizar.bat`.

## Fuera de alcance

- Descargar el vídeo entero.
- Listas de reproducción, directos en curso y vídeos que exijan iniciar sesión.
- Editar clips: subtítulos, formato vertical, unir clips.
- Uso desde el móvil o por otras personas.
- Saltarse bloqueos o protecciones. Está pensado para vídeos propios o con permiso de uso.

## Se consideraría un fracaso si

- El clip pierde calidad visible o baja de resolución sin avisar.
- El clip no empieza y acaba donde se indicó.
- Hay que usar la línea de comandos para el día a día.

## A criterio de quien lo construya

Aspecto visual, librería del servidor, ajustes exactos de ffmpeg y forma de mostrar el progreso.

## Ampliación: TikTok (2026-12-28)

Pedida por el usuario porque YouTube bloquea las consultas de yt-dlp desde el 25 de diciembre.

- Mismas reglas que con YouTube: solo el tramo pedido, de 1 a 60 segundos, corte exacto y la mayor resolución. Mismo campo de enlace y misma carpeta.
- Enlaces normales y los cortos de Compartir (`vm.tiktok.com`, `vt.tiktok.com`, `tiktok.com/t/`).
- Nunca la versión con marca de agua. TikTok no dice los fotogramas por segundo, así que se muestra solo la resolución.
- Vista previa en el reproductor del navegador, con la versión más ligera, que el programa lee de TikTok según se ve y no guarda. No se usa el reproductor oficial porque TikTok lo rechaza con un 429. Si falla, se escriben los tiempos.
- **Excepción a «sin cookies»:** TikTok solo sirve el vídeo si se le devuelve la cookie anónima que da con la página. No es de ninguna cuenta y no se guarda. Sigue excluido usar la sesión del usuario.
- Sigue excluido saltarse comprobaciones contra robots, en los dos sitios.

## Ampliación: icono y ventana propia (2027-01-01)

Pedida por el usuario para no abrir el programa con un `.bat`, sin coste.

- Icono en el escritorio y en el menú Inicio, que crea `iniciar.bat` al terminar la instalación. Abre una ventana propia, sin consola ni navegador, con la misma página.
- Abrirlo otra vez trae al frente la ventana que ya estaba. Al cerrarla se apaga todo; si hay clips sin terminar, pregunta antes.
- Botón **Buscar actualización** en la página, que hace lo mismo que `actualizar.bat`.
- Los `.bat` se quedan como reserva: `iniciar.bat` repara la instalación y abre el programa en el navegador.
- Lo que antes salía en la consola va a `registro.txt`.
- Descartados: un `.exe`, por los avisos de Windows a los programas sin firmar y porque habría que rehacerlo con cada versión de yt-dlp; arrancar con Windows, por consumir memoria siempre; y una web, porque los sitios bloquean los servidores.

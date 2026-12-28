# Clips de YouTube y TikTok

Saca trozos de hasta 1 minuto de un vídeo de YouTube o TikTok, con la máxima calidad que ofrezca. Funciona en tu PC con Windows y solo descarga el trozo que pides, nunca el vídeo entero.

**Úsalo solo con vídeos tuyos o con permiso de su autor.**

## Antes de empezar

- Instala [Python](https://www.python.org/downloads/) 3.12 o más nuevo, marcando la casilla "Add python.exe to PATH" si aparece, y [Node.js](https://nodejs.org) 22 o más nuevo (vale la versión LTS).
- Deja esta carpeta en una ruta corta, por ejemplo dentro de Documentos. Windows da errores con las rutas muy largas.

## Abrir y cerrar

- **Abrir:** doble clic en `iniciar.bat`. Sale una ventana negra y se abre la página en el navegador. La primera vez tarda unos minutos, porque descarga lo que necesita.
- **Cerrar:** cierra la ventana negra. Si hay un clip a medias, se pierde. Cerrar solo la página no apaga el programa.
- Si cierras la página sin querer, vuelve a abrir `iniciar.bat`. Ya no verás el progreso de los clips pedidos, pero se terminan y se guardan igualmente.

## Dónde quedan los clips

En la carpeta `Clips YouTube`, dentro de Descargas, también los de TikTok. Si repites un clip, se guarda otro y se conserva el anterior.

Un clip de 1 minuto, en el PC donde se probó:

| Calidad | Tarda unos | Ocupa unos |
|---|---|---|
| 4K a 60 fps | 4 minutos | 400 MB |
| 1080p a 60 fps | 1 minuto | 160 MB |

## Si YouTube o TikTok fallan

Cambian a menudo y a veces dejan de funcionar con el programa.

1. Cierra la ventana negra.
2. Doble clic en `actualizar.bat` y espera a que termine.
3. Abre `iniciar.bat` y vuelve a intentarlo.

Si sigue igual, espera unas horas o un día y repite los pasos: la solución puede tardar en salir. Los vídeos privados, con restricción de edad o en directo no funcionan.

Si el programa no se abre o la instalación parece dañada, cierra la ventana negra, borra la carpeta `.venv` y abre `iniciar.bat`: lo prepara todo de nuevo.

Si YouTube pide comprobar que no eres un robot, el programa no puede seguir: solo queda esperar a que lo levante.

En TikTok, la vista previa falla a veces; puedes escribir los tiempos igualmente. No funcionan las publicaciones de fotos ni los vídeos que solo se ofrecen con marca de agua.

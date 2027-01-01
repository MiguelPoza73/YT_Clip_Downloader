# Clips de YouTube y TikTok

Saca trozos de hasta 1 minuto de un vídeo de YouTube o TikTok, con la máxima calidad que ofrezca. Funciona en tu PC con Windows y solo descarga el trozo que pides, nunca el vídeo entero.

**Úsalo solo con vídeos tuyos o con permiso de su autor.**

## Antes de empezar

- Instala [Python](https://www.python.org/downloads/) 3.12 o más nuevo, marcando la casilla "Add python.exe to PATH" si aparece, y [Node.js](https://nodejs.org) 22 o más nuevo (vale la versión LTS).
- Deja esta carpeta en una ruta corta, por ejemplo dentro de Documentos. Windows da errores con las rutas muy largas.

## Abrir y cerrar

- **La primera vez:** doble clic en `iniciar.bat`. Tarda unos minutos, porque descarga lo que necesita. Al terminar crea el icono **Clips de YouTube y TikTok** en el escritorio y en el menú Inicio, y abre el programa.
- **Abrir:** doble clic en el icono.
- **Cerrar:** cierra la ventana. Si hay clips sin terminar, pregunta antes.
- **Si mueves esta carpeta**, el icono deja de funcionar: borra la carpeta `.venv` y abre `iniciar.bat` otra vez.
- **Si la ventana falla**, `iniciar.bat` abre el programa en el navegador. En ese caso sale una ventana negra, y se apaga cerrándola.

## Dónde quedan los clips

En la carpeta `Clips YouTube`, dentro de Descargas, también los de TikTok. Si repites un clip, se guarda otro y se conserva el anterior.

Un clip de 1 minuto, en el PC donde se probó:

| Calidad | Tarda unos | Ocupa unos |
|---|---|---|
| 4K a 60 fps | 4 minutos | 400 MB |
| 1080p a 60 fps | 1 minuto | 160 MB |

## Si YouTube o TikTok fallan

Cambian a menudo y a veces dejan de funcionar con el programa.

1. Pulsa **Buscar actualización**, al final de la página, y espera a que termine.
2. Cierra el programa, vuelve a abrirlo e inténtalo otra vez.

Si el programa ni siquiera se abre, `actualizar.bat` hace lo mismo desde fuera.

Si sigue igual, espera unas horas o un día y repite los pasos: la solución puede tardar en salir. Los vídeos privados, con restricción de edad o en directo no funcionan.

Si el programa no se abre o la instalación parece dañada, ciérralo, borra la carpeta `.venv` y abre `iniciar.bat`: lo prepara todo de nuevo.

Si YouTube pide comprobar que no eres un robot, el programa no puede seguir: solo queda esperar a que lo levante.

En TikTok, la vista previa falla a veces; puedes escribir los tiempos igualmente. No funcionan las publicaciones de fotos ni los vídeos que solo se ofrecen con marca de agua.

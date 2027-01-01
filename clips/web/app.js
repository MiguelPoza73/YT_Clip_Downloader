"use strict";

// Mismas reglas y textos que clips/reglas.py y clips/servidor.py, que tienen la última palabra.
const DURACION_MAXIMA = 60;
const MAXIMO_CLIPS = 20;
const TIEMPO_NO_VALIDO = "Tiempo no válido. Escríbelo como 80, 1:20 o 1:02:05.";

const SIN_RESPUESTA = "El programa no responde. Si has cerrado su ventana negra, vuelve a abrirlo.";
const PERDIDO = "El programa se ha reiniciado y se ha perdido el seguimiento de esta descarga. "
  + "Si el clip no está en la carpeta, vuelve a pedirlo.";
const ESPERA_REPRODUCTOR = 12000; // ms

const $ = (id) => document.getElementById(id);

let video = null; // el que se ve en la página, como lo da /api/video
let filas = [];
const pidiendo = new Set(); // id de los vídeos con una petición de clips sin contestar
const trabajos = []; // {id, clips}; cada clip, como lo da /api/trabajos, más su `nodo`


// Servidor

class ErrorServidor extends Error {
  constructor(texto, codigo) {
    super(texto);
    this.codigo = codigo; // 0 si no ha contestado
  }
}

async function pedir(ruta, opciones) {
  let respuesta, datos;
  try {
    respuesta = await fetch(ruta, { cache: "no-store", ...opciones });
    datos = await respuesta.json();
  } catch {
    throw new ErrorServidor(SIN_RESPUESTA, 0);
  }
  if (!respuesta.ok) throw new ErrorServidor(datos.error, respuesta.status);
  return datos;
}

function enviar(ruta, cuerpo) {
  return pedir(ruta, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cuerpo),
  });
}

/** Escribe solo si cambia, para que los lectores de pantalla no lo repitan. */
function escribir(nodo, texto) {
  if (nodo.textContent !== texto) nodo.textContent = texto;
}

/** Al desactivar un botón se pierde el foco del teclado: lo devuelve si nadie lo ha movido. */
function devolverFoco(nodo) {
  if (document.activeElement === document.body) nodo.focus({ preventScroll: true });
}


// Tiempos

/** Segundos de `80`, `1:20` o `1:02:05`; `null` si no es válido. */
function leerTiempo(texto) {
  const partes = texto.trim().split(":");
  if (partes.length > 3 || !partes.every((p) => /^[0-9]{1,6}$/.test(p))
      || partes.slice(1).some((p) => Number(p) > 59)) return null;
  return partes.reduce((total, p) => total * 60 + Number(p), 0);
}

function errorDeTramo(inicio, fin) {
  if (fin <= inicio) return "El fin tiene que ser posterior al inicio.";
  if (fin - inicio > DURACION_MAXIMA) return `El clip no puede durar más de ${DURACION_MAXIMA} segundos.`;
  if (fin > video.duracion) return "El fin supera la duración del vídeo.";
  return "";
}

function escribirTiempo(segundos) {
  const dos = (n) => String(n).padStart(2, "0");
  const horas = Math.floor(segundos / 3600);
  const minutos = Math.floor(segundos / 60) % 60;
  return horas ? `${horas}:${dos(minutos)}:${dos(segundos % 60)}` : `${minutos}:${dos(segundos % 60)}`;
}


// Cargar el vídeo

$("formulario").addEventListener("submit", async (evento) => {
  evento.preventDefault();
  const boton = $("cargar");
  if (boton.disabled) return; // una consulta cada vez: ninguna respuesta vieja pisa a otra
  boton.disabled = true;
  boton.textContent = "Cargando…";
  escribir($("anuncio"), "Cargando el vídeo.");
  escribir($("error-enlace"), "");
  $("enlace").removeAttribute("aria-invalid");
  try {
    mostrarVideo(await enviar("/api/video", { enlace: $("enlace").value }));
  } catch (e) {
    if (!(e instanceof ErrorServidor)) throw e;
    escribir($("anuncio"), "");
    escribir($("error-enlace"), e.message);
    if (e.codigo === 400) $("enlace").setAttribute("aria-invalid", "true");
  } finally {
    boton.disabled = false;
    boton.textContent = "Cargar";
    devolverFoco(boton);
  }
});

function mostrarVideo(nuevo) {
  const otro = video?.id !== nuevo.id;
  if (otro && $("error-descarga").textContent) {
    anotarRechazo(video.titulo, $("error-descarga").textContent);
  }
  escribir($("error-descarga"), "");
  video = nuevo;
  $("bienvenida").hidden = true;
  $("video").hidden = false;
  // A partir de aquí, lo principal es descargar.
  $("cargar").classList.remove("principal");
  $("titulo").textContent = video.titulo;
  $("datos").textContent = `${escribirTiempo(video.duracion)} · hasta ${video.alto}p${video.fps ?? ""}`;
  escribir($("anuncio"), `Vídeo cargado: ${video.titulo}`);
  if (otro) {
    filas = [];
    $("filas").replaceChildren();
    anadirFila();
  }
  prepararReproductor();
  pintar();
}


// Reproductor

let reproductor = null; // el último creado
let listo = false; // si se puede usar
let previa = null; // tramo que se está viendo: {inicio, fin, llegado, desde, antes, tiempo}
let plazo = 0;
let api = null;

// Estados de los dos reproductores, con los números de YouTube
const TERMINADO = 0;
const REPRODUCIENDO = 1;
const PAUSADO = 2;
const esTiktok = (id) => /^[0-9]{15,21}$/.test(id);

/** Un vídeo de TikTok en el reproductor del navegador, con los mismos métodos que el de YouTube. */
class ReproductorTiktok {
  #nodo = document.createElement("video");

  constructor(hueco, { videoId, events }) {
    this.#nodo.controls = true;
    this.#nodo.playsInline = true;
    this.#nodo.addEventListener("loadedmetadata", () => {
      $("pantalla").classList.toggle("vertical", this.#nodo.videoHeight > this.#nodo.videoWidth);
      events.onReady();
    }, { once: true });
    this.#nodo.addEventListener("error", () => events.onError({}));
    this.#nodo.src = `/api/previa/${videoId}`;
    hueco.replaceWith(this.#nodo);
  }

  getCurrentTime() { return this.#nodo.currentTime; }
  seekTo(segundos) { this.#nodo.currentTime = segundos; }
  playVideo() { this.#nodo.play().catch(() => {}); } // falla si se pausa antes de empezar
  pauseVideo() { this.#nodo.pause(); }
  getPlaybackRate() { return this.#nodo.playbackRate; }
  getPlayerState() {
    if (this.#nodo.ended) return TERMINADO;
    return this.#nodo.paused ? PAUSADO : REPRODUCIENDO;
  }
  getIframe() { return this.#nodo; }

  destroy() {
    this.#nodo.removeAttribute("src"); // deja de descargar
    this.#nodo.load();
    this.#nodo.remove();
    $("pantalla").classList.remove("vertical");
  }
}

function cargarApi() {
  api ??= new Promise((resolver, rechazar) => {
    window.onYouTubeIframeAPIReady = resolver;
    const guion = document.createElement("script");
    guion.src = "https://www.youtube.com/iframe_api";
    guion.onerror = () => {
      api = null; // se vuelve a intentar al cargar otro vídeo
      guion.remove();
      rechazar(new Error("sin reproductor"));
    };
    document.head.append(guion);
  });
  return api;
}

async function prepararReproductor() {
  const este = video;
  const sinCargar = () => sinReproductor("No se ha podido cargar la vista previa.");
  previa = null;
  listo = false;
  reproductor?.destroy();
  reproductor = null;
  $("pantalla").hidden = false;
  $("pantalla").replaceChildren();
  escribir($("aviso-reproductor"), "");
  clearTimeout(plazo);
  plazo = setTimeout(sinCargar, ESPERA_REPRODUCTOR);
  try {
    if (!esTiktok(este.id)) await cargarApi();
  } catch {
    if (este === video) sinCargar();
    return;
  }
  if (este !== video) return;
  const hueco = document.createElement("div");
  $("pantalla").replaceChildren(hueco);
  const nuevo = new (esTiktok(este.id) ? ReproductorTiktok : YT.Player)(hueco, {
    videoId: este.id,
    playerVars: { rel: 0, playsinline: 1, hl: "es", origin: location.origin },
    events: {
      onReady() {
        if (nuevo !== reproductor) return;
        clearTimeout(plazo);
        listo = true;
        $("pantalla").hidden = false;
        escribir($("aviso-reproductor"), "");
        nuevo.getIframe().title = `Vista previa: ${este.titulo}`;
        pintar();
      },
      onError({ data }) {
        if (nuevo !== reproductor) return;
        sinReproductor([101, 150, 153].includes(data)
          ? "Este vídeo no permite vista previa."
          : "La vista previa ha fallado.");
      },
    },
  });
  reproductor = nuevo;
}

function sinReproductor(motivo) {
  clearTimeout(plazo);
  listo = false;
  previa = null;
  $("pantalla").hidden = true;
  escribir($("aviso-reproductor"), `${motivo} Puedes escribir los tiempos igualmente.`);
  pintar();
}

function verTramo({ inicio, fin }) {
  const ahora = performance.now();
  previa = { inicio, fin, llegado: false, desde: ahora, antes: ahora, tiempo: reproductor.getCurrentTime() };
  reproductor.seekTo(inicio, true);
  reproductor.playVideo();
}

/** Pausa al llegar al fin del tramo, salvo que se haya movido el vídeo a mano. */
function vigilarPrevia() {
  if (!previa) return;
  const ahora = performance.now();
  const tiempo = reproductor.getCurrentTime();
  const avance = tiempo - previa.tiempo;
  const posible = (ahora - previa.antes) / 1000 * reproductor.getPlaybackRate();
  const salto = avance < -0.7 || avance > posible + 1;
  const alInicio = tiempo > previa.inicio - 1 && tiempo < Math.min(previa.inicio + 2, previa.fin);
  // A veces el reproductor sigue, pero tarda en decir por dónde va y luego avanza de golpe.
  if (avance !== 0 || reproductor.getPlayerState() !== REPRODUCIENDO) previa.antes = ahora;
  previa.tiempo = tiempo;
  if (alInicio && (!previa.llegado || ahora - previa.desde < 5000)) {
    // El reproductor tarda un poco en ir al inicio: ese salto es el que hemos pedido.
    previa.llegado = true;
  } else if (salto || reproductor.getPlayerState() === TERMINADO && previa.llegado) {
    previa = null;
  } else if (previa.llegado && tiempo >= previa.fin) {
    reproductor.pauseVideo();
    previa = null;
  }
}
setInterval(vigilarPrevia, 100);


// Filas de clips

/** Qué hay escrito en una fila y, si no vale, por qué y en qué campos. */
function evaluar(fila) {
  const escritos = [fila.inicio, fila.fin].filter((campo) => campo.value.trim());
  const malos = escritos.filter((campo) => leerTiempo(campo.value) === null);
  if (malos.length) return { error: TIEMPO_NO_VALIDO, campos: malos };
  if (escritos.length < 2) return { incompleta: true, campos: [] };
  const inicio = leerTiempo(fila.inicio.value);
  const fin = leerTiempo(fila.fin.value);
  const error = errorDeTramo(inicio, fin);
  return { inicio, fin, error, campos: error ? [fila.fin] : [] };
}

/** Un clip ya pedido solo se vuelve a pedir si falló, si cambian sus tiempos o con Repetir. */
function pedida(fila) {
  return fila.clip !== null && !["error", "perdido"].includes(fila.clip.estado);
}

let numeroDeError = 0;

function anadirFila() {
  const nodo = $("plantilla-fila").content.firstElementChild.cloneNode(true);
  const [inicio, fin] = nodo.querySelectorAll("input");
  const [ahoraInicio, ahoraFin] = nodo.querySelectorAll(".campo button");
  const fila = {
    nodo, inicio, fin,
    ahora: [ahoraInicio, ahoraFin],
    ver: nodo.querySelector(".ver"),
    quitar: nodo.querySelector(".quitar"),
    mensaje: nodo.querySelector(".mensaje"),
    repetir: nodo.querySelector(".repetir"),
    escribiendo: false, // mientras se escribe no se marca el error
    clip: null, // su descarga, si se ha pedido
  };
  fila.mensaje.id = `mensaje-${++numeroDeError}`;
  for (const [campo, boton] of [[inicio, ahoraInicio], [fin, ahoraFin]]) {
    campo.setAttribute("aria-describedby", fila.mensaje.id);
    campo.addEventListener("input", () => cambiar(fila, true));
    campo.addEventListener("blur", () => {
      fila.escribiendo = false;
      pintar();
    });
    boton.addEventListener("click", () => {
      campo.value = escribirTiempo(Math.min(Math.floor(reproductor.getCurrentTime()), video.duracion));
      cambiar(fila, false);
    });
  }
  fila.ver.addEventListener("click", () => verTramo(evaluar(fila)));
  fila.quitar.addEventListener("click", () => quitarFila(fila));
  fila.repetir.addEventListener("click", () => pedirClips([fila], fila.repetir));
  filas.push(fila);
  $("filas").append(nodo);
  return fila;
}

function cambiar(fila, escribiendo) {
  fila.escribiendo = escribiendo;
  fila.clip = null;
  escribir($("error-descarga"), "");
  pintar();
}

function quitarFila(fila) {
  const posicion = filas.indexOf(fila);
  filas.splice(posicion, 1);
  fila.nodo.remove();
  if (!filas.length) anadirFila();
  escribir($("error-descarga"), "");
  pintar();
  filas[Math.min(posicion, filas.length - 1)].inicio.focus();
}

$("anadir").addEventListener("click", () => {
  const fila = anadirFila();
  pintar();
  fila.inicio.focus();
});

/** Pone al día las filas y el botón de descargar. */
function pintar() {
  let motivo = "";
  const ocupado = pidiendo.has(video.id);
  filas.forEach((fila, i) => {
    const nombre = `Clip ${i + 1}`;
    const { inicio, fin, error, incompleta, campos } = evaluar(fila);
    const visible = Boolean(error) && !fila.escribiendo;
    fila.nodo.setAttribute("aria-label", nombre);
    fila.nodo.querySelector(".numero").textContent = nombre;
    fila.nodo.querySelector(".duracion").textContent = fin > inicio ? escribirTiempo(fin - inicio) : "";
    for (const campo of [fila.inicio, fila.fin]) {
      if (visible && campos.includes(campo)) campo.setAttribute("aria-invalid", "true");
      else campo.removeAttribute("aria-invalid");
    }
    fila.mensaje.classList.toggle("error", visible);
    const guardado = fila.clip?.estado === "listo";
    escribir(fila.mensaje, visible ? error
      : guardado ? "Este clip ya está guardado."
      : pedida(fila) ? "Ya está en la lista de descargas." : "");
    fila.repetir.hidden = !guardado;
    fila.repetir.disabled = ocupado;
    fila.repetir.setAttribute("aria-label", `Repetir clip ${i + 1}`);
    for (const boton of fila.ahora) boton.disabled = !listo;
    fila.ver.disabled = !listo || Boolean(error || incompleta);
    fila.ver.setAttribute("aria-label", `Ver clip ${i + 1}`);
    fila.ver.title = "Ver este clip";
    fila.quitar.setAttribute("aria-label", `Quitar clip ${i + 1}`);
    fila.quitar.title = "Quitar este clip";
    if (error) motivo ||= `${nombre}: ${error}`;
    else if (incompleta) motivo ||= `${nombre}: escribe el inicio y el fin.`;
  });
  if (!motivo && filas.length && filas.every(pedida)) {
    motivo = filas.some((fila) => activo(fila.clip))
      ? "Estos clips ya están pedidos. Cambia un tiempo o añade otro."
      : "Estos clips ya están guardados. Cambia un tiempo, añade otro o pulsa Repetir.";
  }
  $("anadir").disabled = filas.length >= MAXIMO_CLIPS;
  $("descargar").disabled = ocupado || Boolean(motivo);
  escribir($("descargar"), ocupado ? "Preparando…" : "Descargar clips");
  escribir($("motivo"), ocupado ? "Pidiendo los clips de este vídeo." : motivo);
}


// Descargas

$("descargar").addEventListener("click", () => {
  pedirClips(filas.filter((fila) => !pedida(fila)), $("descargar"));
});

async function pedirClips(nuevas, boton) {
  const { id, titulo, alto, fps } = video;
  if (pidiendo.has(id)) return;
  const suyas = filas; // deja de ser la lista actual si se carga otro vídeo mientras tanto
  const tramos = nuevas.map((fila) => ({ inicio: fila.inicio.value, fin: fila.fin.value }));
  pidiendo.add(id);
  escribir($("error-descarga"), "");
  pintar();
  try {
    const { trabajo } = await enviar("/api/trabajos", { id, alto, fps, clips: tramos });
    const clips = tramos.map(({ inicio, fin }) => crearDescarga(`Clip de ${inicio} a ${fin}`));
    nuevas.forEach((fila, i) => {
      // Si se ha cambiado mientras tanto, ya es otro clip.
      const { inicio, fin } = tramos[i];
      if (fila.inicio.value === inicio && fila.fin.value === fin) fila.clip = clips[i];
    });
    trabajos.push({ id: trabajo, clips });
    recordar();
    escribir($("anuncio"), "Descarga en marcha.");
    $("descargas").hidden = false;
    pintar();
    if (filas === suyas) $("descargas").scrollIntoView({ block: "nearest" });
    consultarTrabajos();
  } catch (e) {
    if (!(e instanceof ErrorServidor)) throw e;
    if (filas === suyas) escribir($("error-descarga"), e.message);
    else anotarRechazo(titulo, e.message);
  } finally {
    pidiendo.delete(id);
    pintar();
    if (filas === suyas) devolverFoco(boton.disabled || boton.hidden ? $("titulo-descargas") : boton);
  }
}

/** Deja en Descargas el error de un vídeo que ya no es el que se ve. */
function anotarRechazo(titulo, motivo) {
  const nota = document.createElement("li");
  nota.className = "descarga rechazo";
  nota.textContent = `No se han podido pedir los clips de «${titulo}»: ${motivo}`;
  $("lista").append(nota);
  $("descargas").hidden = false;
  escribir($("anuncio"), nota.textContent);
}

function crearDescarga(nombre, datos) {
  const nodo = $("plantilla-descarga").content.firstElementChild.cloneNode(true);
  const clip = { nombre, estado: "espera", progreso: 0, error: null, ...datos, nodo };
  $("lista").append(nodo);
  pintarDescarga(clip);
  return clip;
}

function textoDeEstado({ estado, progreso, error }) {
  switch (estado) {
    case "espera": return "En espera";
    case "listo": return "Guardado";
    case "error": return error;
    case "perdido": return PERDIDO;
  }
  if (progreso === 0) return "Preparando…";
  if (progreso >= 1) return "Terminando…";
  return `Descargando: ${Math.floor(progreso * 100)} %`;
}

function pintarDescarga(clip) {
  const barra = clip.nodo.querySelector("progress");
  clip.nodo.className = `descarga ${clip.estado}`;
  escribir(clip.nodo.querySelector(".nombre"), clip.nombre);
  escribir(clip.nodo.querySelector(".estado"), textoDeEstado(clip));
  barra.hidden = !activo(clip);
  barra.value = clip.progreso;
  barra.setAttribute("aria-label", clip.nombre);
}

function activo(clip) {
  return clip.estado === "espera" || clip.estado === "descargando";
}

const enMarcha = (trabajo) => trabajo.clips.some(activo);

let consultando = false;

/** Pregunta por los trabajos sin terminar cada segundo, o más despacio si nadie contesta. */
async function consultarTrabajos() {
  if (consultando) return;
  consultando = true;
  while (trabajos.some(enMarcha)) {
    let fallo = "";
    for (const trabajo of trabajos.filter(enMarcha)) {
      try {
        const datos = await pedir(`/api/trabajos/${trabajo.id}`, { signal: AbortSignal.timeout(10000) });
        actualizar(trabajo, datos);
      } catch (e) {
        if (!(e instanceof ErrorServidor)) throw e;
        if (e.codigo === 404) {
          actualizar(trabajo, trabajo.clips.map((clip) => (activo(clip) ? { estado: "perdido" } : {})));
        } else {
          fallo = e.message;
          break;
        }
      }
    }
    escribir($("aviso-servidor"), fallo && `${fallo} Mientras tanto, lo sigo intentando.`);
    await new Promise((seguir) => setTimeout(seguir, fallo ? 4000 : 1000));
  }
  consultando = false;
}

function actualizar(trabajo, datos) {
  trabajo.clips.forEach((clip, i) => {
    Object.assign(clip, datos[i]);
    pintarDescarga(clip);
  });
  if (!enMarcha(trabajo)) {
    const perdido = trabajo.clips.some((clip) => clip.estado === "perdido");
    const guardados = trabajo.clips.filter((clip) => clip.estado === "listo").length;
    escribir($("anuncio"), perdido ? PERDIDO
      : `Descarga terminada. Clips guardados: ${guardados} de ${trabajo.clips.length}.`);
  }
  mostrarCarpeta();
  recordar();
  if (video) pintar();
}

function mostrarCarpeta() {
  $("carpeta").hidden = !trabajos.some((t) => t.clips.some((clip) => clip.estado === "listo"));
}

/** Guarda la lista para no perderla al recargar la página, salvo lo que ya no existe. */
function recordar() {
  const vivos = trabajos.filter((t) => !t.clips.some((clip) => clip.estado === "perdido"));
  sessionStorage.setItem("trabajos",
    JSON.stringify(vivos, (clave, valor) => (clave === "nodo" ? undefined : valor)));
}

for (const { id, clips } of JSON.parse(sessionStorage.getItem("trabajos") ?? "[]")) {
  trabajos.push({ id, clips: clips.map((clip) => crearDescarga(clip.nombre, clip)) });
}
$("descargas").hidden = !trabajos.length;
mostrarCarpeta();
consultarTrabajos();

$("carpeta").addEventListener("click", async () => {
  const boton = $("carpeta");
  boton.disabled = true;
  escribir($("error-carpeta"), "");
  try {
    await enviar("/api/carpeta", {});
  } catch (e) {
    if (!(e instanceof ErrorServidor)) throw e;
    escribir($("error-carpeta"), e.message);
  } finally {
    boton.disabled = false;
    devolverFoco(boton);
  }
});


// Actualizar

$("actualizar").addEventListener("click", async () => {
  const boton = $("actualizar");
  const estado = $("estado-actualizar");
  boton.disabled = true;
  estado.classList.remove("error");
  escribir(estado, "Buscando… Puede tardar un minuto.");
  try {
    escribir(estado, (await enviar("/api/actualizar", {})).mensaje);
  } catch (e) {
    if (!(e instanceof ErrorServidor)) throw e;
    estado.classList.add("error");
    escribir(estado, e.message);
  } finally {
    boton.disabled = false;
    devolverFoco(boton);
  }
});

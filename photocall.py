#!/usr/bin/env python3
"""
Photocall WiFi - fotomaton casero para fiestas, servido desde un portatil.

Los invitados escanean un QR, pulsan un boton en su movil y un segundo movil
(la camara) hace la foto: les llega al instante y se proyecta para todos.

Instalacion:
    pip install -r requirements.txt

Arranque:
    python photocall.py --titulo "Mi fiesta" --ssid "WiFiFiesta" --clave "clavewifi"

Opciones utiles:
    --copia RUTA        segunda copia de cada foto en otra carpeta (mejor en otro disco)
    --url-publica URL   direccion de un tunel HTTPS para entrar con datos moviles
    --comprobar         revisa las fotos guardadas y sale

Si existe un archivo config.json junto al script, se usan sus frases, adornos,
color y cuenta atras (ver config.ejemplo.json).

Licencia MIT.
"""
import argparse
import html
import json
import os
import sys
import secrets
import socket
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import qrcode
import qrcode.image.svg
from flask import Flask, Response, abort, jsonify, request, send_from_directory
from werkzeug.serving import ThreadedWSGIServer, make_server, make_ssl_devcert
import ssl

CARPETA = Path(__file__).resolve().parent / "fotos"
CARPETA.mkdir(exist_ok=True)

ABANDONO_S = 15   # un invitado en cola que deja de consultar se descarta
DISPARO_S = 25    # tiempo maximo para que el kiosko suba la foto

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024

BASE = Path(__file__).resolve().parent
COLOR_BASE = "#ff4f8b"
cfg = {
    "titulo": "Photocall", "url_invitados": "", "ssid": "", "clave": "", "copia": None,
    "color": COLOR_BASE, "cuenta_atras": 3,
    "frases": ["¡Qué guapos!", "¡Patataaa!", "Foto para la historia", "¡Viva la familia!",
               "Esto va al marco del salón", "¡Otra, otra!", "Sonrisas de anuncio", "Momentazo"],
    "adornos": ["🎉", "🥳", "🎈", "✨", "💃", "🕺", "🎊", "😎"],
}
cerrojo = threading.Lock()
trabajos = {}      # id -> {estado, visto, inicio, archivo}
cola = deque()     # ids en espera
actual = {"id": None}


# ---------------------------------------------------------------- API

@app.post("/api/pedir")
def pedir():
    ident = secrets.token_urlsafe(6)
    with cerrojo:
        trabajos[ident] = {"estado": "espera", "visto": time.time(), "inicio": 0, "archivo": None}
        cola.append(ident)
    return jsonify(id=ident)


@app.get("/api/estado/<ident>")
def estado(ident):
    with cerrojo:
        t = trabajos.get(ident)
        if not t:
            return jsonify(estado="error")
        t["visto"] = time.time()
        r = {"estado": t["estado"]}
        if t["estado"] == "espera":
            r["posicion"] = list(cola).index(ident) + 1 if ident in cola else 1
        if t["estado"] == "hecha":
            r["url"] = "/fotos/" + t["archivo"]
    return jsonify(r)


@app.get("/api/siguiente")
def siguiente():
    """La consulta el kiosko: devuelve el siguiente turno o nada."""
    ahora = time.time()
    with cerrojo:
        a = trabajos.get(actual["id"]) if actual["id"] else None
        if a and a["estado"] == "disparo":
            if ahora - a["inicio"] < DISPARO_S:
                return jsonify(id=None)
            a["estado"] = "error"
        actual["id"] = None
        while cola:
            ident = cola.popleft()
            t = trabajos[ident]
            if ahora - t["visto"] > ABANDONO_S:
                t["estado"] = "error"
                continue
            t["estado"] = "disparo"
            t["inicio"] = ahora
            actual["id"] = ident
            return jsonify(id=ident)
    return jsonify(id=None)


@app.post("/api/subir/<ident>")
def subir(ident):
    datos = request.get_data()
    if not datos.startswith(b"\xff\xd8"):
        abort(400)
    with cerrojo:
        t = trabajos.get(ident)
        if not t or t["estado"] != "disparo":
            abort(409)
    nombre = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + ident + ".jpg"
    try:
        guardar(CARPETA, nombre, datos)
    except OSError as e:
        print("  [ERROR] No se pudo guardar %s: %s" % (nombre, e), file=sys.stderr)
        with cerrojo:
            t["estado"] = "error"
            actual["id"] = None
        abort(500)
    if cfg["copia"]:
        try:
            guardar(cfg["copia"], nombre, datos)
        except OSError as e:
            print("  [AVISO] Fallo la segunda copia de %s: %s" % (nombre, e), file=sys.stderr)
    with cerrojo:
        t["archivo"] = nombre
        t["estado"] = "hecha"
        actual["id"] = None
    return jsonify(ok=True)


def guardar(carpeta, nombre, datos):
    """Escribe en un temporal, fuerza el volcado a disco, renombra y relee."""
    tmp = carpeta / (nombre + ".tmp")
    with open(tmp, "wb") as f:
        f.write(datos)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, carpeta / nombre)
    if (carpeta / nombre).read_bytes() != datos:
        raise OSError("lo leido no coincide con lo escrito")


def es_jpeg_integro(ruta):
    try:
        with open(ruta, "rb") as f:
            ini = f.read(3)
            f.seek(-2, os.SEEK_END)
            return ini == b"\xff\xd8\xff" and f.read(2) == b"\xff\xd9"
    except OSError:
        return False


def comprobar_fotos(carpeta):
    fotos = sorted(carpeta.glob("*.jpg"))
    return len(fotos), [p.name for p in fotos if not es_jpeg_integro(p)]


@app.get("/fotos/<nombre>")
def foto(nombre):
    return send_from_directory(CARPETA, nombre)


# ------------------------------------------------------------- paginas

def pagina(cuerpo):
    cuerpo = cuerpo.replace("__TITULO_JS__", json.dumps(cfg["titulo"]))
    cuerpo = cuerpo.replace("__FRASES_JS__", json.dumps(cfg["frases"], ensure_ascii=False))
    cuerpo = cuerpo.replace("__ADORNOS_JS__", json.dumps(cfg["adornos"], ensure_ascii=False))
    cuerpo = cuerpo.replace("__CUENTA_JS__", str(cfg["cuenta_atras"]))
    cuerpo = cuerpo.replace(COLOR_BASE, cfg["color"])
    cuerpo = cuerpo.replace("__TITULO__", html.escape(cfg["titulo"]))
    return Response(cuerpo, mimetype="text/html")


CABECERA = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>__TITULO__</title>
<style>
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#14121f;color:#fff;
 min-height:100vh;display:flex;flex-direction:column;align-items:center;text-align:center}
h1{font-size:1.5rem;margin:1.2rem 1rem .3rem}
p{margin:.4rem 1rem;color:#cfcbe6}
a{color:#ffd166}
.boton{display:inline-block;border:0;border-radius:999px;background:#ff4f8b;color:#fff;font-size:1.6rem;
 font-weight:700;padding:1.1rem 2.6rem;margin:1.2rem;text-decoration:none;cursor:pointer}
.boton.sec{background:#2d2a44;font-size:1.1rem;padding:.8rem 1.6rem;margin:.4rem}
.boton:disabled{opacity:.5}
</style></head><body>"""

INVITADO = CABECERA + """
<h1>__TITULO__</h1>
<div id="inicio">
  <p>Colócate delante de la cámara y pulsa el botón.</p>
  <button class="boton" id="pedir">📸 ¡Foto!</button>
  <p><a href="/galeria">Ver todas las fotos</a></p>
</div>
<div id="espera" hidden>
  <p id="msg" style="font-size:1.6rem;color:#fff;margin-top:3rem"></p>
</div>
<div id="resultado" hidden>
  <img id="img" alt="Tu foto" style="max-width:94vw;max-height:62vh;border-radius:12px;margin-top:.6rem">
  <p>Mantén pulsada la foto para guardarla, o usa el botón.</p>
  <a class="boton sec" id="bajar" download>⬇️ Descargar</a>
  <button class="boton sec" id="otra">📸 Otra foto</button>
</div>
<script>
const $ = id => document.getElementById(id);
function ver(id){ for (const s of ['inicio','espera','resultado']) $(s).hidden = (s !== id); }
async function pedir(){
  ver('espera'); $('msg').textContent = 'Preparando…';
  let id;
  try { id = (await (await fetch('/api/pedir',{method:'POST'})).json()).id; }
  catch(e){ fallo(); return; }
  const t = setInterval(async () => {
    let e;
    try { e = await (await fetch('/api/estado/' + id)).json(); } catch(err){ return; }
    if (e.estado === 'espera') $('msg').textContent = e.posicion > 1 ? 'Hay ' + (e.posicion-1) + ' delante de ti…' : 'Tu turno enseguida…';
    else if (e.estado === 'disparo') $('msg').textContent = '😄 ¡Mira a la cámara!';
    else if (e.estado === 'hecha'){ clearInterval(t); $('img').src = e.url; $('bajar').href = e.url; ver('resultado'); }
    else { clearInterval(t); fallo(); }
  }, 600);
}
function fallo(){ ver('inicio'); alert('No se pudo hacer la foto. Inténtalo otra vez.'); }
$('pedir').onclick = pedir; $('otra').onclick = pedir;
</script></body></html>"""

KIOSKO = CABECERA + """
<style>
body{background:#000;overflow:hidden}
video{position:fixed;inset:0;width:100vw;height:100vh;object-fit:cover}
video.espejo{transform:scaleX(-1)}
#capa{position:fixed;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;pointer-events:none}
#rotulo{background:rgba(20,18,31,.7);padding:.8rem 1.4rem;border-radius:16px;margin-bottom:6vh;font-size:1.5rem;font-weight:600}
#cuenta{position:fixed;inset:0;display:flex;align-items:center;justify-content:center;font-size:42vmin;font-weight:800;
 text-shadow:0 0 30px #000;pointer-events:none}
#flash{position:fixed;inset:0;background:#fff;opacity:0;pointer-events:none;transition:opacity .35s}
#previa{position:fixed;inset:0;width:100vw;height:100vh;object-fit:contain;background:#000}
#girar{position:fixed;top:10px;right:10px;margin:0;opacity:.6}
#arranque{position:fixed;inset:0;background:#14121f;display:flex;flex-direction:column;align-items:center;justify-content:center;z-index:9}
</style>
<video id="v" autoplay playsinline muted class="espejo"></video>
<img id="previa" hidden alt="">
<div id="capa"><div id="rotulo">Escanea el QR y pulsa «¡Foto!»</div></div>
<div id="cuenta"></div><div id="flash"></div>
<button class="boton sec" id="girar">🔄</button>
<div id="arranque"><h1>__TITULO__</h1><p>Móvil-cámara del photocall</p>
<button class="boton" id="empezar">Empezar</button><p id="err"></p></div>
<canvas id="c" hidden></canvas>
<script>
const TITULO = __TITULO_JS__;
const FRASES = __FRASES_JS__;
const ADORNOS = __ADORNOS_JS__;
const CUENTA = __CUENTA_JS__;
const $ = id => document.getElementById(id);
const pausa = ms => new Promise(r => setTimeout(r, ms));
let frontal = true, flujo = null, ocupado = false;

async function camara(){
  if (flujo) flujo.getTracks().forEach(t => t.stop());
  flujo = await navigator.mediaDevices.getUserMedia({audio:false,
    video:{facingMode: frontal ? 'user' : 'environment', width:{ideal:1920}, height:{ideal:1080}}});
  $('v').srcObject = flujo; $('v').classList.toggle('espejo', frontal);
}
$('girar').onclick = async () => { frontal = !frontal; try { await camara(); } catch(e){} };
$('empezar').onclick = async () => {
  try { await camara(); } catch(e){
    $('err').textContent = 'No puedo usar la cámara: ' + e.message + '. Abre esta página por https y da permiso.'; return; }
  try { await document.documentElement.requestFullscreen(); } catch(e){}
  try { await navigator.wakeLock.request('screen'); } catch(e){}
  $('arranque').hidden = true; $('arranque').style.display = 'none';
  setInterval(turno, 700);
};
document.addEventListener('visibilitychange', async () => {
  if (document.visibilityState === 'visible') { try { await navigator.wakeLock.request('screen'); } catch(e){} }
});

function capturar(){
  const v = $('v'), c = $('c'), w = v.videoWidth, h = v.videoHeight, x = c.getContext('2d');
  c.width = w; c.height = h;
  x.save(); if (frontal){ x.translate(w,0); x.scale(-1,1); } x.drawImage(v,0,0,w,h); x.restore();
  const u = Math.min(w,h)/100;
  x.lineWidth = 2.4*u; x.strokeStyle = '#ff4f8b'; x.strokeRect(1.2*u,1.2*u,w-2.4*u,h-2.4*u);
  x.fillStyle = 'rgba(20,18,31,.72)'; x.fillRect(0,h-15*u,w,15*u);
  x.textAlign = 'center'; x.fillStyle = '#fff';
  x.font = '700 ' + (5.2*u) + 'px system-ui,sans-serif'; x.fillText(TITULO, w/2, h-8.4*u, w*0.9);
  x.fillStyle = '#ffd166'; x.font = '500 ' + (3.6*u) + 'px system-ui,sans-serif';
  x.fillText(FRASES[Math.floor(Math.random()*FRASES.length)], w/2, h-3.2*u, w*0.9);
  x.font = (9*u) + 'px serif';
  const a = () => ADORNOS[Math.floor(Math.random()*ADORNOS.length)];
  x.textAlign = 'left'; x.fillText(a(), 4*u, 12*u);
  x.textAlign = 'right'; x.fillText(a(), w-4*u, 12*u);
  return new Promise(r => c.toBlob(r, 'image/jpeg', 0.9));
}

async function turno(){
  if (ocupado) return;
  let j; try { j = await (await fetch('/api/siguiente')).json(); } catch(e){ return; }
  if (!j.id) return;
  ocupado = true;
  try {
    $('rotulo').textContent = '¡Preparados!';
    for (let n = CUENTA; n >= 1; n--){ $('cuenta').textContent = n; await pausa(1000); }
    $('cuenta').textContent = '';
    $('flash').style.transition = 'none'; $('flash').style.opacity = 1;
    const blob = await capturar();
    await pausa(60); $('flash').style.transition = 'opacity .35s'; $('flash').style.opacity = 0;
    $('previa').src = URL.createObjectURL(blob); $('previa').hidden = false;
    $('rotulo').textContent = '¡Enviada a tu móvil!';
    await fetch('/api/subir/' + j.id, {method:'POST', headers:{'Content-Type':'image/jpeg'}, body: blob});
    await pausa(3000);
  } catch(e){}
  $('previa').hidden = true; $('rotulo').textContent = 'Escanea el QR y pulsa «¡Foto!»';
  ocupado = false;
}
</script></body></html>"""


@app.get("/")
def invitado():
    return pagina(INVITADO)


@app.get("/kiosko")
def kiosko():
    return pagina(KIOSKO)


@app.get("/galeria")
def galeria():
    fotos = sorted((p.name for p in CARPETA.glob("*.jpg")), reverse=True)
    items = "".join(
        '<a href="/fotos/%s"><img loading="lazy" src="/fotos/%s" alt=""></a>' % (n, n) for n in fotos
    ) or "<p>Todavía no hay fotos.</p>"
    cuerpo = CABECERA + """<style>.g{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:6px;
    width:100%;padding:8px}.g img{width:100%;aspect-ratio:1;object-fit:cover;border-radius:8px}</style>
    <h1>__TITULO__</h1><p><a href="/">← Hacerme una foto</a> · """ + str(len(fotos)) + """ fotos</p>
    <div class="g">""" + items + "</div></body></html>"
    return pagina(cuerpo)


@app.get("/api/fotos")
def lista_fotos():
    return jsonify(fotos=sorted(p.name for p in CARPETA.glob("*.jpg")))


PROYECTOR = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Proyector - __TITULO__</title>
<style>
html,body{margin:0;height:100%;background:#000;overflow:hidden;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:#fff;cursor:none}
.f{position:fixed;inset:0;width:100vw;height:100vh;object-fit:contain;opacity:0;transition:opacity 1s}
.f.on{opacity:1}
#nueva{position:fixed;top:3vh;left:3vh;background:#ff4f8b;padding:1.2vh 3vh;border-radius:999px;font-size:4vh;font-weight:800;
 opacity:0;transition:opacity .5s}
#nueva.on{opacity:1}
.qr{position:fixed;bottom:2.5vh;background:#fff;color:#000;border-radius:2vh;padding:1.2vh;text-align:center;
 font-size:2.2vh;font-weight:700}
.qr svg{width:19vh;height:19vh;display:block}
.qr.der{right:2.5vh}.qr.izq{left:2.5vh}
#vacio{position:fixed;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;font-size:5vh;text-align:center}
#vacio b{font-size:8vh;margin-bottom:2vh}
</style></head><body>
<div id="vacio"><b>📸 __TITULO__</b>Escanea el QR y hazte la primera foto</div>
<img class="f" id="a" alt=""><img class="f" id="b" alt="">
<div id="nueva">✨ ¡Nueva foto!</div>
<div class="qr izq">__QR__Hazte la tuya</div>
<div class="qr der">__QR__Hazte la tuya</div>
<script>
const PASE_MS = 6000, NUEVA_MS = 10000;
let todas = [], pendientes = [], primera = true, cara = 0, pos = 0, reloj = null;
const capas = [document.getElementById('a'), document.getElementById('b')];
function mostrar(nombre, esNueva){
  const sig = capas[1 - cara], act = capas[cara];
  sig.onload = () => { sig.classList.add('on'); act.classList.remove('on'); cara = 1 - cara; };
  sig.src = '/fotos/' + nombre;
  document.getElementById('nueva').classList.toggle('on', esNueva);
  document.getElementById('vacio').style.display = 'none';
}
function paso(){
  clearTimeout(reloj);
  if (pendientes.length){ mostrar(pendientes.shift(), true); reloj = setTimeout(paso, NUEVA_MS); return; }
  if (todas.length){ pos = (pos + 1) % todas.length; mostrar(todas[todas.length - 1 - pos], false); }
  reloj = setTimeout(paso, PASE_MS);
}
async function sondeo(){
  try {
    const l = (await (await fetch('/api/fotos')).json()).fotos;
    const nuevas = l.filter(n => !todas.includes(n));
    todas = l;
    if (nuevas.length && !primera){ const libre = !pendientes.length; pendientes.push(...nuevas);
      if (libre && !document.getElementById('nueva').classList.contains('on')) paso(); }
    primera = false;
  } catch(e){}
}
document.body.onclick = () => { try { document.documentElement.requestFullscreen(); } catch(e){} };
sondeo().then(paso); setInterval(sondeo, 1500);
</script></body></html>"""


@app.get("/proyector")
def proyector():
    return pagina(PROYECTOR.replace("__QR__", svg_qr(cfg["url_invitados"])))


def svg_qr(texto):
    img = qrcode.make(texto, image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=2)
    return img.to_string(encoding="unicode")


@app.get("/qr")
def qr():
    bloques = ""
    if cfg["ssid"]:
        def esc(s):
            return "".join("\\" + ch if ch in '\\;,:"' else ch for ch in s)
        wifi = "WIFI:T:WPA;S:%s;P:%s;;" % (esc(cfg["ssid"]), esc(cfg["clave"]))
        bloques += "<section><h2>1 · Conéctate al WiFi</h2>%s<p>Red: <b>%s</b></p></section>" % (
            svg_qr(wifi), html.escape(cfg["ssid"]))
    paso = "2 · " if cfg["ssid"] else ""
    bloques += "<section><h2>%s¡Hazte la foto!</h2>%s<p>%s</p></section>" % (
        paso, svg_qr(cfg["url_invitados"]), html.escape(cfg["url_invitados"]))
    cuerpo = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>QR photocall</title>
    <style>body{font-family:system-ui,sans-serif;text-align:center;color:#000;background:#fff}
    main{display:flex;flex-wrap:wrap;justify-content:center;gap:2rem}section{width:340px}
    svg{width:300px;height:300px}h1{font-size:2.2rem}</style></head><body>
    <h1>📸 __TITULO__</h1><main>""" + bloques + "</main></body></html>"
    return pagina(cuerpo)


# ------------------------------------------------------------ arranque

class ServidorTLS(ThreadedWSGIServer):
    """HTTPS con la negociacion TLS dentro del hilo de cada conexion.

    El servidor de desarrollo de werkzeug negocia TLS en el bucle principal, y
    una sola conexion muda (las preconexiones de Chrome) lo deja bloqueado.
    """

    def __init__(self, host, port, aplicacion, contexto):
        super().__init__(host, port, aplicacion)
        self.ssl_context = contexto

    def finish_request(self, request, client_address):
        try:
            request.settimeout(8)
            seguro = self.ssl_context.wrap_socket(request, server_side=True)
            seguro.settimeout(60)
        except (ssl.SSLError, OSError):
            return
        try:
            super().finish_request(seguro, client_address)
        finally:
            try:
                seguro.close()
            except OSError:
                pass


def contexto_tls(ip):
    """Certificado autofirmado guardado en disco: se acepta una vez y vale entre reinicios."""
    base = BASE / ("certificado_" + ip.replace(".", "_"))
    crt, key = Path(str(base) + ".crt"), Path(str(base) + ".key")
    if not (crt.exists() and key.exists()):
        make_ssl_devcert(str(base), host=ip)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(crt), str(key))
    return ctx


def ip_local():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.1.1", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def cargar_config():
    ruta = BASE / "config.json"
    if not ruta.exists():
        return
    try:
        c = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        sys.exit("config.json no es valido: %s" % e)
    for clave in ("frases", "adornos"):
        v = c.get(clave)
        if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            cfg[clave] = v
    col = c.get("color")
    if isinstance(col, str) and len(col) == 7 and col[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in col[1:]):
        cfg["color"] = col
    n = c.get("cuenta_atras")
    if isinstance(n, int) and 1 <= n <= 10:
        cfg["cuenta_atras"] = n


def main():
    ap = argparse.ArgumentParser(description="Photocall WiFi")
    ap.add_argument("--titulo", default="Photocall")
    ap.add_argument("--ip", default=None, help="IP del portatil en la red del router (se detecta sola)")
    ap.add_argument("--puerto", type=int, default=8080, help="puerto HTTP para invitados")
    ap.add_argument("--puerto-kiosko", type=int, default=8443, help="puerto HTTPS para el movil-camara")
    ap.add_argument("--ssid", default="", help="nombre del WiFi, para generar su QR")
    ap.add_argument("--clave", default="", help="clave del WiFi, para generar su QR")
    ap.add_argument("--url-publica", default="", help="direccion publica (tunel) para que entren con datos moviles")
    ap.add_argument("--copia", default="", help="carpeta para una segunda copia de cada foto (mejor en otro disco)")
    ap.add_argument("--comprobar", action="store_true", help="revisa las fotos guardadas y sale")
    a = ap.parse_args()

    total, malas = comprobar_fotos(CARPETA)
    if a.comprobar:
        print("%d fotos en %s; %d danadas" % (total, CARPETA, len(malas)))
        for n in malas:
            print("  danada:", n)
        sys.exit(1 if malas else 0)
    cargar_config()
    if a.copia:
        cfg["copia"] = Path(a.copia).expanduser().resolve()
        cfg["copia"].mkdir(parents=True, exist_ok=True)

    ip = a.ip or ip_local()
    cfg.update(titulo=a.titulo, ssid=a.ssid, clave=a.clave,
               url_invitados=(a.url_publica.rstrip("/") + "/") if a.url_publica else "http://%s:%d/" % (ip, a.puerto))

    http = make_server("0.0.0.0", a.puerto, app, threaded=True)
    https = ServidorTLS("0.0.0.0", a.puerto_kiosko, app, contexto_tls(ip))
    threading.Thread(target=https.serve_forever, daemon=True).start()

    print("\n  PHOTOCALL en marcha - fotos en:", CARPETA)
    print("  Fotos ya guardadas: %d%s" % (total, "  (ATENCION: %d danadas, usa --comprobar)" % len(malas) if malas else ""))
    print("  Segunda copia:     ", cfg["copia"] or "no (recomendado: --copia RUTA en otro disco)")
    print("  Invitados (QR):   ", cfg["url_invitados"])
    print("  Movil-camara:      https://%s:%d/kiosko" % (ip, a.puerto_kiosko))
    print("  QR para imprimir:  http://%s:%d/qr" % (ip, a.puerto))
    print("  Proyector:         http://localhost:%d/proyector" % a.puerto)
    print("  Galeria:         http://%s:%d/galeria" % (ip, a.puerto))
    print("  Ctrl+C para parar\n")
    try:
        http.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

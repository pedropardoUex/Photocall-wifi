# Photocall WiFi

Fotomatón casero para fiestas y celebraciones: un portátil, un móvil viejo como cámara y la WiFi del evento. Sin apps que instalar y sin servicios en la nube.

*English summary [below](#english).*

## Cómo funciona

1. El invitado escanea un código QR con su móvil.
2. Pulsa el botón **¡Foto!**.
3. El móvil-cámara muestra una cuenta atrás y dispara.
4. La foto le aparece en su pantalla en un par de segundos, lista para descargar, y se proyecta para toda la sala.

Todo lo sirve un único script de Python, `photocall.py`, que ofrece cuatro páginas:

| Página | Quién la abre | Para qué |
|---|---|---|
| `/` | Invitados (por QR) | Pedir la foto y recibirla |
| `/kiosko` | El móvil-cámara | Cuenta atrás, disparo y marco |
| `/proyector` | El portátil, en un cañón o tele | Pase de fotos con aviso de cada foto nueva |
| `/galeria` | Cualquiera | Ver todas las fotos |
| `/qr` | Tú, antes de la fiesta | Imprimir los QR (WiFi y photocall) |

Si varios invitados pulsan a la vez, el servidor los pone en cola y cada uno recibe solo su foto.

## Qué necesitas

- Un portátil con Python 3.9 o superior.
- Un móvil con navegador moderno que haga de cámara (no necesita SIM), con trípode y cargador.
- Una red WiFi común para todos: un router 4G/5G, el router del local o un punto de acceso.
- Opcional: un proyector o una tele conectados al portátil.

## Instalación

```bash
git clone https://github.com/pedropardoUex/Photocall-wifi.git
cd Photocall-wifi
pip install -r requirements.txt
```

En Windows, si `pip` no se reconoce, usa `py -m pip install -r requirements.txt` y arranca con `py photocall.py`.

## Uso

```bash
python photocall.py --titulo "Bodas de plata" --ssid "WiFiFiesta" --clave "clavewifi" --copia "D:\copia_fotos"
```

Al arrancar, el script muestra en consola las direcciones de cada página.

1. Abre la página de **QR** e imprímela.
2. En el móvil-cámara abre la dirección `https://…:8443/kiosko`, acepta el aviso de certificado (es autofirmado), pulsa **Empezar** y da permiso a la cámara.
3. En el portátil abre `http://localhost:8080/proyector` y ponlo a pantalla completa en el cañón.

Las fotos se guardan en la carpeta `fotos/`, junto al script.

### Opciones

| Opción | Descripción |
|---|---|
| `--titulo` | Texto que aparece en las páginas y en el marco de cada foto |
| `--ssid`, `--clave` | Datos del WiFi, para generar el QR de conexión |
| `--copia RUTA` | Segunda copia de cada foto en otra carpeta. **Muy recomendable, y mejor en otro disco** |
| `--url-publica URL` | Dirección HTTPS de un túnel, para que los invitados entren con sus datos móviles |
| `--ip` | IP del portátil, si la detección automática falla |
| `--puerto`, `--puerto-kiosko` | Puertos HTTP (8080) y HTTPS (8443) |
| `--comprobar` | Revisa que las fotos guardadas sean JPEG íntegros y termina |

### Personalización

Copia `config.ejemplo.json` como `config.json` y edita las frases, los emojis de adorno, el color del marco y los segundos de cuenta atrás.

### Sin conectarse a la WiFi del evento

Los invitados pueden usar sus datos móviles si publicas el servidor con un túnel, por ejemplo con `cloudflared` (Cloudflare Tunnel):

```bash
cloudflared tunnel --url http://localhost:8080
python photocall.py --titulo "Mi fiesta" --url-publica https://la-direccion-que-te-de.trycloudflare.com
```

El túnel lleva certificado válido, así que el móvil-cámara también puede usar esa dirección (`…/kiosko`) sin avisos.

## Cuida las fotos: lección aprendida

En el primer uso real de este programa, el disco donde se guardaban las fotos falló en silencio a mitad de la fiesta: los invitados veían sus fotos con normalidad, pero unas 200 quedaron ilegibles en el disco. Desde entonces el programa:

- Fuerza el volcado a disco de cada foto (`fsync`) y la relee para comprobarla.
- Puede guardar una **segunda copia** con `--copia`. Es la única protección real frente a un disco que falla, así que apúntala a otro disco físico.
- Avisa al arrancar si encuentra fotos dañadas y ofrece `--comprobar` para revisarlas.

Recomendaciones: guarda las fotos en el disco interno del portátil y no en un USB, una tarjeta o una carpeta sincronizada; usa `--copia`; y ejecuta `--comprobar` al terminar, antes de apagar.

## Privacidad y seguridad

- No hay usuarios ni contraseñas: cualquiera que esté en la red (o tenga el enlace del túnel) puede ver la galería. Está pensado para eventos privados y redes de confianza.
- Todo lo que se dispara se muestra en el proyector. Conviene avisarlo en el cartel del photocall.
- Las fotos son de tus invitados: no las publiques sin su permiso. El `.gitignore` de este repositorio excluye la carpeta `fotos/` y el certificado.
- En el router, usa una red de invitados con aislamiento de clientes y conecta el portátil por cable si es posible.

## Problemas frecuentes

- **El móvil-cámara dice que el certificado no es válido.** Es normal: pulsa *Configuración avanzada* y *Acceder*. Si no aparece esa opción, revisa la fecha y la hora del móvil.
- **El móvil no llega al portátil.** Comprueba que ambos están en la misma red, que el firewall de Windows permite Python en redes privadas y que la red no es la de invitados con aislamiento entre WiFi.
- **La cámara no arranca.** Los navegadores solo permiten usar la cámara por HTTPS: usa la dirección del puerto 8443 o la del túnel.
- **El QR impreso ya no funciona.** La IP del portátil ha cambiado. Resérvala en el router (DHCP estático) e imprime los QR conectado a la red definitiva.
- **El portátil se suspende.** Desactiva la suspensión durante el evento y deja el móvil-cámara enchufado.

## Licencia

[MIT](LICENSE). Úsalo, modifícalo y compártelo libremente.

---

## English

**Photocall WiFi** is a do-it-yourself photo booth for parties: a laptop, a spare phone acting as the camera, and the event's WiFi. No apps to install and no cloud services.

Guests scan a QR code and tap a button on their own phone. The camera phone shows a countdown and takes the picture, which reaches the guest's screen within a couple of seconds and is also shown on a projector for the whole room. Simultaneous requests are queued, and each guest only receives their own photo.

### Quick start

```bash
git clone https://github.com/pedropardoUex/Photocall-wifi.git
cd Photocall-wifi
pip install -r requirements.txt
python photocall.py --titulo "My party" --ssid "PartyWiFi" --clave "wifipassword" --copia /path/on/another/disk
```

The console prints the address of each page:

- `/qr`: printable QR codes (WiFi and photo booth).
- `/kiosko`: open it on the camera phone over HTTPS (port 8443) and accept the self-signed certificate.
- `/proyector`: slideshow for a projector or TV.
- `/galeria`: all photos.

Use `--url-publica` with an HTTPS tunnel (such as cloudflared) to let guests join over mobile data. Copy `config.ejemplo.json` to `config.json` to change captions, emojis, frame colour and countdown length. The interface is in Spanish.

### Keep the photos safe

On its first real outing, the disk holding the photos failed silently and about 200 pictures were lost. The program now syncs and re-reads every file, can keep a second copy with `--copia` (point it at a different physical disk), and offers `--comprobar` to verify the saved photos.

### Privacy

There is no authentication: anyone on the network, or with the tunnel link, can browse the gallery. It is meant for private events on trusted networks. Do not publish your guests' photos without their consent.

Released under the [MIT licence](LICENSE).

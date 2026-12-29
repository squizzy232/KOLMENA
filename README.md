<p align="center">
  <img src="icono/icono-256.png" alt="Logo de KOLMENA" width="160">
</p>

# KOLMENA

Un tablón con tus chats de Claude: muévelos, escríbeles y únelos para que se pasen el trabajo entre ellos.

![KOLMENA](KOLMENA.png)

![Conexión entre dos chats](CONEXION.png)

<p align="center">
  <img src="PERMISO.png" alt="Un chat pidiendo permiso" width="440">
</p>

## Requisitos

- Linux con escritorio gráfico (X11 o Wayland)
- Python 3.10 o superior
- Una suscripción de Claude o una clave API de Anthropic
- [Claude Code](https://code.claude.com/docs/en/setup). Si no lo tienes, KOLMENA te ofrece instalarlo
- `bubblewrap` y `socat`, para usar una clave API o dejar chats libres en su carpeta
- `secret-tool` (opcional), para guardar la clave API en el llavero del sistema

En Debian/Ubuntu:

```sh
sudo apt install python3-venv bubblewrap socat libsecret-tools
```

En Arch / CachyOS:

```sh
sudo pacman -S bubblewrap socat libsecret
```

## Cómo usarlo

```sh
git clone https://github.com/squizzy232/KOLMENA.git
cd KOLMENA
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./abrir.sh
```

La instalación ocupa alrededor de 1 GB.

La primera vez eliges cómo conectarte: con tu sesión de Claude Code o con una clave API.

<p align="center">
  <img src="BIENVENIDA.png" alt="Elegir cómo conectarse a Claude" width="560">
</p>

1. Pulsa **+ Nuevo chat** y elige nombre, carpeta, modelo y nivel de esfuerzo.

   <img src="ESFUERZO.png" alt="Crear un chat y elegir su esfuerzo" width="560">

2. Para unir dos chats, arrastra **⬤➜** de uno a otro.
3. Haz clic en la conexión para encenderla. Desde ese momento, el primero puede encargarle cosas al segundo, y los dos pueden ver qué hace el otro.

Tus tablones y conversaciones se guardan en `datos/`, junto al programa: no compartas esa carpeta. La clave API nunca se guarda ahí.

## Funciones

- **Tablones:** ten varios y cambia de uno a otro. Los chats de los que no ves siguen trabajando.
- **Conexiones:** los encargos van en un solo sentido, el de la flecha grande. Cada chat decide cuándo hace falta encargar algo: si solo charlas con él, no manda nada. Con clic derecho le dices para qué es la conexión, como «Cuando acabes algo, que busque fallos».
- **Enterarse de lo demás:** con la conexión encendida, cada chat puede mirar qué hace el otro. Pregúntale «¿cómo va?» y te lo cuenta, sin molestar al que trabaja.
- **Dictar:** pulsa en un chat, mantén el **espacio** mientras hablas y suéltalo, como en Claude Code. El texto sale en el chat, para que lo corrijas antes de enviarlo. Usa el dictado de Claude Code: la voz la pasa a texto Anthropic, no gasta de tu plan y hace falta tu sesión, así que no va con clave API.

  <img src="DICTAR.png" alt="Dictar a un chat manteniendo el espacio" width="560">

- **Editar chats:** con clic derecho cambias el nombre, la carpeta, el modelo o el esfuerzo, o eliminas el chat.
- **Nivel de esfuerzo:** elige en cada chat cuánto piensa Claude, de «Bajo» a «Máximo». Cuanto más alto, más tarda y más gasta.
- **Conversaciones anteriores:** el botón **↺** sigue una copia de una conversación de Claude Code. La original no cambia.
- **Avisar al terminar:** con **🔔** encendido, sale un cartel cuando ese chat termina.
- **Permisos:** cuando un chat necesita permiso, su tarjeta se pone amarilla y decides tú.
- **Libre en su carpeta:** deja que un chat trabaje sin pedirte permiso nunca. Puede cambiar lo que hay en su carpeta, leer fuera de ella (menos claves y datos privados) e ir a internet. Lo demás no lo hace: te dice qué falta.
- **Gasto:** con tu sesión, ves cuánto llevas usado de tu plan. Con clave API, el gasto aproximado, los precios de cada modelo y un tope diario.
- **PARAR TODO:** para los chats y apaga las conexiones de todos los tablones.

**Ojo con el gasto:** los chats unidos en círculo pueden seguir haciéndose encargos, y gastando, hasta que los paras, apagas una conexión o llegan al tope. El tope diario puede pasarse un poco: pon también un límite en la consola de Anthropic.

KOLMENA no es un producto de Anthropic ni tiene relación con esa empresa.

## Licencia

[MIT](LICENSE).

# Disposición de pantallas — gestor de monitores para Hyprland

Aplicación gráfica, al estilo de los **Ajustes de Pantallas de GNOME**, para
organizar y configurar los monitores de esta laptop (la pantalla interna y las
que le conectes) sin tocar archivos de configuración.

## Qué hace

- **Arreglo visual (arrastrar y soltar):** mueve las pantallas en el lienzo para
  colocarlas donde las necesites. Se “imantan” a los bordes de las demás (con
  guías de alineación), el cursor cambia al arrastrar y se impide el solapamiento.
- **Selección por pantalla:** haz clic en una pantalla del lienzo y abajo
  aparecen **sus** ajustes (resolución, frecuencia, escala, orientación, pantalla
  principal y espejo) en una lista estilo GNOME.
- **Orientación:** normal, vertical (90°/270°), invertida (180°) y las cuatro
  variantes **volteadas** (espejo).
- **Espejar pantallas:** reflejar una pantalla sobre otra.
- **Resolución y frecuencia** por pantalla.
- **Escala** (100 %, 125 %, 150 %, 175 %, 200 %, …).
- **Activar/desactivar** cada monitor.
- **Pantalla principal:** fija la pantalla elegida en la posición 0,0.
- **Aplicar con confirmación:** tras aplicar, tienes 25 s para “Mantener
  cambios”; si no, se **revierte** solo (evita quedarte sin imagen).
- **Perfiles:** guarda disposiciones con nombre y reáplicalas con un clic.
- **Escritorios virtuales por pantalla:** decide cuántos escritorios numerados
  tiene cada monitor. Se cambian con `Super+N` (y se mueven ventanas con
  `Super+Shift+N`) sobre la pantalla **donde esté el mouse**.
- **Persistencia opcional al iniciar sesión** mediante un servicio de systemd de
  usuario (no modifica tu configuración de Hyprland).

## Cómo funciona (importante)

Este equipo usa la **configuración Lua de Hyprland**. En este build el comando
clásico `hyprctl keyword monitor` responde `unknown request`, así que la app
aplica los cambios con:

```
hyprctl eval 'hl.monitor({ output="DP-1", mode="1920x1080@100",
                            position="3200x0", scale=1, transform=0 })'
```

y lee el estado con `hyprctl monitors all -j`.

La app **no edita** tu configuración base (`~/.config/hypr/hyprland.lua`,
`dms/*.lua`). Los cambios se aplican en caliente con `hl.monitor`, y para que
**persistan** se sincronizan en tus archivos `user/*.lua` (con respaldo).

### Persistencia (que no se pierda al recargar)

Al pulsar «Aplicar» la app guarda la disposición en dos archivos del usuario, de
modo que sobrevive a un `hyprctl reload` (por ejemplo, **al cambiar el tema de
DMS**, que reaplica `dms/outputs.lua` con `scale = "auto"`):

- **Panel interno** → `user/lid.lua`: modifica solo `mode`/`position`/`scale`
  dentro de `PANEL_SPEC` (que ese archivo reaplica cada pocos segundos).
- **Monitores externos** → `user/outputs.lua`: escribe un bloque `hl.monitor({…})`
  por cada externo (se carga después de `dms/*.lua`, así que **gana** sobre el
  `scale = "auto"` de DMS). El panel interno se excluye aquí (lo gestiona
  `lid.lua`).

En ambos casos se crea antes una copia `*.bak-<fecha>`; para revertir, restaura
el respaldo y recarga Hyprland (`hyprctl reload`).

### Adyacencia (que el ratón cruce entre pantallas)

Las pantallas se mantienen **pegadas** (sin huecos ni solapes): al arrastrar, se
encajan al soltar; y al cambiar resolución/escala/orientación, se recolocan. Sin
huecos, el puntero cruza de una pantalla a otra.

### Escritorios virtuales por pantalla

Cada monitor tiene su propio número de escritorios numerados, y el atajo actúa
sobre el monitor **enfocado**, que con `follow_mouse = 1` es el que tiene el
mouse. Así, `Super+2` cambia al escritorio 2 de la pantalla donde esté el ratón.

- En la app, botón **«Escritorios»** (barra superior): un selector por pantalla
  (1–9) y «Aplicar escritorios».
- La lista de pantallas y sus escritorios vive en
  `~/.config/hypr/user/desks_data.lua` (lo escribe la app, con respaldo
  `.bak-<fecha>`); `user/desks.lua` lo lee y crea los espacios de trabajo
  persistentes y los atajos.
- Cada monitor se reconoce por `serial`/`desc` (externos) o `output` (panel
  interno), así que su número de escritorios **sigue al monitor físico** aunque
  se reconecte en otro puerto, y las reglas existen aunque esté desconectado.
- Los escritorios extra (más de 9) se alcanzan con `Super+Page Up/Down`.
- Los `base` (ID del primer escritorio de cada pantalla) los recalcula el gestor
  por acumulación, en el orden de la lista.

## Uso

```bash
# Interfaz gráfica
~/hypr-display-manager/hypr-display-manager

# o, tras instalar
hypr-display-manager

# Ver estado y perfiles por consola
hypr-display-manager --list

# Ver los escritorios virtuales por pantalla
hypr-display-manager --desks

# Fijar los escritorios de una o más pantallas (p. ej. DP-2 con 5)
hypr-display-manager --set-desks "DP-2=5"

# Aplicar un perfil y salir
hypr-display-manager --apply Casa
```

## Instalación (menú de aplicaciones + PATH)

```bash
~/hypr-display-manager/install.sh
```

Crea un enlace en `~/.local/bin/hypr-display-manager` y una entrada de menú en
`~/.local/share/applications/`.

## Requisitos

- Hyprland con `hyprctl` en el `PATH`.
- Python 3 con PyGObject (GTK 4). En Fedora: `python3-gobject` y `gtk4`.

## Estructura

```
hypr-display-manager/
├── hdm/
│   ├── backend.py    # leer/aplicar vía hyprctl (hl.monitor)
│   ├── canvas.py     # lienzo de disposición (arrastrar/soltar)
│   ├── layout.py     # adyacencia/recolocación de pantallas
│   ├── config_sync.py# guarda la geometría en user/lid.lua y user/outputs.lua
│   ├── desks.py      # escritorios virtuales por pantalla (user/desks_data.lua)
│   ├── window.py     # ventana y panel de ajustes
│   ├── profiles.py   # perfiles y persistencia (systemd --user)
│   └── app.py        # aplicación GTK + CLI
├── main.py           # lanzador
├── hypr-display-manager       # script de arranque
├── hypr-display-manager.desktop
└── install.sh
```

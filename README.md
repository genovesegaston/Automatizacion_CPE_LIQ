# AFIP/ARCA Sync

Sincroniza automáticamente **Cartas de Porte Electrónica (WSCPE)** y
**Liquidaciones Primarias/Secundarias de Granos (WSLPG)** de AFIP/ARCA hacia
una hoja de **Google Sheets**, con soporte para múltiples empresas (perfiles)
en la misma instalación.

Incluye:
- Motor de sincronización sin duplicados (inserta lo nuevo, actualiza lo que
  cambió, deja traza en una hoja de log).
- Scraping vía Playwright del portal ARCA para las liquidaciones recibidas.
- Interfaz gráfica (PySide6) para configurar credenciales, la hoja de Google
  vinculada, parámetros de sincronización y ejecutar los pasos manualmente.
- CLI unificado, pensado para correr desde el Programador de tareas de
  Windows, cron o systemd.

## Requisitos

- Python 3.11+
- Un certificado digital habilitado en AFIP para WSCPE/WSLPG (o `homo` para
  homologación) y su clave privada.
- Un Service Account de Google Cloud con acceso de edición a la hoja de
  cálculo destino.
- Google Chrome/Chromium (lo instala Playwright) para el scraping de ARCA.

## Instalación (usuario final, Windows)

Si te pasaron el instalador (`AFIP-ARCA-Sync-Setup-<version>.exe`), no
necesitás Python ni ningún paso de línea de comandos:

1. Ejecutá el instalador y seguí el asistente (Siguiente > Siguiente >
   Instalar). No pide permisos de administrador.
2. Abrí "AFIP/ARCA Sync" desde el Menú Inicio o el acceso directo del
   Escritorio.
3. La primera vez que abre, la app descarga automáticamente el navegador
   que necesita para consultar ARCA (requiere internet, tarda unos
   minutos; solo pasa una vez).
4. Se abre un asistente para crear tu primer perfil (empresa): certificado
   y clave de AFIP, Service Account de Google y la hoja de cálculo destino.
   Si no tenés algún dato a mano, podés cancelarlo y completarlo después
   desde **Herramientas > Nuevo perfil (asistente)**.

## Instalación (desarrollo)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate

pip install -e ".[ui,dev]"
playwright install chromium
```

## Generar el instalador (para distribuir)

Requiere [Inno Setup](https://jrsoftware.org/isinfo.php) instalado (solo en
la PC donde se genera el instalador, no en la del usuario final).

```powershell
.\packaging\build.ps1
```

Esto instala las dependencias de build, corre PyInstaller (deja el build en
`dist/afip-arca-sync/`) y compila el instalador final con Inno Setup
(`dist_installer/AFIP-ARCA-Sync-Setup-<version>.exe`). Si Inno Setup no está
en el `PATH`, el script deja el build de PyInstaller listo y avisa cómo
compilar el instalador manualmente desde `packaging/inno/afip-arca-sync.iss`.

## Primer uso

1. Levantá la interfaz gráfica:

   ```bash
   afip-arca-sync ui
   ```

2. Creá un perfil (botón **Nuevo** en el panel de perfiles) y completá:
   - **Credenciales**: certificado/clave AFIP, service account de Google,
     ambiente (`prod`/`homo`).
   - **Google Sheets**: ID o link de la hoja, y el nombre real de cada tab
     (podés renombrarlos libremente, no hace falta que se llamen "CP"/"LPG").
   - **Parámetros de sincronización**: tipo de CPE, sucursal, márgenes de
     reproceso, días hacia atrás para LPG, y las variantes de razón social
     que tu empresa usa en el selector de representado de ARCA.
   - **Notificaciones**: webhook de Google Chat para alertas de fallos.
3. Guardá el perfil y probá **Verificar conexión** / **Inicializar
   estructura** en la pestaña de Google Sheets.
4. Desde la pestaña **Ejecutar** podés correr cada paso manualmente o
   "Ejecutar todo".

### Migrar una instalación anterior basada en `.env`

Si venís de una versión anterior (variables de entorno en `.env` +
`credentials/`), usá el botón **Importar desde .env** en el panel de
perfiles: crea un perfil nuevo apuntando a los mismos archivos, sin tener que
volver a cargar credenciales.

## Uso por línea de comandos

```bash
afip-arca-sync profile-list
afip-arca-sync check-credentials --profile mi-empresa
afip-arca-sync run-all --profile mi-empresa --headless
afip-arca-sync sync-cpe-auto --profile mi-empresa
afip-arca-sync sync-lpg-web-auto --profile mi-empresa --headless
```

Ver `afip-arca-sync --help` y `afip-arca-sync <comando> --help` para el resto
de los subcomandos (sincronización puntual por COE/CTG, diccionarios de
granos/localidades, padrón de CUIT, etc.).

## Ejecución programada

- **Windows**: Programador de tareas → acción `powershell.exe -ExecutionPolicy
  Bypass -File "<repo>\scripts\run_sync.ps1" -Profile "mi-empresa"`. Configurá
  un retraso de inicio de unos minutos tras el arranque del sistema.
- **Linux (cron)**: `scripts/run_sync.sh mi-empresa --headless`.
- **Linux (systemd)**: ver [`deploy/DEPLOY_LINUX_SERVER.md`](deploy/DEPLOY_LINUX_SERVER.md)
  para la guía completa de despliegue en un servidor remoto (incluye el caso
  de Playwright sin entorno gráfico).

## Estructura del proyecto

```
src/afip_arca_sync/
├── cli.py                 # CLI unificado (subcomandos)
├── common/                 # utilidades compartidas (normalización de texto)
├── config/                 # perfiles multi-empresa, rutas, defaults
├── afip/                   # WSAA (autenticación), WSCPE/WSLPG, padrón A13
├── cpe/                    # normalización y vista operativa de Cartas de Porte
├── lpg/                    # normalización, vista operativa y scraping LPG
├── sheets/                 # cliente de Google Sheets y motor de sincronización
└── orchestration/          # pasos de sync, orquestador, notificaciones, logging
ui/                          # interfaz gráfica PySide6
scripts/                     # wrappers para Task Scheduler / cron
deploy/                      # guía y unidades systemd para servidor Linux
tests/                       # unitarios + integración (sin red real)
```

## Dónde vive la configuración

Cada perfil (una empresa/CUIT) se guarda como un JSON en:

- Windows: `%APPDATA%\afip-arca-sync\profiles\<slug>.json`
- Linux: `~/.local/share/afip-arca-sync/profiles/<slug>.json`

Se puede sobreescribir con la variable de entorno `AFIP_ARCA_SYNC_HOME`
(útil en servidores, ver la guía de despliegue). Ver
[`profiles/example.profile.json`](profiles/example.profile.json) para el
esquema completo. Las credenciales (certificado, clave, service account) no
se copian a ningún lado: el perfil solo guarda la ruta donde vos las tengas.

## Tests

```bash
pytest
```

Los tests de integración mockean los Web Services de AFIP, Playwright y
Google Sheets (no hacen llamadas de red reales ni requieren credenciales).

## Seguridad

- Nunca se suben a este repositorio certificados, claves privadas, service
  accounts, perfiles reales, cookies de sesión ni logs (ver `.gitignore`).
- Los tokens de acceso (TA) de WSAA se cachean localmente con vencimiento y
  nunca se registran en los logs (se enmascaran en los mensajes SOAP).

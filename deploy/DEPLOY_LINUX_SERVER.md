# Despliegue en un servidor Linux

Esta guía asume una instancia Linux (Ubuntu/Debian) sin entorno gráfico,
para correr la sincronización de forma desatendida vía `systemd`. El uso
manual/interactivo (UI de configuración) sigue pensado para una PC local con
escritorio; en el servidor solo se ejecuta el CLI.

## 1. Advertencia importante sobre Playwright/LPG

El scraping de Liquidaciones Primarias de Granos usa Playwright contra el
portal ARCA, y el propio portal no siempre responde bien en modo `headless`
puro (así lo documenta el código: es una limitación observada del portal, no
de esta herramienta). En un servidor sin entorno gráfico hay dos caminos:

- **Recomendado**: correr con `Xvfb` (framebuffer virtual) y Chromium en modo
  *headed* (`--no-headless`) dentro de esa pantalla virtual. Es lo que se
  documenta abajo.
- **Alternativa**: si Xvfb da problemas, correr el paso `sync-lpg-web`/
  `sync-lpg-web-auto` desde una PC Windows/Linux con escritorio (o una VM con
  RDP/VNC) y dejar el resto de los pasos (CPE, padrón, lectores) en el
  servidor.

## 2. Preparar el servidor

```bash
sudo apt update
sudo apt install -y python3.11 python3.11-venv git openssl \
    libnss3 libatk-bridge2.0-0 libgtk-3-0 libasound2 xvfb

sudo useradd --system --create-home --shell /usr/sbin/nologin afip-arca-sync
sudo mkdir -p /opt/afip-arca-sync
sudo chown afip-arca-sync:afip-arca-sync /opt/afip-arca-sync
```

## 3. Clonar e instalar

```bash
sudo -u afip-arca-sync -H bash -c '
  cd /opt/afip-arca-sync
  git clone <URL-DE-TU-REPOSITORIO> .
  python3.11 -m venv .venv
  ./.venv/bin/pip install --upgrade pip
  ./.venv/bin/pip install -e .
  ./.venv/bin/playwright install --with-deps chromium
'
```

## 4. Configurar el directorio de datos y el perfil

El servidor no tiene interfaz gráfica, así que el perfil se crea a mano (o se
copia desde una PC donde ya se configuró con la UI) y se sube el certificado,
la clave privada y el service account de Google por `scp`/`rsync`.

```bash
sudo -u afip-arca-sync mkdir -p /opt/afip-arca-sync/data/profiles
sudo -u afip-arca-sync mkdir -p /opt/afip-arca-sync/credentials
```

Subí `afip_cert.crt`, `afip_private.key` y `google_service_account.json` a
`/opt/afip-arca-sync/credentials/` (permisos `600`, dueño `afip-arca-sync`).

Copiá el perfil JSON (por ejemplo generado en la UI de tu PC, en
`%APPDATA%\afip-arca-sync\profiles\<slug>.json` en Windows o
`~/.local/share/afip-arca-sync/profiles/<slug>.json` en Linux) hacia
`/opt/afip-arca-sync/data/profiles/<slug>.json`, ajustando las rutas de
`afip_cert_path`, `afip_key_path` y `google_service_account_path` para que
apunten a `/opt/afip-arca-sync/credentials/...`.

Verificá que quedó bien:

```bash
sudo -u afip-arca-sync AFIP_ARCA_SYNC_HOME=/opt/afip-arca-sync/data \
  /opt/afip-arca-sync/.venv/bin/python -m afip_arca_sync.cli profile-list

sudo -u afip-arca-sync AFIP_ARCA_SYNC_HOME=/opt/afip-arca-sync/data \
  /opt/afip-arca-sync/.venv/bin/python -m afip_arca_sync.cli check-credentials --profile <slug>
```

## 5. Instalar el timer de systemd

```bash
sudo cp deploy/afip-arca-sync@.service /etc/systemd/system/
sudo cp deploy/afip-arca-sync@.timer /etc/systemd/system/

sudo systemctl daemon-reload
sudo systemctl enable --now afip-arca-sync@<slug>.timer
sudo systemctl status afip-arca-sync@<slug>.timer
```

Para correr una sincronización manual inmediata (sin esperar al timer):

```bash
sudo systemctl start afip-arca-sync@<slug>.service
sudo journalctl -u afip-arca-sync@<slug>.service -f
```

## 6. Si necesitás Xvfb para el paso LPG Web

Si el servidor no tiene entorno gráfico y el login de ARCA falla en modo
headless, editá `afip-arca-sync@.service` para envolver el `ExecStart` con
`xvfb-run`:

```
ExecStart=/usr/bin/xvfb-run -a /opt/afip-arca-sync/.venv/bin/python -m afip_arca_sync.cli run-all --profile %i --no-headless
```

## 7. Logs y rotación

Los logs de la app quedan en
`/opt/afip-arca-sync/data/profile_data/<slug>/logs/afip_arca_sync.log`, con
rotación automática (5 archivos de 5 MB). Los logs de systemd/journal se
consultan con `journalctl -u afip-arca-sync@<slug>.service`.

## 8. Actualizar una version nueva

```bash
sudo -u afip-arca-sync -H bash -c '
  cd /opt/afip-arca-sync
  git pull
  ./.venv/bin/pip install -e .
'
sudo systemctl restart afip-arca-sync@<slug>.timer
```

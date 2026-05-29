# Macondo AFIP Sync

Automatizacion para consultar Web Services de AFIP/ARCA y sincronizar informacion de:

- Cartas de Porte
- Liquidaciones Primarias de Granos
- Liquidaciones Secundarias de Granos

Destino inicial: Google Sheets.

## Estructura del proyecto

- main.py: punto de entrada
- src/wsaa.py: autenticacion AFIP WSAA
- src/sheets.py: conexion con Google Sheets
- src/notifier.py: alertas por Google Chat / Gmail
- src/sync_cp.py: sincronizacion Cartas de Porte
- src/sync_lpg.py: sincronizacion LPG
- src/sync_lsg.py: sincronizacion LSG
- config/settings.py: carga de configuracion
- credentials/: certificados y credenciales
- cache/: ticket de acceso AFIP
- logs/: logs locales

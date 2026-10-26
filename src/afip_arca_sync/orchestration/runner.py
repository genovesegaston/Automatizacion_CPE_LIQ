"""Orquestador multiplataforma de la corrida completa de sincronizacion.

Reemplaza `scripts/run_cpe_sync.ps1` (Windows-only, con una ruta de usuario
hardcodeada y un bloque de pasos duplicado) por una version Python que
corre igual desde Task Scheduler (Windows), cron/systemd (Linux) o un boton
"Ejecutar todo" en la UI.

La logica de "no ejecutar recien reiniciado el equipo" del script original
no se replica aca: es responsabilidad del programador de tareas del sistema
operativo (delay de inicio en Task Scheduler, `OnBootSec=` en systemd) — ver
`deploy/DEPLOY_LINUX_SERVER.md`.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, List, Optional

from afip_arca_sync.config.profile import Profile
from afip_arca_sync.orchestration import cert_steps, cpe_steps, lpg_steps, padron_steps
from afip_arca_sync.orchestration.notifier import send_google_chat_alert

logger = logging.getLogger(__name__)


@dataclass
class StepResult:
    name: str
    ok: bool
    attempts: int
    error: str = ""


@dataclass
class RunSummary:
    steps: List[StepResult] = field(default_factory=list)
    skipped_outside_hours: bool = False

    @property
    def ok(self) -> bool:
        return not self.skipped_outside_hours and all(step.ok for step in self.steps)


def is_within_operating_hours(profile: Profile, now: Optional[datetime] = None) -> bool:
    now = now or datetime.now()
    start_hour = profile.operating_hours.get("start_hour", 0)
    end_hour = profile.operating_hours.get("end_hour", 23)
    return start_hour <= now.hour <= end_hour


def run_step(name: str, func: Callable[[], object], retries: int = 0, retry_delay_seconds: float = 60) -> StepResult:
    max_attempts = retries + 1
    last_error = ""

    for attempt in range(1, max_attempts + 1):
        logger.info("Iniciando paso: %s | Intento %s de %s", name, attempt, max_attempts)
        try:
            func()
            logger.info("Paso finalizado correctamente: %s", name)
            return StepResult(name=name, ok=True, attempts=attempt)
        except Exception as exc:  # noqa: BLE001 - se registra y se decide reintentar/abortar mas arriba
            last_error = str(exc)
            logger.exception("Error en paso: %s", name)

            if attempt < max_attempts:
                logger.info("Reintentando paso %s en %s segundos.", name, retry_delay_seconds)
                time.sleep(retry_delay_seconds)

    return StepResult(name=name, ok=False, attempts=max_attempts, error=last_error)


def run_all(profile: Profile, headless_lpg: bool = True, notify_on_failure: bool = True) -> RunSummary:
    """Corre la secuencia completa: CPE -> padron (desde CP) -> LPG web -> padron (desde LPG)
    -> LPG_LECTOR -> certificados -> padron (desde CERT) -> CERT_LECTOR -> TRAZABILIDAD.

    Se detiene en el primer paso que falla (igual que el `.ps1` original). Los
    pasos de certificados van al final para que una falla en ellos no frene
    la sincronizacion de Cartas de Porte y Liquidaciones.
    """

    if not is_within_operating_hours(profile):
        logger.info(
            "Fuera de la ventana operativa (%s-%s hs). Se omite la corrida.",
            profile.operating_hours.get("start_hour"), profile.operating_hours.get("end_hour"),
        )
        return RunSummary(skipped_outside_hours=True)

    sync_params = profile.sync_params

    steps = [
        (
            "SYNC_CPE_AUTO",
            lambda: cpe_steps.run_sync_cpe_auto(
                profile,
                tipo_cpe=sync_params.get("tipo_cpe"),
                sucursal=sync_params.get("sucursal"),
                margen_reproceso=sync_params.get("margen_reproceso"),
                active_states=sync_params.get("estados_activos"),
                max_rango_auto=sync_params.get("max_rango_auto"),
            ),
            0, 60,
        ),
        ("SYNC_PADRON_CUIT_FROM_CP", lambda: padron_steps.run_sync_padron_cuit_from_cp(profile), 0, 60),
        (
            "SYNC_LPG_WEB_AUTO",
            lambda: lpg_steps.run_sync_lpg_web_auto(
                profile, dias_atras=sync_params.get("dias_atras_lpg"), headless=headless_lpg,
            ),
            2, 90,
        ),
        ("SYNC_PADRON_CUIT_FROM_LPG", lambda: padron_steps.run_sync_padron_cuit_from_lpg(profile), 0, 60),
        ("UPDATE_LPG_LECTOR", lambda: lpg_steps.run_update_lpg_lector(profile), 0, 60),
        ("SYNC_CERT_AUTO", lambda: cert_steps.run_sync_cert_auto(profile), 2, 90),
        ("SYNC_PADRON_CUIT_FROM_CERT", lambda: padron_steps.run_sync_padron_cuit_from_cert(profile), 0, 60),
        ("UPDATE_CERT_LECTOR", lambda: cert_steps.run_update_cert_lector(profile), 0, 60),
        ("UPDATE_TRAZABILIDAD", lambda: cert_steps.run_update_trazabilidad(profile), 0, 60),
    ]

    summary = RunSummary()

    for name, func, retries, retry_delay in steps:
        result = run_step(name, func, retries=retries, retry_delay_seconds=retry_delay)
        summary.steps.append(result)

        if not result.ok:
            logger.error("Se detiene la corrida: fallo el paso %s", name)

            if notify_on_failure:
                message = (
                    f"Perfil: {profile.name}\n"
                    f"Hoja: {profile.sheet_target.upper()}\n"
                    f"Paso: {name}\n"
                    f"Intentos: {result.attempts}\n"
                    f"Error: {result.error}"
                )
                send_google_chat_alert(
                    webhook_url=profile.google_chat_webhook_url,
                    title="Alerta - Error de sincronizacion AFIP/ARCA",
                    message=message,
                )
            break

    return summary

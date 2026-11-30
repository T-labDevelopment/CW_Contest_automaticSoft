"""USB-direct CW pilot profile: no external KEY interface or analog AF.

The profile is a configuration guard, not proof of real radio connectivity or
an enabled auto-QSO implementation. CI-V CW 17h is a *text command*; the radio
makes keying timing. The selected model must have documented 17h support.
"""
from __future__ import annotations

from dataclasses import replace

from .icom_models import BY_NAME
from .desktop_data import DesktopSettings
from .core import LogValidationError


def usb_pilot_models() -> tuple[str, ...]:
    """List CI-V/USB Audio/CW-text compatible models (documentation, not tests)."""
    return tuple(model.name for model in BY_NAME.values() if
                 model.usb_civ and model.usb_audio and model.cw_message_17 is True)


def usb_pilot_settings(settings: DesktopSettings, *, model: str | None = None) -> DesktopSettings:
    """Select one cable/one USB CI-V COM and USB Audio. No RF transmission."""
    chosen = model or settings.radio_model
    if chosen not in usb_pilot_models():
        raise LogValidationError(
            f"{chosen}: USB CI-V・USB Audio・CI-V 17hの全対応を確認できません。"
        )
    return replace(settings,
                   radio_model=chosen, civ_transport="USB",
                   radio_state_source="CIV", audio_source="USB_AUDIO",
                   keying_source="CIV", keying_port="",
                   manual_frequency_mhz="", manual_cw_mode="CW")


def is_usb_pilot_settings(settings: DesktopSettings) -> bool:
    return (settings.radio_model in usb_pilot_models() and
            settings.civ_transport == "USB" and
            settings.radio_state_source == "CIV" and
            settings.audio_source == "USB_AUDIO" and
            settings.keying_source == "CIV" and
            not settings.keying_port.strip())

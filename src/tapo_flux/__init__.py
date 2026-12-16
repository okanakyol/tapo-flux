"""Local controls for a Tapo color bulb."""

import argparse
import asyncio
import os
from getpass import getpass
from ipaddress import IPv4Address

from tapo import ApiClient
from kasa.exceptions import UnsupportedEncryptionError
from kasa import Discover, KasaException, Module


async def control(device, args):
    await device.update()
    light = device.modules.get(Module.Light)
    temp = device.modules.get(Module.ColorTemperature)
    if light is None or temp is None:
        raise ValueError("Expected a bulb with adjustable white temperature.")

    match args.command:
        case "on":
            await device.turn_on()
        case "off":
            await device.turn_off()
        case "brightness":
            await light.set_brightness(args.percent)
        case "white":
            await light.set_color_temp(args.kelvin, brightness=args.percent)
        case "color":
            await light.set_hsv(args.hue, args.saturation, args.percent)

    if args.command != "status":
        await device.update()
    low, high = temp.valid_temperature_range
    mode = f"{light.color_temp} K" if light.color_temp else f"HSV {light.hsv}"
    print(f"{device.alias} ({device.model}) | {'on' if device.is_on else 'off'}"
          f" | {light.brightness}% | {mode} | white range {low}–{high} K")


async def control_tpap(args, email, password):
    bulb = await ApiClient(email, password).l535(str(args.host))
    match args.command:
        case "on":
            await bulb.on()
        case "off":
            await bulb.off()
        case "brightness":
            await bulb.set_brightness(args.percent)
        case "white":
            settings = bulb.set().color_temperature(args.kelvin)
            if args.percent is not None:
                settings = settings.brightness(args.percent)
            await settings.send(bulb)
        case "color":
            settings = bulb.set().hue_saturation(args.hue, args.saturation)
            await settings.brightness(args.percent).send(bulb)

    info = await bulb.get_device_info()
    mode = (f"{info.color_temp} K" if info.color_temp
            else f"hue {info.hue}°, saturation {info.saturation}%")
    print(f"{info.nickname} (TPAP) | {'on' if info.device_on else 'off'}"
          f" | {info.brightness}% | {mode} | SDK range 2500–6500 K")


async def run(args):
    if args.command in ("music", "movie", "party"):
        from .party import party
        if args.preview:
            return await party(args)
    email = os.getenv("TAPO_EMAIL") or input("Tapo account email: ").strip()
    password = os.getenv("TAPO_PASSWORD") or getpass("Tapo password: ")
    if args.command in ("music", "movie", "party"):
        bulb = await ApiClient(email, password).l535(str(args.host))
        return await party(args, bulb)
    try:
        device = await Discover.discover_single(
            str(args.host), username=email, password=password
        )
    except UnsupportedEncryptionError as exc:
        if exc.encryption_type != "TPAP":
            raise
        return await control_tpap(args, email, password)
    if device is None:
        raise ValueError("No response. Check the bulb IP and Wi-Fi connection.")
    try:
        await control(device, args)
    finally:
        await device.disconnect()


def bounded(low, high):
    def parse(value):
        number = int(value)
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"expected {low}–{high}")
        return number
    return parse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=IPv4Address, default=os.getenv("TAPO_HOST"),
                        help="Bulb IPv4 address (or set TAPO_HOST)")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "on", "off"):
        commands.add_parser(name)
    percent = bounded(1, 100)
    commands.add_parser("brightness").add_argument("percent", type=percent)
    white = commands.add_parser("white")
    white.add_argument("kelvin", type=int)
    white.add_argument("percent", nargs="?", type=percent)
    color = commands.add_parser("color")
    color.add_argument("hue", type=bounded(0, 360))
    color.add_argument("saturation", type=bounded(0, 100))
    color.add_argument("percent", type=percent)
    for name, description in [
        ("music", "Screen color with bass, midrange and treble effects"),
        ("movie", "Smooth screen-edge lighting without audio capture"),
        ("party", "Alias for music, or movie with --silent"),
    ]:
        mode = commands.add_parser(name, help=description)
        mode.set_defaults(silent=name == "movie")
        mode.add_argument("--preview", action="store_true", help="Show values without bulb access")
        if name == "party":
            mode.add_argument("--silent", action="store_true", help="Use movie mode")
    args = parser.parse_args()
    if not args.host and not getattr(args, "preview", False):
        parser.error("Provide --host before the command or set TAPO_HOST.")
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        return
    except (KasaException, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Bulb error: {exc or type(exc).__name__}\n")

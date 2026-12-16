"""Convert a local ScreenCaptureKit stream into ambient bulb settings."""
import asyncio
import colorsys
import os
from pathlib import Path
import subprocess
import sys


class MovieMixer:
    """Filter small color changes while following cuts within two samples."""
    def __init__(self):
        self.rgb = None
        self.level = None
        self.hue = 0

    def mix(self, r, g, b, luminance, *_):
        rgb = (r, g, b)
        target = 4 + 68*(luminance/255)**.78
        if self.rgb is not None:
            change = max(abs(x-y) for x, y in zip(rgb, self.rgb))
            alpha = .72 if change > 95 else .18
            rgb = tuple(y + alpha*(x-y) for x, y in zip(rgb, self.rgb))
            delta = target - self.level
            target = self.level + delta*(.5 if abs(delta) > 23 else .14)
        self.rgb, self.level = rgb, target
        hue, sat, value = colorsys.rgb_to_hsv(*rgb)
        if value > 16 and sat > .075:
            self.hue = round(359*hue)
        return self.hue, max(1, round(95*sat*min(1, value/35))), round(target)


class Mixer:
    def __init__(self):
        self.rgb = None
        self.level = None
        self.average = 0.02
        self.pulse = 0.0
        self.hold = 0

        self.mid = self.high = 0.0

    def mix(self, r, g, b, luminance, peak, mids=0, treble=0):
        self.mid += .22*(min(1, mids*12) - self.mid)
        self.high = max(self.high*.8, min(1, treble*28))
        rgb = (r, g, b)
        if self.rgb is not None:
            rgb = tuple(.16*x + .84*y for x, y in zip(rgb, self.rgb))
        self.rgb = rgb
        hue, sat, _ = colorsys.rgb_to_hsv(*rgb)
        # Compare each 25 ms peak with the recent background. Attack immediately
        # and hold through one command interval so short hits survive Wi-Fi waits.
        hit = min(1, max(0, (peak / max(.006, self.average) - 1.08) * 1.8))
        self.average += .055 * (peak - self.average)
        if hit > self.pulse:
            self.pulse, self.hold = hit, 4
        elif self.hold:
            self.hold -= 1
        else:
            self.pulse *= .78
            if self.pulse < .01:
                self.pulse = 0.0
        target = 10 + 56*(luminance/255)**.65
        if self.level is None:
            self.level = target
        self.level += .18*(target-self.level)
        brightness = min(100, round(self.level + 34*self.pulse + 7*self.high))
        return round(359*hue), max(1, min(100, round(110*sat + self.mid*22))), brightness


def helper():
    source = Path(__file__).with_name("Capture.swift")
    binary = Path(sys.prefix) / "bin/tapo-meter"
    if not binary.exists() or binary.stat().st_mtime < source.stat().st_mtime:
        subprocess.run(["swiftc", "-parse-as-library", "-O", str(source),
                        "-o", str(binary)], check=True)
    return str(binary)


async def restore(bulb, state):
    settings = bulb.set().brightness(state.brightness)
    if state.color_temp:
        settings = settings.color_temperature(state.color_temp)
    else:
        settings = settings.hue_saturation(state.hue or 0, max(1, state.saturation or 0))
    if not state.device_on:
        settings = settings.off()
    await settings.send(bulb)


async def read_latest(stream, queue, movie=False):
    mixer = MovieMixer() if movie else Mixer()
    # Drop stale frames when a Wi-Fi command takes longer than one sample.
    while True:
        line = await stream.readline()
        if queue.full():
            queue.get_nowait()
        if not line:
            queue.put_nowait(None)
            return
        values = list(map(float, line.split()))
        queue.put_nowait((*mixer.mix(*values), tuple(values[4:])))


async def party(args, bulb=None):
    command = [helper()]
    if args.silent:
        command.append("--silent")
    state = await bulb.get_device_info() if bulb else None
    env = {k: v for k, v in os.environ.items() if not k.startswith("TAPO_")}
    proc = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE,
                                                env=env, start_new_session=True)
    frames = asyncio.Queue(maxsize=1)
    reader = asyncio.create_task(read_latest(proc.stdout, frames, args.silent))
    last = None
    response_ms = 0
    clock = asyncio.get_running_loop().time
    mode = "Movie" if args.silent else "Music"
    print(f"{mode} • Main display • Ctrl+C to stop", flush=True)
    try:
        while True:
            frame = await asyncio.wait_for(frames.get(), 30)
            if frame is None:
                raise RuntimeError("Capture stopped. Check macOS Screen & System Audio Recording permissions.")
            h, s, v, bands = frame
            eq = ""
            if not args.silent:
                eq = " ".join(
                    name + " " + ("▮" * min(6, round(16*level**.5))).ljust(6, "·")
                    for name, level in zip(("Bass", "Mid", "High"), bands)
                )
            timing = f"  {response_ms:4.0f} ms" if bulb else ""
            print(f"\rH {h:3}°  S {s:3}%  B {v:3}%  {eq}{timing}",
                  end="", flush=True)
            if bulb is None:
                continue
            if last:
                dh = abs(h-last[0])
                stable_hue = min(dh, 360-dh) < 5 or max(s, last[1]) < 6
                if stable_hue and abs(s-last[1]) < 4 and abs(v-last[2]) < (2 if args.silent else 4):
                    continue
            settings = bulb.set().hue_saturation(h, s).brightness(v)
            if last is None:
                settings = settings.on()
            last = h, s, v
            started = clock()
            await settings.send(bulb)
            elapsed = clock() - started
            response_ms = 1000 * elapsed
            # Count network time toward the rate limit.
            await asyncio.sleep(max(0, .1 - elapsed))
    finally:
        print()
        if proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)
        await proc.wait()
        if last:
            await restore(bulb, state)

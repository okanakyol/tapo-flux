# Tapo Flux

Control one Tapo L535 over Wi-Fi without f.lux. Find the bulb's IP in
the Tapo app under Device Info and replace the example below.

```sh
uv sync
export TAPO_HOST=192.168.1.42
uv run tapo-flux status
```

Enter your Tapo email and password when prompted. For repeated commands,
you can set TAPO_EMAIL and TAPO_PASSWORD in the environment. Keep credentials
out of Git. For TPAP firmware the CLI automatically switches from python-kasa to
the tapo SDK. Leave Third-Party Compatibility unchanged.

```sh
uv run tapo-flux on
uv run tapo-flux brightness 60
uv run tapo-flux white 3000 40
uv run tapo-flux color 210 80 50
uv run tapo-flux off
```

White takes kelvin within the range printed by status and optional brightness
(1–100%). Color takes hue (0–360 degrees), saturation (0–100%) and brightness
(1–100%). Turn the bulb on before changing settings.

## Music and movie lighting on macOS

Run one command at a time. Add `--preview` to see live values without connecting
to the bulb. Press Ctrl+C to stop.

```sh
uv run tapo-flux music
uv run tapo-flux movie
```

**Music** follows the main display's colors. A 2048-point Fourier transform
analyzes system playback every 25 ms. Bass peaks pulse brightness, mids
boost saturation and treble adds a smaller brightness accent. The three
meters show the current band levels. On a static screen the base hue stays fixed.

**Movie** disables audio capture. Use full screen for best results.
The sampler detects paired black margins, favors edges of the active picture
and reduces the influence of bright subtitles. Small changes fade gradually
while large cuts get a faster response. One bulb blends the edges into one color.

The old commands `party` and `party --silent` map to music and movie respectively.
The final ms value shows the previous command round trip. Both modes send at
most ten commands per second. Firmware and Wi-Fi can add visible delay.

Allow your terminal or capture helper in System Settings → Privacy & Security
→ Screen & System Audio Recording and restart the terminal if prompted.
The Swift helper compiles on first use with Xcode Command Line Tools.
Capture is local and uses no microphone. Protected content may appear black
or silent. Both modes turn on the bulb and attempt to restore its static
color, brightness and power on Ctrl+C. Dynamic effects cannot be resumed.

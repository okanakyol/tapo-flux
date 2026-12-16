from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch
import asyncio

from tapo_flux.party import Mixer, MovieMixer, party


class PartyTests(IsolatedAsyncioTestCase):
    def test_mix(self):
        red = Mixer().mix(255, 0, 0, 80, 0)
        blue = Mixer().mix(0, 0, 255, 80, 0)
        self.assertEqual(red[:2], (0, 100))
        self.assertAlmostEqual(blue[0], 240, delta=1)
        self.assertGreater(Mixer().mix(255, 0, 0, 80, .3)[2], red[2])
        self.assertGreater(Mixer().mix(255, 0, 0, 200, 0)[2], red[2])

    @patch("tapo_flux.party.helper", return_value="mock")
    @patch("asyncio.create_subprocess_exec")
    async def test_stop(self, spawn, helper):
        proc = spawn.return_value
        proc.returncode = None
        proc.terminate = Mock()
        proc.stdout = asyncio.StreamReader()
        proc.stdout.feed_data(b"255 0 0 80 0 0 0\n")
        bulb = AsyncMock()
        bulb.get_device_info.return_value = Mock(device_on=False, brightness=38, color_temp=3200)
        settings = Mock(send=AsyncMock())
        for name in ("hue_saturation", "brightness", "on", "off", "color_temperature"):
            getattr(settings, name).return_value = settings
        bulb.set = Mock(return_value=settings)
        task = asyncio.create_task(party(Mock(silent=False), bulb))
        async with asyncio.timeout(2):
            while not settings.send.await_count:
                await asyncio.sleep(.01)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        proc.terminate.assert_called_once()
        settings.on.assert_called_once()
        settings.off.assert_called_once()
        settings.color_temperature.assert_called_once_with(3200)
        self.assertEqual(settings.send.await_count, 2)

    def test_short_hit_and_release(self):
        mixer = Mixer()
        def level(audio):
            return mixer.mix(255, 0, 0, 90, audio)[2]
        for _ in range(80):
            base = level(.04)
        hit = level(.12)
        self.assertGreaterEqual(hit - base, 30)
        for _ in range(4):
            self.assertEqual(level(.04), hit)
        for _ in range(20):
            tail = level(.04)
        self.assertEqual(tail, base)

    async def test_peak_survives_overwritten_frames(self):
        from tapo_flux.party import read_latest
        stream = asyncio.StreamReader()
        frames = asyncio.Queue(maxsize=1)
        stream.feed_data(b"255 0 0 0 0.2 0 0\n" + b"255 0 0 0 0 0 0\n"*3)
        reader = asyncio.create_task(read_latest(stream, frames))
        try:
            frame = await asyncio.wait_for(frames.get(), 1)
            self.assertEqual(frame[2:], (44, (0, 0, 0)))
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)

    def test_movie(self):
        m = MovieMixer()
        first = m.mix(255, 0, 0, 90)
        self.assertEqual(first, m.mix(255, 0, 0, 90, 1, 1, 1))
        self.assertEqual(first, m.mix(253, 0, 0, 92))
        self.assertAlmostEqual(m.mix(0, 0, 255, 90)[0], 240, delta=25)

    def test_music_bands(self):
        rgb = (150, 100, 100, 120)
        base = Mixer().mix(*rgb, 0, 0, 0)
        self.assertGreater(Mixer().mix(*rgb, 0, .2, 0)[1], base[1])
        self.assertGreater(Mixer().mix(*rgb, 0, 0, .1)[2], base[2])

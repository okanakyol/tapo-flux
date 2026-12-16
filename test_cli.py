import unittest
from unittest.mock import AsyncMock, Mock, patch

from tapo_flux import Module, main


class BulbTest(unittest.TestCase):
    @patch("os.environ", {"TAPO_EMAIL": "test", "TAPO_PASSWORD": "test"})
    @patch("tapo_flux.Discover.discover_single", new_callable=AsyncMock)
    def test_commands(self, discover):
        for command, method, values, kwargs in [
            ("status", None, (), {}),
            ("on", "turn_on", (), {}),
            ("off", "turn_off", (), {}),
            ("white 3000 40", "set_color_temp", (3000,), {"brightness": 40}),
            ("brightness 60", "set_brightness", (60,), {}),
            ("color 210 80 50", "set_hsv", (210, 80, 50), {}),
        ]:
            with self.subTest(command=command):
                bulb = discover.return_value = AsyncMock(alias="Desk", model="L535")
                light = AsyncMock(color_temp=3000, brightness=40)
                bulb.modules = {Module.Light: light, Module.ColorTemperature:
                                Mock(valid_temperature_range=(2500, 6500))}
                argv = ["tapo-flux", "--host", "192.0.2.1", *command.split()]
                with patch("sys.argv", argv):
                    main()
                bulb.disconnect.assert_awaited_once()
                if method:
                    target = bulb if command in ("on", "off") else light
                    getattr(target, method).assert_awaited_once_with(*values, **kwargs)
                else:
                    self.assertFalse(light.mock_calls)
                    bulb.turn_on.assert_not_awaited()
                    bulb.turn_off.assert_not_awaited()

    @patch("os.environ", {"TAPO_EMAIL": "test", "TAPO_PASSWORD": "test"})
    @patch("tapo_flux.ApiClient")
    @patch("tapo_flux.Discover.discover_single", new_callable=AsyncMock)
    def test_tpap(self, discover, client):
        from kasa.exceptions import UnsupportedEncryptionError
        discover.side_effect = UnsupportedEncryptionError(encryption_type="TPAP")
        bulb = AsyncMock()
        client.return_value.l535 = AsyncMock(return_value=bulb)
        bulb.get_device_info.return_value = Mock(nickname="Desk", device_on=True,
                                                 brightness=45, color_temp=3000)
        settings = Mock(send=AsyncMock())
        bulb.set = Mock(return_value=settings)
        settings.color_temperature.return_value = settings
        settings.brightness.return_value = settings
        argv = ["tapo-flux", "--host", "192.0.2.1"]
        with patch("sys.argv", argv + ["status"]):
            main()
        bulb.set.assert_not_called()
        bulb.get_device_info.assert_awaited_once()
        with patch("sys.argv", argv + ["white", "3000", "45"]):
            main()
        settings.color_temperature.assert_called_once_with(3000)
        settings.brightness.assert_called_once_with(45)
        settings.send.assert_awaited_once_with(bulb)

    @patch("tapo_flux.party.party", new_callable=AsyncMock)
    @patch.dict("os.environ", {}, clear=True)
    def test_preview_modes(self, party):
        for command, silent in [("movie", True), ("music", False),
                                ("party", False), ("party --silent", True)]:
            with patch("sys.argv", ["tapo-flux", *command.split(), "--preview"]):
                main()
            args, = party.await_args.args
            self.assertEqual(args.silent, silent)

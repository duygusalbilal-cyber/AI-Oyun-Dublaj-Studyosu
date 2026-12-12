import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import wave
from yama_engine import GamePatchEngine
from dublaj_engine import DublajEngine


class RegressionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.engine = GamePatchEngine(temp.name, lambda msg: None)
        self.path = self.root / "dialog.int"
        self.source = 'Name=  "Hello"\r\nOther="World"\n'
        self.path.write_bytes(self.source.encode())

    def test_cancel(self):
        checks = iter([False, True])
        self.assertEqual(self.engine.patch_unreal_int_file(self.path, str.upper, stop_flag=lambda: next(checks)), 0)
        self.assertEqual(self.path.read_bytes(), self.source.encode())

    def test_encodings_and_restore(self):
        for enc in ("utf-8", "utf-8-sig", "utf-16", "utf-16-be"):
            prefix = b"\xfe\xff" if enc == "utf-16-be" else b""
            path = self.root / (enc + ".int")
            original = prefix + self.source.encode(enc)
            path.write_bytes(original)
            self.engine.patch_unreal_int_file(path, lambda _: "Çığ", False)
            expected = self.source.replace("Hello", "Çığ").replace("World", "Çığ")
            self.assertEqual(path.read_bytes(), prefix + expected.encode(enc))
            self.engine.restore_all_backups()
            self.assertEqual(path.read_bytes(), original)

    def test_binary(self):
        for ext in (".txt", ".locres"):
            path = self.path.with_suffix(ext)
            raw = b'\0Name="Hello"'
            path.write_bytes(raw)
            self.engine.patch_unreal_int_file(path, str.upper)
            self.assertEqual(raw, path.read_bytes())
        self.assertNotIn(path, self.engine.scan_game_files()["unreal_texts"])

    def test_failed_audio(self):
        engine = DublajEngine("offline", "", print)
        audio = self.root / "örnek.wav"
        with wave.open(str(audio), "wb") as out:
            out.setparams((1, 2, 16000, 0, "NONE", ""))
            out.writeframes(bytes(32000))
        raw = audio.read_bytes()
        engine.analyze_and_translate_audio = lambda *_: ("E", "deneme")
        def fail(text, gender, duration, output):
            self.assertAlmostEqual(duration, 1.0)
            output.write_bytes(b"partial")
            return False
        engine.generate_dubbed_audio = fail
        with self.assertRaises(RuntimeError):
            engine.process_loose_audio_file(audio, self.engine.backup_file)
        self.assertEqual(audio.read_bytes(), raw)

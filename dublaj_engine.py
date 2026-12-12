from yama_engine import atomic_write
import os
import re
import sys
import json
import asyncio
import struct
import tempfile
import subprocess
from pathlib import Path
from typing import Callable, Tuple, Optional

import edge_tts
import imageio_ffmpeg
from google import genai
from google.genai import types


def get_binary_path(binary_name: str) -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        bundled = Path(sys._MEIPASS) / binary_name
        if bundled.exists():
            return str(bundled)

    if binary_name.startswith("ffmpeg"):
        return imageio_ffmpeg.get_ffmpeg_exe()

    return binary_name


class DublajEngine:
    def __init__(
        self,
        mode: str,
        api_key: str,
        log_callback: Callable[[str], None],
    ):
        self.mode = mode
        self.api_key = api_key.strip()
        self.log = log_callback
        self.ffmpeg_exe = get_binary_path("ffmpeg.exe")
        self.vgmstream_exe = get_binary_path("vgmstream-cli.exe")

        self.gemini_client = None
        if self.mode == "gemini" and self.api_key:
            self.gemini_client = genai.Client(api_key=self.api_key)

        self._whisper_model = None
        self._argos_installed = False

    def _init_offline_models(self, audio=True):
        if audio and self._whisper_model is None:
            self.log("[OFFLINE] Whisper ses tanıma modeli yükleniyor (base)...")
            import whisper
            self._whisper_model = whisper.load_model("base")

        if not self._argos_installed:
            self.log("[OFFLINE] ArgosTranslate EN -> TR dil paketi kontrol ediliyor...")
            import argostranslate.package
            import argostranslate.translate

            installed_langs = argostranslate.translate.get_installed_languages()
            has_en = any(l.code == "en" for l in installed_langs)
            has_tr = any(l.code == "tr" for l in installed_langs)
            if not (has_en and has_tr):
                argostranslate.package.update_package_index()
                available = argostranslate.package.get_available_packages()
                pkg = next(
                    (p for p in available if p.from_code == "en" and p.to_code == "tr"),
                    None,
                )
                if pkg:
                    argostranslate.package.install_from_path(pkg.download())
            self._argos_installed = True

    def get_audio_duration(self, wav_path: Path) -> float:
        cmd = [self.ffmpeg_exe, "-i", str(wav_path)]
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=0x08000000)
        match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", proc.stderr)
        if match:
            h, m, s = float(match.group(1)), float(match.group(2)), float(match.group(3))
            return h * 3600 + m * 60 + s
        raise ValueError("Ses süresi okunamadı")

    def convert_to_standard_wav(self, input_audio: Path, out_wav: Path) -> bool:
        if input_audio.suffix.lower() == ".wem" and os.path.exists(self.vgmstream_exe):
            res = subprocess.run(
                [self.vgmstream_exe, "-o", str(out_wav), str(input_audio)],
                capture_output=True,
                creationflags=0x08000000,
            )
            if res.returncode == 0 and out_wav.exists():
                return True

        res = subprocess.run(
            [
                self.ffmpeg_exe, "-y", "-i", str(input_audio),
                "-ar", "22050", "-ac", "1", "-c:a", "pcm_s16le", str(out_wav),
            ],
            capture_output=True,
            creationflags=0x08000000,
        )
        return res.returncode == 0 and out_wav.exists()

    def translate_text_only(self, text: str) -> str:
        if self.mode == "gemini" and self.gemini_client:
            prompt = (
                "Sen profesyonel bir Türk oyun yerelleştirme uzmanısın. "
                "Aşağıdaki oyun metnini doğal, akıcı ve oyunun atmosferine uygun Türkçeye çevir. "
                "Sadece çeviriyi döndür, açıklama ekleme:\n\n"
                f"{text}"
            )
            resp = self.gemini_client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
            )
            return (resp.text or text).strip()
        else:
            self._init_offline_models(audio=False)
            import argostranslate.translate
            return argostranslate.translate.translate(text, "en", "tr")

    def analyze_and_translate_audio(self, wav_path: Path, duration: float) -> Tuple[str, str]:
        if self.mode == "gemini":
            if not self.gemini_client:
                raise ValueError("Gemini API Anahtarı girilmemiş!")

            audio_bytes = wav_path.read_bytes()
            prompt = (
                f"Bu oyun ses kaydını dikkatlice dinle (Süre: {duration:.2f} saniye). "
                "1) Konuşan karakterin ses tonundan cinsiyetini tespit et: Kadın ise 'K', Erkek ise 'E'. "
                "2) İngilizce konuşmayı anla ve orijinal konuşma süresine tam sığacak kısalıkta, "
                "doğal sokak diliyle (oyun dublajına uygun) Türkçeye çevir. "
                "Yanıtını SADECE geçerli JSON formatında ver: "
                '{"gender": "K" veya "E", "tr_text": "Türkçe dublaj metni"}'
            )

            response = self.gemini_client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=[
                    types.Part.from_bytes(data=audio_bytes, mime_type="audio/wav"),
                    prompt,
                ],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.4,
                ),
            )
            data = json.loads(response.text)
            gender = "K" if str(data.get("gender", "E")).upper().startswith("K") else "E"
            tr_text = str(data.get("tr_text", "")).strip()
            return gender, tr_text

        else:
            self._init_offline_models()
            import argostranslate.translate

            result = self._whisper_model.transcribe(str(wav_path), fp16=False)
            en_text = result.get("text", "").strip()
            if not en_text:
                return "E", ""
            tr_text = argostranslate.translate.translate(en_text, "en", "tr")
            return "E", tr_text.strip()

    async def _synthesize_edge_tts(self, text: str, gender: str, out_mp3: Path):
        voice = "tr-TR-EmelNeural" if gender == "K" else "tr-TR-AhmetNeural"
        communicate = edge_tts.Communicate(text, voice)
        await communicate.save(str(out_mp3))

    def generate_dubbed_audio(
        self,
        text: str,
        gender: str,
        target_duration: float,
        final_output_path: Path,
    ) -> bool:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            raw_mp3 = tmp / "tts_raw.mp3"
            raw_wav = tmp / "tts_raw.wav"

            asyncio.run(self._synthesize_edge_tts(text, gender, raw_mp3))

            subprocess.run(
                [self.ffmpeg_exe, "-y", "-i", str(raw_mp3), str(raw_wav)],
                capture_output=True,
                creationflags=0x08000000,
            )
            tts_dur = self.get_audio_duration(raw_wav)

            tempo = 1.0
            if target_duration > 0.3 and tts_dur > 0.3:
                ratio = tts_dur / target_duration
                if ratio > 1.05:
                    tempo = min(ratio, 1.85)
                elif ratio < 0.85:
                    tempo = max(ratio, 0.75)

            ext = final_output_path.suffix.lower()
            codec_args = (
                ["-c:a", "libvorbis", "-q:a", "5"]
                if ext == ".ogg"
                else ["-c:a", "pcm_s16le", "-ar", "44100"]
            )

            cmd = [
                self.ffmpeg_exe, "-y", "-i", str(raw_wav),
                "-filter:a", f"atempo={tempo:.3f}",
                *codec_args,
                str(final_output_path),
            ]
            res = subprocess.run(cmd, capture_output=True, creationflags=0x08000000)
            return res.returncode == 0

    def process_loose_audio_file(self, audio_path: Path, backup_fn: Callable[[Path], Path]) -> bool:
        backup_fn(audio_path)
        with tempfile.TemporaryDirectory() as tmpdir:
            analysis_wav = Path(tmpdir) / "analyze.wav"
            if not self.convert_to_standard_wav(audio_path, analysis_wav):
                self.log(f"[ATLANDI] Ses çözümlenemedi: {audio_path.name}")
                return False

            duration = self.get_audio_duration(analysis_wav)
            if duration < 0.4:
                return False

            gender, tr_text = self.analyze_and_translate_audio(analysis_wav, duration)
            if not tr_text:
                return False

            self.log(f"[DUBLAJ] ({gender}) [{audio_path.name}] -> \"{tr_text}\"")
            output = Path(tmpdir) / ("dub" + audio_path.suffix)
            if not self.generate_dubbed_audio(tr_text, gender, duration, output):
                raise RuntimeError("Ses kodlanamadı")
            atomic_write(audio_path, output.read_bytes())
            return True

    def repack_wwise_bank_safe(self, bank_path: Path, backup_fn: Callable[[Path], Path]) -> int:
        backup_fn(bank_path)
        data = bytearray(bank_path.read_bytes())
        offset = 0
        dubbed_clips = 0

        while True:
            riff_idx = data.find(b"RIFF", offset)
            if riff_idx == -1 or riff_idx + 12 > len(data):
                break

            chunk_size = struct.unpack_from("<I", data, riff_idx + 4)[0]
            wave_tag = data[riff_idx + 8: riff_idx + 12]
            total_size = chunk_size + 8

            if wave_tag == b"WAVE" and riff_idx + total_size <= len(data) and total_size > 2048:
                orig_blob = bytes(data[riff_idx: riff_idx + total_size])
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp = Path(tmpdir)
                    wem_in = tmp / "embedded.wem"
                    wav_norm = tmp / "norm.wav"
                    wav_dub = tmp / "dub.wav"
                    wem_in.write_bytes(orig_blob)

                    if self.convert_to_standard_wav(wem_in, wav_norm):
                        dur = self.get_audio_duration(wav_norm)
                        if dur >= 0.5:
                            gender, tr_text = self.analyze_and_translate_audio(wav_norm, dur)
                            if tr_text and self.generate_dubbed_audio(tr_text, gender, dur, wav_dub):
                                new_blob = wav_dub.read_bytes()
                                if len(new_blob) <= total_size:
                                    padded = new_blob + (b"\x00" * (total_size - len(new_blob)))
                                    data[riff_idx: riff_idx + total_size] = padded
                                    dubbed_clips += 1
                                    self.log(f"[WWISE] ({gender}) {bank_path.name} @0x{riff_idx:X} -> \"{tr_text}\"")

            offset = riff_idx + max(total_size, 4)

        if dubbed_clips > 0:
            atomic_write(bank_path, data)
        return dubbed_clips

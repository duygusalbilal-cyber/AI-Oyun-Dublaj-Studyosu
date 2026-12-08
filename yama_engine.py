import os
import re
import shutil
import json
from pathlib import Path
from typing import Callable, List, Dict, Optional

try:
    import UnityPy
except ImportError:
    UnityPy = None

TR_CHAR_MAP = str.maketrans({
    "ş": "s", "Ş": "S",
    "ğ": "g", "Ğ": "G",
    "ı": "i", "İ": "I",
    "ç": "c", "Ç": "C",
    "ö": "o", "Ö": "O",
    "ü": "u", "Ü": "U",
})


def fix_turkish_font(text: str, enabled: bool = True) -> str:
    if not enabled:
        return text
    return text.translate(TR_CHAR_MAP)


def _win_long_path(path: Path) -> str:
    resolved = str(path.resolve())
    if os.name == "nt" and not resolved.startswith("\\\\?\\"):
        return "\\\\?\\" + resolved
    return resolved


class GamePatchEngine:
    def __init__(self, game_dir: str, log_callback: Callable[[str], None]):
        self.game_dir = Path(game_dir)
        self.backup_dir = self.game_dir / "AI_Yama_Backup"
        self.log = log_callback

    def scan_game_files(self) -> Dict[str, List[Path]]:
        found = {
            "unity_bundles": [],
            "unreal_texts": [],
            "rpkg_archives": [],
            "wwise_banks": [],
            "loose_audio": [],
        }
        if not self.game_dir.exists():
            return found

        ignored_dirs = {"$recycle.bin", "system volume information", "ai_yama_backup"}
        for root, dirs, files in os.walk(self.game_dir):
            dirs[:] = [d for d in dirs if d.lower() not in ignored_dirs]
            if any(part.lower() in ignored_dirs for part in Path(root).parts):
                continue
            if "AI_Yama_Backup" in root:
                continue

            for file in files:
                full_path = Path(root) / file
                ext = full_path.suffix.lower()

                if ext in (".bundle", ".assets") or file.startswith("resources.assets"):
                    found["unity_bundles"].append(full_path)
                elif ext in (".int", ".ini", ".locres", ".txt"):
                    if file.lower() not in ("steam_api.txt", "installscript.vdf"):
                        found["unreal_texts"].append(full_path)
                elif ext == ".rpkg":
                    found["rpkg_archives"].append(full_path)
                elif ext in (".bnk", ".pck"):
                    found["wwise_banks"].append(full_path)
                elif ext in (".wav", ".ogg"):
                    found["loose_audio"].append(full_path)

        return found

    def detect_engine_summary(self, scanned: Dict[str, List[Path]]) -> str:
        tags = []
        if scanned["unity_bundles"]:
            tags.append(f"Unity ({len(scanned['unity_bundles'])} paket)")
        if scanned["unreal_texts"]:
            tags.append(f"Metin/Yerelleştirme ({len(scanned['unreal_texts'])} dosya)")
        if scanned["rpkg_archives"]:
            tags.append(f"RPKG Arşiv ({len(scanned['rpkg_archives'])} paket)")
        if scanned["wwise_banks"]:
            tags.append(f"Wwise Audio ({len(scanned['wwise_banks'])} banka)")
        if scanned["loose_audio"]:
            tags.append(f"Açık Ses ({len(scanned['loose_audio'])} dosya)")
        return " | ".join(tags) if tags else "Desteklenen motor dosyası bulunamadı"

    def backup_file(self, file_path: Path) -> Path:
        rel_path = file_path.relative_to(self.game_dir)
        dest_path = self.backup_dir / rel_path
        src_long = _win_long_path(file_path)
        dst_long = _win_long_path(dest_path)
        dst_parent_long = _win_long_path(dest_path.parent)
        if not os.path.exists(dst_long):
            os.makedirs(dst_parent_long, exist_ok=True)
            shutil.copy2(src_long, dst_long)
        return dest_path

    def restore_all_backups(self) -> int:
        if not self.backup_dir.exists():
            self.log("[UYARI] Geri yüklenecek yedek klasörü bulunamadı.")
            return 0

        restored_count = 0
        for root, _, files in os.walk(self.backup_dir):
            for file in files:
                backup_file = Path(root) / file
                rel_path = backup_file.relative_to(self.backup_dir)
                target_file = self.game_dir / rel_path
                os.makedirs(_win_long_path(target_file.parent), exist_ok=True)
                shutil.copy2(_win_long_path(backup_file), _win_long_path(target_file))
                restored_count += 1

        self.log(f"[GERİ YÜKLEME] Toplam {restored_count} orijinal dosya geri yüklendi.")
        return restored_count

    def inspect_rpkg_archive(self, rpkg_path: Path) -> int:
        self.backup_file(rpkg_path)
        size_mb = rpkg_path.stat().st_size / (1024 * 1024)
        self.log(
            f"[RPKG] {rpkg_path.name} ({size_mb:.1f} MB) yedeklendi. "
            "Sıkıştırılmış RPKG paketleri doğrudan yeniden paketlenmedi; orijinal dosya korundu."
        )
        return 0

    def patch_unreal_int_file(
        self,
        file_path: Path,
        translate_fn: Callable[[str], str],
        font_fix: bool = True,
        stop_flag: Optional[Callable[[], bool]] = None,
    ) -> int:
        self.backup_file(file_path)
        encodings = ["utf-16", "utf-8-sig", "utf-8", "cp1252"]
        content = None
        used_enc = "utf-8"

        for enc in encodings:
            try:
                content = file_path.read_text(encoding=enc)
                used_enc = enc
                break
            except Exception:
                continue

        if content is None:
            self.log(f"[HATA] Dosya okunamadı: {file_path.name}")
            return 0

        lines = content.splitlines()
        new_lines = []
        translated_count = 0
        kv_pattern = re.compile(r'^([^=\r\n]+)=\s*"(.*)"\s*$')

        for line in lines:
            if stop_flag and stop_flag():
                break

            match = kv_pattern.match(line)
            if match and len(match.group(2).strip()) > 1:
                key, val = match.group(1), match.group(2)
                if re.search(r"[A-Za-z]{2,}", val):
                    tr_val = translate_fn(val)
                    tr_val = fix_turkish_font(tr_val, font_fix).replace('"', "'")
                    new_lines.append(f'{key}="{tr_val}"')
                    translated_count += 1
                    self.log(f"[METİN] {val[:35]}... -> {tr_val[:35]}...")
                    continue
            new_lines.append(line)

        file_path.write_text("\n".join(new_lines), encoding=used_enc)
        return translated_count

    def patch_unity_bundle(
        self,
        bundle_path: Path,
        translate_fn: Callable[[str], str],
        font_fix: bool = True,
        stop_flag: Optional[Callable[[], bool]] = None,
    ) -> int:
        if UnityPy is None:
            self.log("[HATA] UnityPy yüklü değil, Unity paketleri atlandı.")
            return 0

        self.backup_file(bundle_path)
        env = UnityPy.load(str(bundle_path))
        modified = 0

        for obj in env.objects:
            if stop_flag and stop_flag():
                break
            if obj.type.name == "TextAsset":
                data = obj.read()
                try:
                    raw_text = bytes(data.m_Script).decode("utf-8")
                except Exception:
                    continue

                stripped = raw_text.strip()
                if stripped.startswith("{") and stripped.endswith("}"):
                    try:
                        parsed = json.loads(raw_text)
                        changed = False
                        for k, v in parsed.items():
                            if isinstance(v, str) and re.search(r"[A-Za-z]{2,}", v):
                                tr_v = fix_turkish_font(translate_fn(v), font_fix)
                                parsed[k] = tr_v
                                changed = True
                                modified += 1
                                self.log(f"[UNITY] {k}: {tr_v[:40]}")
                        if changed:
                            data.m_Script = json.dumps(parsed, ensure_ascii=False, indent=2).encode("utf-8")
                            data.save()
                    except Exception:
                        pass
                elif len(stripped) > 1 and re.search(r"[A-Za-z]{2,}", raw_text):
                    lines = raw_text.splitlines()
                    new_lines = []
                    changed = False
                    for line in lines:
                        if stop_flag and stop_flag():
                            break
                        if len(line.strip()) > 1 and re.search(r"[A-Za-z]{2,}", line):
                            tr_line = fix_turkish_font(translate_fn(line), font_fix)
                            new_lines.append(tr_line)
                            changed = True
                            modified += 1
                            self.log(f"[UNITY-TXT] {tr_line[:40]}")
                        else:
                            new_lines.append(line)
                    if changed:
                        data.m_Script = "\n".join(new_lines).encode("utf-8")
                        data.save()

        if modified > 0:
            with open(bundle_path, "wb") as f:
                f.write(env.file.save())
        return modified

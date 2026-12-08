import time
import threading
import queue
from pathlib import Path
from tkinter import filedialog, messagebox
import customtkinter as ctk

from yama_engine import GamePatchEngine
from dublaj_engine import DublajEngine

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class AIDublajStudioApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("AI Oyun Türkçe Yama & Dublaj Stüdyosu v1.0")
        self.geometry("1040x740")
        self.minsize(920, 660)

        self.game_dir_var = ctk.StringVar(value="")
        self.engine_status_var = ctk.StringVar(value="Henüz oyun klasörü seçilmedi.")
        self.mode_var = ctk.StringVar(value="gemini")
        self.api_key_var = ctk.StringVar(value="")
        self.font_fix_var = ctk.BooleanVar(value=True)
        self.do_dubbing_var = ctk.BooleanVar(value=True)
        self.do_subtitles_var = ctk.BooleanVar(value=True)
        self.eta_var = ctk.StringVar(value="Tahmini Kalan Süre: --:--")

        self.scanned_files = {}
        self.log_queue = queue.Queue()
        self.is_running = False
        self.stop_requested = False

        self._build_ui()
        self.after(100, self._poll_log_queue)

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        header = ctk.CTkFrame(self, fg_color="#161922", corner_radius=12)
        header.grid(row=0, column=0, padx=16, pady=(16, 8), sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="🎙️ AI OYUN TÜRKÇE YAMA & DUBLAJ STÜDYOSU",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color="#38BDF8",
        ).grid(row=0, column=0, padx=18, pady=(12, 2), sticky="w")

        ctk.CTkLabel(
            header,
            text="Unity • Unreal Engine • Wwise Audio | Gemini 3.5 Flash-Lite & Edge-TTS Neural Stüdyo",
            font=ctk.CTkFont(size=12),
            text_color="#94A3B8",
        ).grid(row=1, column=0, padx=18, pady=(0, 12), sticky="w")

        folder_frame = ctk.CTkFrame(self, fg_color="#1E222D", corner_radius=12)
        folder_frame.grid(row=1, column=0, padx=16, pady=6, sticky="ew")
        folder_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            folder_frame, text="Oyun Klasörü:", font=ctk.CTkFont(weight="bold")
        ).grid(row=0, column=0, padx=14, pady=12, sticky="w")

        self.entry_folder = ctk.CTkEntry(
            folder_frame,
            textvariable=self.game_dir_var,
            placeholder_text="Örn: C:\\Program Files (x86)\\Steam\\steamapps\\common\\OyunAdi",
            height=36,
        )
        self.entry_folder.grid(row=0, column=1, padx=8, pady=12, sticky="ew")

        ctk.CTkButton(
            folder_frame,
            text="📂 Klasör Seç & Tara",
            width=150,
            height=36,
            command=self._select_game_folder,
        ).grid(row=0, column=2, padx=(4, 8), pady=12)

        ctk.CTkButton(
            folder_frame,
            text="⏪ Orijinale Dön (Yedek)",
            width=170,
            height=36,
            fg_color="#B45309",
            hover_color="#92400E",
            command=self._restore_backup,
        ).grid(row=0, column=3, padx=(4, 14), pady=12)

        ctk.CTkLabel(
            folder_frame,
            textvariable=self.engine_status_var,
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#34D399",
        ).grid(row=1, column=0, columnspan=4, padx=14, pady=(0, 10), sticky="w")

        settings_frame = ctk.CTkFrame(self, fg_color="#1E222D", corner_radius=12)
        settings_frame.grid(row=2, column=0, padx=16, pady=6, sticky="ew")
        settings_frame.grid_columnconfigure(1, weight=1)

        mode_box = ctk.CTkFrame(settings_frame, fg_color="#151821", corner_radius=10)
        mode_box.grid(row=0, column=0, padx=12, pady=12, sticky="nsew")

        ctk.CTkLabel(
            mode_box, text="Yapay Zeka Motoru", font=ctk.CTkFont(size=13, weight="bold")
        ).pack(anchor="w", padx=12, pady=(10, 6))

        ctk.CTkRadioButton(
            mode_box,
            text="Gemini 3.5 Flash-Lite (Önerilen • Cinsiyet & Süre Uyumu)",
            variable=self.mode_var,
            value="gemini",
            command=self._toggle_api_entry,
        ).pack(anchor="w", padx=12, pady=4)

        ctk.CTkRadioButton(
            mode_box,
            text="Ücretsiz Çevrimdışı Mod (Whisper + ArgosTranslate)",
            variable=self.mode_var,
            value="offline",
            command=self._toggle_api_entry,
        ).pack(anchor="w", padx=12, pady=(4, 12))

        right_box = ctk.CTkFrame(settings_frame, fg_color="#151821", corner_radius=10)
        right_box.grid(row=0, column=1, padx=(0, 12), pady=12, sticky="nsew")
        right_box.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(right_box, text="GEMINI_API_KEY:").grid(
            row=0, column=0, padx=12, pady=(12, 6), sticky="w"
        )
        self.entry_api = ctk.CTkEntry(
            right_box,
            textvariable=self.api_key_var,
            placeholder_text="AIzaSy... (Gemini modu için API anahtarınızı yapıştırın)",
            show="*",
            height=32,
        )
        self.entry_api.grid(row=0, column=1, padx=(0, 12), pady=(12, 6), sticky="ew")

        chk_row = ctk.CTkFrame(right_box, fg_color="transparent")
        chk_row.grid(row=1, column=0, columnspan=2, padx=12, pady=(6, 12), sticky="ew")

        ctk.CTkCheckBox(
            chk_row, text="Türkçe Seslendirme (Dublaj)", variable=self.do_dubbing_var
        ).pack(side="left", padx=(0, 16))

        ctk.CTkCheckBox(
            chk_row, text="Altyazı & Menü Yaması", variable=self.do_subtitles_var
        ).pack(side="left", padx=(0, 16))

        ctk.CTkCheckBox(
            chk_row,
            text="Font Düzeltici (ş→s, ğ→g, ı→i)",
            variable=self.font_fix_var,
        ).pack(side="left")

        log_frame = ctk.CTkFrame(self, fg_color="#1E222D", corner_radius=12)
        log_frame.grid(row=3, column=0, padx=16, pady=6, sticky="nsew")
        log_frame.grid_columnconfigure(0, weight=1)
        log_frame.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            log_frame,
            text="Canlı Stüdyo İşlem Günlüğü (K = Kadın / E = Erkek)",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#CBD5E1",
        ).grid(row=0, column=0, padx=14, pady=(10, 4), sticky="w")

        self.textbox_log = ctk.CTkTextbox(
            log_frame,
            fg_color="#0F1117",
            text_color="#E2E8F0",
            font=ctk.CTkFont(family="Consolas", size=12),
            corner_radius=8,
        )
        self.textbox_log.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")
        self.textbox_log.configure(state="disabled")

        footer = ctk.CTkFrame(self, fg_color="#161922", corner_radius=12)
        footer.grid(row=4, column=0, padx=16, pady=(6, 16), sticky="ew")
        footer.grid_columnconfigure(0, weight=1)

        self.progress_bar = ctk.CTkProgressBar(footer, height=14)
        self.progress_bar.grid(row=0, column=0, padx=16, pady=(14, 4), sticky="ew")
        self.progress_bar.set(0)

        self.lbl_eta = ctk.CTkLabel(
            footer, textvariable=self.eta_var, font=ctk.CTkFont(size=12), text_color="#94A3B8"
        )
        self.lbl_eta.grid(row=1, column=0, padx=16, pady=(0, 10), sticky="w")

        self.btn_start = ctk.CTkButton(
            footer,
            text="🚀 TÜRKÇE YAMA & DUBLAJI BAŞLAT",
            width=260,
            height=42,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color="#059669",
            hover_color="#047857",
            command=self._start_pipeline,
        )
        self.btn_start.grid(row=0, column=1, rowspan=2, padx=(8, 8), pady=12)

        self.btn_stop = ctk.CTkButton(
            footer,
            text="⏹ Durdur",
            width=100,
            height=42,
            fg_color="#DC2626",
            hover_color="#B91C1C",
            state="disabled",
            command=self._request_stop,
        )
        self.btn_stop.grid(row=0, column=2, rowspan=2, padx=(0, 16), pady=12)

    def _toggle_api_entry(self):
        if self.mode_var.get() == "gemini":
            self.entry_api.configure(state="normal")
        else:
            self.entry_api.configure(state="disabled")

    def enqueue_log(self, msg: str):
        self.log_queue.put(msg)

    def _poll_log_queue(self):
        while not self.log_queue.empty():
            msg = self.log_queue.get_nowait()
            self.textbox_log.configure(state="normal")
            self.textbox_log.insert("end", msg + "\n")
            self.textbox_log.see("end")
            self.textbox_log.configure(state="disabled")
        self.after(100, self._poll_log_queue)

    def _select_game_folder(self):
        selected = filedialog.askdirectory(title="Oyun Ana Klasörünü Seçin")
        if not selected:
            return

        self.game_dir_var.set(selected)
        patcher = GamePatchEngine(selected, self.enqueue_log)
        self.scanned_files = patcher.scan_game_files()
        summary = patcher.detect_engine_summary(self.scanned_files)
        self.engine_status_var.set(f"Tespit Edilen Yapı: {summary}")
        self.enqueue_log(f"[TARAMA] Klasör seçildi: {selected}")
        self.enqueue_log(f"[MOTOR] {summary}")

    def _restore_backup(self):
        game_dir = self.game_dir_var.get().strip()
        if not game_dir:
            messagebox.showwarning("Uyarı", "Lütfen önce oyun klasörünü seçin.")
            return

        if messagebox.askyesno("Onay", "Tüm yedeklenmiş orijinal İngilizce dosyalar geri yüklensin mi?"):
            patcher = GamePatchEngine(game_dir, self.enqueue_log)
            count = patcher.restore_all_backups()
            messagebox.showinfo("Tamamlandı", f"{count} adet orijinal dosya geri yüklendi.")

    def _request_stop(self):
        self.stop_requested = True
        self.enqueue_log("[BİLGİ] Durdurma isteği alındı, mevcut dosya tamamlanınca durulacak...")

    def _start_pipeline(self):
        if self.is_running:
            return

        game_dir = self.game_dir_var.get().strip()
        if not game_dir or not Path(game_dir).exists():
            messagebox.showerror("Hata", "Geçerli bir oyun klasörü seçmelisiniz.")
            return

        mode = self.mode_var.get()
        api_key = self.api_key_var.get().strip()
        if mode == "gemini" and not api_key:
            messagebox.showerror("Hata", "Gemini modu seçiliyken GEMINI_API_KEY girmelisiniz.")
            return

        self.is_running = True
        self.stop_requested = False
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.progress_bar.set(0)

        thread = threading.Thread(target=self._worker_thread, daemon=True)
        thread.start()

    def _worker_thread(self):
        try:
            game_dir = self.game_dir_var.get().strip()
            mode = self.mode_var.get()
            api_key = self.api_key_var.get().strip()
            font_fix = self.font_fix_var.get()

            patcher = GamePatchEngine(game_dir, self.enqueue_log)
            if not self.scanned_files:
                self.scanned_files = patcher.scan_game_files()

            dublaj = DublajEngine(mode=mode, api_key=api_key, log_callback=self.enqueue_log)

            tasks = []
            if self.do_subtitles_var.get():
                for f in self.scanned_files.get("unreal_texts", []):
                    tasks.append(("unreal", f))
                for f in self.scanned_files.get("unity_bundles", []):
                    tasks.append(("unity", f))

            if self.do_dubbing_var.get():
                for f in self.scanned_files.get("loose_audio", []):
                    tasks.append(("audio", f))
                for f in self.scanned_files.get("wwise_banks", []):
                    tasks.append(("wwise", f))

            total = len(tasks)
            if total == 0:
                self.enqueue_log("[BİLGİ] İşlenecek uygun dosya bulunamadı.")
                return

            self.enqueue_log(f"[BAŞLADI] Toplam {total} hedef dosya işlenecek. Yedekler otomatik alınıyor...")
            start_time = time.time()

            for idx, (task_type, file_path) in enumerate(tasks, start=1):
                if self.stop_requested:
                    self.enqueue_log("[DURDURULDU] İşlem kullanıcı tarafından sonlandırıldı.")
                    break

                try:
                    if task_type == "unreal":
                        patcher.patch_unreal_int_file(
                            file_path, dublaj.translate_text_only, font_fix, lambda: self.stop_requested
                        )
                    elif task_type == "unity":
                        patcher.patch_unity_bundle(
                            file_path, dublaj.translate_text_only, font_fix, lambda: self.stop_requested
                        )
                    elif task_type == "audio":
                        dublaj.process_loose_audio_file(file_path, patcher.backup_file)
                    elif task_type == "wwise":
                        dublaj.repack_wwise_bank_safe(file_path, patcher.backup_file)
                except Exception as file_err:
                    self.enqueue_log(f"[HATA] {file_path.name}: {file_err}")

                progress = idx / total
                elapsed = time.time() - start_time
                avg_per_item = elapsed / idx
                remaining_sec = int(avg_per_item * (total - idx))
                mins, secs = divmod(remaining_sec, 60)

                self.after(0, lambda p=progress: self.progress_bar.set(p))
                self.after(
                    0,
                    lambda m=mins, s=secs, i=idx, t=total: self.eta_var.set(
                        f"İlerleme: {i}/{t} | Tahmini Kalan Süre: {m:02d}:{s:02d}"
                    ),
                )

            self.enqueue_log("[TAMAMLANDI] Tüm işlemler başarıyla bitti! İyi oyunlar.")
        finally:
            self.is_running = False
            self.after(0, lambda: self.btn_start.configure(state="normal"))
            self.after(0, lambda: self.btn_stop.configure(state="disabled"))


if __name__ == "__main__":
    app = AIDublajStudioApp()
    app.mainloop()

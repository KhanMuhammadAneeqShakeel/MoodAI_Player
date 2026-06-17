import time, math, os, glob, subprocess, atexit, random, threading
from collections import Counter
import cv2
from ultralytics import YOLO
from RPLCD.i2c import CharLCD
from rpi5_ws2812.ws2812 import WS2812SpiDriver
import pygame
from gpiozero import Button
from database import Database


class EmotionDetector:
    def __init__(self, model_path="/home/student/2025-26-projectone-ctai-KhanMuhammadAneeqShakeel/RPi/ai/best.pt", conf=0.5):
        self.model = YOLO(model_path); self.conf = conf
    def detect(self, frame):
        r = self.model.predict(frame, conf=self.conf, verbose=False)
        boxes = r[0].boxes
        if boxes is None or len(boxes) == 0:
            return None
        return self.model.names[int(boxes.cls[boxes.conf.argmax()])]


class MoodVoter:
    def __init__(self, min_votes=3): self.min_votes = min_votes
    def decide(self, votes):
        if len(votes) < self.min_votes: return None
        return Counter(votes).most_common(1)[0][0]
    def decide_with_confidence(self, votes, confidences):
        """votes: [emotion,...], confidences: [score,...] (same length).
        Returns (winner, avg_confidence_of_winner)."""
        if len(votes) < self.min_votes:
            return None, 0.0
        winner = Counter(votes).most_common(1)[0][0]
        winner_confs = [c for v, c in zip(votes, confidences) if v == winner]
        avg_conf = sum(winner_confs) / len(winner_confs) if winner_confs else 0.0
        return winner, avg_conf


class LCDDisplay:
    def __init__(self, address=0x27):
        try:
            self.lcd = CharLCD('PCF8574', address, cols=16, rows=2)
            self.lcd.clear()
        except Exception as e:
            print("LCD not found — skipping:", e)
            self.lcd = None
    def _write(self, l1, l2=""):
        if not self.lcd: return
        self.lcd.cursor_pos=(0,0); self.lcd.write_string(l1.ljust(16)[:16])
        self.lcd.cursor_pos=(1,0); self.lcd.write_string(l2.ljust(16)[:16])
    def show_detecting(self, s): self._write("DETECTING .....", f"Timer : {s} sec")
    def show_detected(self, m):  self._write("Detected !", f"Mood: {m}")
    def show_no_detection(self): self._write("No detection", "Try again")
    def show_message(self, l1, l2=""): self._write(l1, l2)
    def clear(self):
        if self.lcd: self.lcd.clear()


class LEDController:
    COLORS = {"happy":(255,200,0),"sad":(0,0,255),"anger":(255,0,0),
              "neutral":(150,150,150),"fear":(160,0,255),"sleepy":(80,40,0)}

    def __init__(self, num_leds=120):
        self.num_leds = num_leds
        try:
            self.strip = WS2812SpiDriver(
                spi_bus=0, spi_device=0, led_count=num_leds
            ).get_strip()
        except Exception as e:
            print("LED strip not found — skipping:", e)
            self.strip = None

    def set_mood(self, mood):
        if not self.strip: return
        r, g, b = self.COLORS.get(mood.lower(), (0, 0, 0))
        from rpi5_ws2812.ws2812 import Color
        self.strip.set_all_pixels(Color(r, g, b))
        # double refresh -> fixes a corrupted frame on the next clean frame
        self.strip.show()
        time.sleep(0.003)
        self.strip.show()

    def off(self):
        if not self.strip: return
        self.strip.clear()
        time.sleep(0.003)
        self.strip.clear()


class MusicPlayer:
    FOLDERS = {"anger":"angry", "happy":"Happy", "neutral":"neutral",
               "sad":"sad", "sleepy":"sleepy", "fear":"fearful"}
    MIXER_CARD    = "2"
    MIXER_CONTROL = "PCM"

    def __init__(self, songs_dir="/home/student/2025-26-projectone-ctai-KhanMuhammadAneeqShakeel/Songs"):
        self.songs_dir = songs_dir
        pygame.mixer.init()
        pygame.mixer.music.set_volume(1.0)
        self.volume = 70
        self._set_system_volume(self.volume)

    def _set_system_volume(self, percent):
        percent = max(0, min(100, percent))
        subprocess.run(["amixer", "-c", self.MIXER_CARD, "set", self.MIXER_CONTROL, f"{percent}%"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def list_all_songs(self):
        out = []
        for root, _, files in os.walk(self.songs_dir):
            for f in files:
                if f.lower().endswith((".mp3", ".wav")):
                    rel = os.path.relpath(os.path.join(root, f), self.songs_dir)
                    out.append(rel.replace("\\", "/"))
        return sorted(out)

    def list_system_songs(self, mood):
        folder = self.FOLDERS.get(mood.lower())
        if not folder:
            return []
        path = os.path.join(self.songs_dir, folder)
        songs = sorted(glob.glob(os.path.join(path, "*.mp3")) +
                       glob.glob(os.path.join(path, "*.wav")))
        return [os.path.relpath(s, self.songs_dir).replace("\\", "/") for s in songs]

    def play_file(self, relpath):
        full = os.path.join(self.songs_dir, relpath)
        if not os.path.exists(full):
            print("Song not found:", full); return ""
        pygame.mixer.music.load(full); pygame.mixer.music.play(-1)
        print("Playing:", full)
        return os.path.basename(full)

    def play_mood(self, mood):
        songs = self.list_system_songs(mood)
        if not songs:
            print("No song found for mood:", mood); return ""
        return self.play_file(songs[0])

    def volume_up(self):
        self.volume = min(100, self.volume + 10)
        self._set_system_volume(self.volume); print(f"Volume UP -> {self.volume}%")

    def volume_down(self):
        self.volume = max(0, self.volume - 10)
        self._set_system_volume(self.volume); print(f"Volume DOWN -> {self.volume}%")

    def stop(self):
        pygame.mixer.music.stop()


class MoodAIPlayer:
    def __init__(self, camera_index=0, window_seconds=4, conf=0.5, min_votes=3, num_leds=120):
        self._cleaned = False
        self.detector=EmotionDetector("/home/student/2025-26-projectone-ctai-KhanMuhammadAneeqShakeel/RPi/ai/best.pt", conf=conf)
        self.voter=MoodVoter(min_votes=min_votes)
        self.lcd=LCDDisplay(); self.led=LEDController(num_leds=num_leds)
        self.music=MusicPlayer()
        self.db = Database()
        self.window_seconds=window_seconds
        self.cap=cv2.VideoCapture(camera_index)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        # Button state flags
        self._busy = False        # detection currently running
        self._playing = False     # music currently playing

        # Shared live state (used by both Gradio and the hardware loop)
        self.latest_frame = None              # latest RGB frame (live view)
        self.live_status  = "Ready"           # status text shown on Gradio
        self.live_detail  = ""                # song / LED info
        self.detection_requested = False      # set by the button or by Gradio
        self._monitor_running = False
        self._last_press = 0.0                # for software debounce
        self.music_source = "system"          # "system" or "playlist"
        self.selected_playlist_id = None
        self.last_confidence = 0.0            # confidence of the last detection (for dashboard)

        # Current mood playlist (for song forward/backward navigation)
        self.current_mood = None              # last detected mood (e.g. "happy")
        self.current_mood_songs = []          # list of relpaths for that mood
        self.current_song_index = -1          # index of the song currently playing

        # Physical control buttons:
        #   Power (Start/Stop detection), Song Backward, Song Forward,
        #   Volume Down, Volume Up.
        # (bounce_time removed — doesn't work well with lgpio on Pi5;
        #  debounce is now handled in software inside toggle_system)
        try:
            self.power_btn  = Button(16)
            self.back_btn   = Button(12)
            self.fwd_btn    = Button(25)
            self.vol_down   = Button(23)
            self.vol_up     = Button(24)
            self.power_btn.when_pressed = self.toggle_system
            self.back_btn.when_pressed  = self.song_backward
            self.fwd_btn.when_pressed   = self.song_forward
            self.vol_down.when_pressed  = self.music.volume_down
            self.vol_up.when_pressed    = self.music.volume_up
        except Exception as e:
            print("Buttons not found — skipping:", e)
            self.power_btn = self.back_btn = self.fwd_btn = None
            self.vol_down = self.vol_up = None

        atexit.register(self.cleanup)

    def toggle_system(self):
        """Power button: if music is playing, stop it; otherwise request detection."""
        # software debounce -> ignore a second signal within 0.4s of a press
        now = time.time()
        if now - self._last_press < 0.4:
            return
        self._last_press = now

        if self._playing:
            self.stop_playback()
            self._playing = False
            self.live_status = "Stopped"
            self.live_detail = ""
            print("[BUTTON] System stopped.")
            return
        if self._busy:
            return
        # just set the flag — the monitor loop will pick it up and run detection
        self.detection_requested = True
        print("[BUTTON] Detection requested.")

    # ---------------- MONITOR LOOP (sole owner of the camera) ----------------
    def start_monitor(self):
        """Start the background thread that keeps reading from the camera."""
        if self._monitor_running:
            return
        self._monitor_running = True
        threading.Thread(target=self._monitor_loop, daemon=True).start()

    def _monitor_loop(self):
        while self._monitor_running:
            if self.detection_requested:
                self.detection_requested = False
                self._run_detection_live()
            else:
                ret, frame = self.cap.read()
                if ret:
                    self.latest_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    if not self._playing:
                        self.live_status = "Ready — press START (button or dashboard)"
                time.sleep(0.03)

    def _run_detection_live(self):
        """4-second detection window — puts the frame + countdown into the shared state."""
        self._busy = True
        self.music.stop()
        self._playing = False
        for _ in range(5):
            self.cap.grab()
        votes, confidences, start = [], [], time.time()
        while time.time() - start < self.window_seconds:
            ret, frame = self.cap.read()
            if not ret:
                continue
            results = self.detector.model.predict(frame, conf=self.detector.conf, verbose=False)
            annotated = results[0].plot()
            boxes = results[0].boxes
            if boxes is not None and len(boxes) > 0:
                idx = int(boxes.conf.argmax())
                e = self.detector.model.names[int(boxes.cls[idx])]
                c = float(boxes.conf[idx])
                votes.append(e)
                confidences.append(c)
            remaining = max(0, int(math.ceil(self.window_seconds - (time.time() - start))))
            self.lcd.show_detecting(remaining)
            cv2.putText(annotated, f"Detection in progress... {remaining}s", (10, 35),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 0), 2)
            self.latest_frame = cv2.cvtColor(annotated, cv2.COLOR_BGR2RGB)
            self.live_status = f"Detection in progress... {remaining}s"
            self.live_detail = ""

        winner, avg_conf = self.voter.decide_with_confidence(votes, confidences)
        self.last_confidence = avg_conf  # store for the dashboard

        if winner is None:
            self.lcd.show_no_detection(); self.led.off()
            self.db.log_event("", "no_detection")
            self.live_status = "No clear emotion — try again."
            self.live_detail = ""
            self._playing = False
            self.current_mood_songs = []
            self.current_song_index = -1
        elif winner.lower() in ("sad", "sleepy") and avg_conf < 0.40:
            # Low-confidence Sad/Sleepy -> gentle calm fallback
            self.lcd.show_message("Feeling low or", "tired? Relaxing...")
            self.led.set_mood("sleepy")
            song = self._play_calm_fallback()
            color = ",".join(map(str, LEDController.COLORS.get("sleepy", (0,0,0))))
            self.db.log_event(winner, "low_confidence_fallback", song or "", color)
            self.live_status = "Feeling low or tired? Here's a relaxing track..."
            self.live_detail = f"Playing: {song}  |  LED: {color}  |  Confidence: {avg_conf*100:.0f}%"
            self._playing = True
        else:
            self.lcd.show_detected(winner)
            self.led.set_mood(winner)
            song  = self._play_for_mood(winner, source=self.music_source, playlist_id=self.selected_playlist_id)
            color = ",".join(map(str, LEDController.COLORS.get(winner.lower(), (0,0,0))))
            self.db.log_event(winner, "detected", song or "", color)
            self.live_status = f"Detected: {winner} ({avg_conf*100:.0f}% confidence)"
            self.live_detail = f"Playing: {song}  |  LED: {color}"
            self._playing = True
        self._busy = False

    def cleanup(self):
        if self._cleaned:
            return
        self._cleaned = True
        for fn in (lambda: self.cap.release(),
                   lambda: self.led.off(),
                   lambda: self.lcd.clear(),
                   lambda: self.music.stop(),
                   lambda: self.power_btn.close() if self.power_btn else None,
                   lambda: self.back_btn.close() if self.back_btn else None,
                   lambda: self.fwd_btn.close() if self.fwd_btn else None,
                   lambda: self.vol_down.close() if self.vol_down else None,
                   lambda: self.vol_up.close() if self.vol_up else None):
            try:
                fn()
            except Exception:
                pass

    def _play_for_mood(self, mood, source="system", playlist_id=None):
        """Pick and play a song for the given mood, and remember the full song
        list + index so song_forward/song_backward can navigate it."""
        songs = []
        if source == "playlist" and playlist_id:
            songs = self.db.get_playlist_songs_for_emotion(playlist_id, mood.lower())
        if not songs:
            songs = self.music.list_system_songs(mood)
            source = "system"

        if not songs:
            self.current_mood = mood
            self.current_mood_songs = []
            self.current_song_index = -1
            return ""

        relpath = random.choice(songs)
        self.current_mood = mood
        self.current_mood_songs = songs
        self.current_song_index = songs.index(relpath)
        return self.music.play_file(relpath)

    def _play_calm_fallback(self):
        """If both Sad and Sleepy confidence are <40%, play a calm/relaxing track.
        Try the Sleepy folder first, then fall back to Sad."""
        for mood in ("sleepy", "sad"):
            songs = self.music.list_system_songs(mood)
            if songs:
                relpath = random.choice(songs)
                self.current_mood = mood
                self.current_mood_songs = songs
                self.current_song_index = songs.index(relpath)
                return self.music.play_file(relpath)
        self.current_mood_songs = []
        self.current_song_index = -1
        return ""

    def _play_song_at_index(self, index):
        """Play the song at the given index of current_mood_songs and update
        the LCD / shared status so the change is visible."""
        if not self.current_mood_songs:
            return
        self.current_song_index = index % len(self.current_mood_songs)
        relpath = self.current_mood_songs[self.current_song_index]
        name = self.music.play_file(relpath)
        self._playing = True
        mood_label = (self.current_mood or "").capitalize()
        self.lcd.show_message(f"Mood: {mood_label}", name[:16] if name else "Playing...")
        color = ",".join(map(str, LEDController.COLORS.get((self.current_mood or "").lower(), (0,0,0))))
        self.live_status = f"Playing (mood: {mood_label})"
        self.live_detail = f"Playing: {name}  |  LED: {color}"

    def song_forward(self):
        """Song Forward button: play the next song for the current mood."""
        now = time.time()
        if now - self._last_press < 0.4:
            return
        self._last_press = now
        if not self.current_mood_songs:
            return
        self._play_song_at_index(self.current_song_index + 1)
        print("[BUTTON] Song forward.")

    def song_backward(self):
        """Song Backward button: play the previous song for the current mood."""
        now = time.time()
        if now - self._last_press < 0.4:
            return
        self._last_press = now
        if not self.current_mood_songs:
            return
        self._play_song_at_index(self.current_song_index - 1)
        print("[BUTTON] Song backward.")

    def _run_window(self):
        votes, start, last = [], time.time(), None
        while time.time()-start < self.window_seconds:
            ret, frame = self.cap.read()
            if not ret: continue
            e = self.detector.detect(frame)
            if e: votes.append(e)
            s = int(math.ceil(self.window_seconds-(time.time()-start)))
            if s != last: self.lcd.show_detecting(max(s,0)); last = s
        return votes

    def detect_once(self):
        winner = self.voter.decide(self._run_window())
        if winner is None:
            self.lcd.show_no_detection(); self.led.off()
            self.db.log_event("", "no_detection")
            return "No detection", "", ""
        self.lcd.show_detected(winner)
        self.led.set_mood(winner)
        song  = self._play_for_mood(winner)
        color = ",".join(map(str, LEDController.COLORS.get(winner.lower(), (0,0,0))))
        self.db.log_event(winner, "detected", song or "", color)
        return winner, song or "", color

    def detect_stream(self, source="system", playlist_id=None):
        self.music.stop()
        for _ in range(10):
            self.cap.grab()
        votes, start, last_rgb = [], time.time(), None
        while time.time() - start < self.window_seconds:
            ret, frame = self.cap.read()
            if not ret:
                continue
            results = self.detector.model.predict(frame, conf=self.detector.conf, verbose=False)
            annotated = results[0].plot()
            boxes = results[0].boxes
            if boxes is not None and len(boxes) > 0:
                e = self.detector.model.names[int(boxes.cls[boxes.conf.argmax()])]
                votes.append(e)
            remaining = max(0, int(math.ceil(self.window_seconds - (time.time() - start))))
            self.lcd.show_detecting(remaining)
            cv2.putText(annotated, f"Detecting... {remaining}s", (10, 35),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 0), 2)
            last_rgb = cv2.cvtColor(annotated, cv2.COLOR_BGR2RGB)
            yield last_rgb, f"Detecting... {remaining}s", ""

        winner = self.voter.decide(votes)
        if winner is None:
            self.lcd.show_no_detection(); self.led.off()
            self.db.log_event("", "no_detection")
            yield last_rgb, "No clear emotion — try again.", ""
            return
        self.lcd.show_detected(winner)
        self.led.set_mood(winner)
        song  = self._play_for_mood(winner, source, playlist_id)
        color = ",".join(map(str, LEDController.COLORS.get(winner.lower(), (0,0,0))))
        self.db.log_event(winner, "detected", song or "", color)
        yield last_rgb, f"Detected: {winner}", f"Playing: {song}  |  LED: {color}"

    def stop_playback(self):
        self.music.stop(); self.led.off(); self.lcd.clear()
        self._playing = False
        self.live_status = "Stopped"
        self.live_detail = ""

    def capture_frame(self):
        # the monitor loop owns the camera — return the shared frame here
        if self.latest_frame is not None:
            return self.latest_frame
        ret, frame = self.cap.read()
        if not ret:
            return None
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    def run(self):
        try:
            self.start_monitor()
            if self.power_btn:
                print("Ready! Press the START button to begin detection.")
                print("Use the volume buttons to adjust the volume, and the")
                print("forward/backward buttons to change the song.  (Ctrl+C to exit)")
            else:
                print("Buttons not found — use Gradio/dashboard instead. (Ctrl+C to exit)")
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("Stopped.")
        finally:
            self._monitor_running = False
            self.cleanup()


if __name__ == "__main__":
    MoodAIPlayer().run()
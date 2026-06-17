import time
import gradio as gr
import plotly.graph_objects as go
from database import Database
import os
from moodai_player import MoodAIPlayer, LEDController, MusicPlayer

db = Database()
player = MoodAIPlayer()        # initialize hardware once
player.start_monitor()         # start camera monitor loop (used by both live view and button)

# Physical controls: Start/Stop detection, Volume Up, and Volume Down buttons,
# plus an LED strip, LCD display, and speaker for feedback.

EMOTIONS = ["happy", "sad", "anger", "neutral", "fear", "sleepy"]

# emotion -> hex colour (same as the LED strip colours, for consistency)
EMOTION_HEX = {
    e: "#%02x%02x%02x" % LEDController.COLORS[e] for e in LEDController.COLORS
}


# ---------------- helpers ----------------
def all_songs():
    return player.music.list_all_songs()

def playlist_names():
    return [n for (_i, n) in db.list_playlists()]

def playlist_id_by_name(name):
    for _i, n in db.list_playlists():
        if n == name:
            return _i
    return None

def set_music_source(source, pl_name):
    player.music_source = "playlist" if source == "My Playlist" else "system"
    player.selected_playlist_id = playlist_id_by_name(pl_name) if player.music_source == "playlist" else None
    return f"Music source: {source}" + (f" ({pl_name})" if player.music_source == "playlist" else "")


def upload_song(file_path, pl_name, emotion):
    if file_path is None:
        return "Choose a file first."
    pid = playlist_id_by_name(pl_name)
    if not pid:
        return "Choose or create a playlist first."

    import shutil
    folder = MusicPlayer.FOLDERS.get(emotion.lower(), emotion.lower())
    dest_dir = os.path.join(player.music.songs_dir, "uploads", folder)
    os.makedirs(dest_dir, exist_ok=True)

    filename = os.path.basename(file_path)
    dest = os.path.join(dest_dir, filename)
    shutil.copy(file_path, dest)

    relpath = os.path.relpath(dest, player.music.songs_dir).replace("\\", "/")
    db.add_song_to_playlist(pid, emotion.lower(), relpath)
    return f"Uploaded: {filename}  ->  {pl_name}  [{emotion}]"

# ---------------- Operating (live detection) ----------------
def live_view():
    """Return the current shared frame + status as a single snapshot.
    Called repeatedly by a gr.Timer so it works reliably on Gradio 6."""
    return player.latest_frame, f"### {player.live_status}", player.live_detail, round(player.last_confidence * 100)

def start_detection():
    player.detection_requested = True
    player.live_status = "Starting detection..."
    return "### Starting detection..."

def stop_op():
    player.stop_playback()
    player.detection_requested = False
    return "### Stopped.", ""


# ---------------- Playlists ----------------
def create_pl(name):
    name = (name or "").strip()
    if not name:
        return "Enter a playlist name.", gr.update(), gr.update()
    db.create_playlist(name)
    names = playlist_names()
    return f"Playlist '{name}' created.", gr.update(choices=names), gr.update(choices=names)

def add_song(pl_name, emotion, song):
    pid = playlist_id_by_name(pl_name)
    if not pid:
        return "Choose or create a playlist first."
    if not song:
        return "Choose a song."
    db.add_song_to_playlist(pid, emotion, song)
    return f"Added: {song}  ->  {pl_name}  [{emotion}]"

def view_pl(pl_name):
    pid = playlist_id_by_name(pl_name)
    if not pid:
        return []
    return [list(r) for r in db.get_playlist_songs(pid)]


# ---------------- All Songs ----------------
def play_song(relpath):
    if not relpath:
        return "Choose a song."
    name = player.music.play_file(relpath)
    return f"Playing: {name}" if name else "Song not found."

def stop_song():
    player.music.stop()
    return "Stopped."


# ---------------- Dashboard (Data page) ----------------
def _stat_cards_html(stats):
    total = stats["total"]
    per = stats["per_emotion"]
    top_mood = max(per, key=per.get) if per else "-"
    top_count = per.get(top_mood, 0) if per else 0
    cards = [
        ("Total Detections", total),
        ("Top Mood", f"{top_mood.capitalize()} ({top_count})"),
        ("Moods Tracked", len(per)),
        ("Songs Logged", _songs_logged()),
    ]
    html = '<div class="stat-row">'
    for label, val in cards:
        html += (
            '<div class="stat-card">'
            f'<div class="stat-label">{label}</div>'
            f'<div class="stat-value">{val}</div>'
            '</div>'
        )
    html += '</div>'
    return html

def _songs_logged():
    rows = db.get_history(limit=200)
    return sum(1 for r in rows if r[3])  # r[3] = music

def _bar_fig(per):
    raw = list(per.keys())
    labels = [e.capitalize() for e in raw]
    counts = [per[e] for e in raw]
    colors = [EMOTION_HEX.get(e.lower(), "#888888") for e in raw]
    fig = go.Figure(go.Bar(x=labels, y=counts, marker_color=colors))
    fig.update_layout(
        title="Mood This Week (detections per emotion)",
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=20, r=20, t=50, b=20), height=340,
    )
    return fig

def _donut_fig(per):
    raw = list(per.keys())
    labels = [e.capitalize() for e in raw]
    values = [per[e] for e in raw]
    colors = [EMOTION_HEX.get(e.lower(), "#888888") for e in raw]
    fig = go.Figure(go.Pie(labels=labels, values=values, hole=0.6,
                           marker=dict(colors=colors)))
    fig.update_layout(
        title="Listening Time (mood share)",
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=20, r=20, t=50, b=20), height=340,
    )
    return fig

def load_dashboard():
    s = db.get_stats()
    return _stat_cards_html(s), _bar_fig(s["per_emotion"]), _donut_fig(s["per_emotion"])


# ---------------- History ----------------
def load_history():
    return [list(r) for r in db.get_history(limit=50)]


# ---------------- refreshers ----------------
def refresh_pl_dropdowns():
    names = playlist_names()
    return gr.update(choices=names), gr.update(choices=names), gr.update(choices=names), gr.update(choices=names)

def refresh_song_dropdowns():
    s = all_songs()
    return gr.update(choices=s), gr.update(choices=s)

# ---------------- styling ----------------
CUSTOM_CSS = """
.gradio-container { background: #0f0f1a !important; }
.stat-row { display: flex; gap: 16px; flex-wrap: wrap; margin: 8px 0 18px; }
.stat-card {
    flex: 1; min-width: 150px;
    background: #1a1a2e; border: 1px solid #2a2a45;
    border-radius: 14px; padding: 18px 20px;
}
.stat-label { color: #9a9ab5; font-size: 13px; margin-bottom: 6px; }
.stat-value { color: #ffffff; font-size: 26px; font-weight: 700; }
#welcome-card {
    background: #1a1a2e; border: 1px solid #2a2a45; border-radius: 24px;
    padding: 60px 50px; text-align: center; max-width: 760px; margin: 60px auto;
    box-shadow: 0 8px 32px rgba(0,0,0,0.4);
}
.red-btn {
    background: #e23b3b !important;
    color: #ffffff !important;
    border: none !important;
}
.red-btn:hover { background: #c92f2f !important; }
"""

THEME = gr.themes.Soft(primary_hue="purple", neutral_hue="slate")


with gr.Blocks(css=CUSTOM_CSS, title="MoodAI Player") as demo:
    gr.Markdown("# 🎵 MoodAI Player")

    # ---------------- HOME / ONBOARDING ----------------
    with gr.Tab("Home"):
        gr.HTML(
            """
            <div id="welcome-card">
                <div style="font-size:72px;">🎵</div>
                <h1 style="color:#fff; margin:18px 0 10px; font-size:34px;">MoodAI Player</h1>
                <p style="color:#9a9ab5; font-size:18px;">Music that matches your mood</p>
                <p style="color:#7a7a90; font-size:15px; margin-top:24px; line-height:1.6;">
                    Press the physical button or open the <b>Operating</b> tab to start.<br>
                    Your emotion is detected via camera, and music, lighting,
                    and the display respond automatically.
                </p>
            </div>
            """
        )

    # ---------------- ABOUT ----------------
    with gr.Tab("About"):
        gr.Markdown(
            """
## MoodAI Player
Emotion detection music player — YOLO on Raspberry Pi 5.

**How It Works:**
1. The camera detects the user's facial emotion (**Happy, Sad, Angry, Neutral, Fear, or Sleepy**).
2. Based on the detected mood, the system plays suitable music, changes the LED strip color, and shows the mood on the LCD.
3. Every detection is automatically stored in a database for history.

**Hardware:** Raspberry Pi 5, USB Camera, I2C LCD1602, WS2812 LED Strip, USB Speaker, Push Buttons.

**Controls:** Start/Stop using the physical button or the Start button. Volume using the volume buttons.
            """
        )

    # ---------------- OPERATING ----------------
    with gr.Tab("Operating"):
        gr.Markdown("## Detection — Live")
        gr.Markdown("Press the physical button or **Start Detection** below — both appear live here.")
        op_image = gr.Image(label="Live camera (face + countdown)")
        op_status = gr.Markdown("### Ready")
        op_detail = gr.Markdown()
        op_confidence = gr.Slider(label="Detection Confidence (%)", minimum=0, maximum=100,
                                   value=0, interactive=False)

        with gr.Row():
            music_source_dd = gr.Dropdown(choices=["System", "My Playlist"], value="System",
                                           label="Play music from")
            music_pl_dd = gr.Dropdown(choices=[], label="Choose playlist (if My Playlist)")
        source_status = gr.Markdown()
        music_source_dd.change(set_music_source, inputs=[music_source_dd, music_pl_dd], outputs=source_status)
        music_pl_dd.change(set_music_source, inputs=[music_source_dd, music_pl_dd], outputs=source_status)

        with gr.Row():
            op_start = gr.Button("Start Detection", variant="primary")
            op_stop = gr.Button("Stop", variant="stop", elem_classes=["red-btn"])

        op_start.click(start_detection, outputs=op_status)
        op_stop.click(stop_op, outputs=[op_status, op_detail])
        live_timer = gr.Timer(0.2)
        live_timer.tick(live_view, outputs=[op_image, op_status, op_detail, op_confidence])

    # ---------------- PLAYLISTS ----------------
    with gr.Tab("Playlists"):
        gr.Markdown("## Personal Playlists")

        gr.Markdown("### 1) Create new playlist")
        with gr.Row():
            new_pl_name = gr.Textbox(label="Playlist name", placeholder="e.g. My Favorites")
            create_btn = gr.Button("Create Playlist", variant="primary")
        create_status = gr.Markdown()

        gr.Markdown("### 2) Add a song (choose emotion + song)")
        add_pl_dd = gr.Dropdown(choices=[], label="Playlist")
        with gr.Row():
            add_emotion = gr.Dropdown(choices=EMOTIONS, value="happy", label="Emotion")
            add_song_dd = gr.Dropdown(choices=[], label="Song")
        add_btn = gr.Button("Add to Playlist")
        add_status = gr.Markdown()

        gr.Markdown("### 3) View playlist")
        view_pl_dd = gr.Dropdown(choices=[], label="Playlist")
        view_btn = gr.Button("Show songs")
        view_df = gr.Dataframe(headers=["Emotion", "Song"], interactive=False)

        create_btn.click(create_pl, inputs=new_pl_name,
                         outputs=[create_status, add_pl_dd, view_pl_dd])
        add_btn.click(add_song, inputs=[add_pl_dd, add_emotion, add_song_dd],
                      outputs=add_status)
        view_btn.click(view_pl, inputs=view_pl_dd, outputs=view_df)

        gr.Markdown("### 4) Upload your own song")
        with gr.Row():
            upload_pl_dd = gr.Dropdown(choices=[], label="Playlist")
            upload_emotion = gr.Dropdown(choices=EMOTIONS, value="happy", label="Emotion")
        upload_file = gr.File(label="Choose audio file (mp3/wav)", file_types=[".mp3", ".wav"])
        upload_btn = gr.Button("Upload to Playlist")
        upload_status = gr.Markdown()
        upload_btn.click(upload_song, inputs=[upload_file, upload_pl_dd, upload_emotion],
                         outputs=upload_status)

    # ---------------- SONGS ----------------
    with gr.Tab("Songs"):
        gr.Markdown("## All Songs — pick any song to play (speaker test)")
        song_dd = gr.Dropdown(choices=[], label="All songs")
        song_status = gr.Markdown()
        with gr.Row():
            play_btn = gr.Button("Play", variant="primary")
            stop_btn = gr.Button("Stop", variant="stop", elem_classes=["red-btn"])
        play_btn.click(play_song, inputs=song_dd, outputs=song_status)
        stop_btn.click(stop_song, outputs=song_status)

    # ---------------- DATA ----------------
    with gr.Tab("Data"):
        gr.Markdown("## Your Stats")
        stat_cards = gr.HTML()
        with gr.Row():
            bar_plot = gr.Plot(label="Mood This Week")
            donut_plot = gr.Plot(label="Listening Time")
        gr.Button("Refresh", variant="primary").click(
            load_dashboard, outputs=[stat_cards, bar_plot, donut_plot])

    # ---------------- DEBUGGING ----------------
    with gr.Tab("Debugging"):
        gr.Markdown("## Debugging — hardware test")
        gr.Markdown("### LED")
        led_choice = gr.Dropdown(choices=list(LEDController.COLORS.keys()),
                                 value="happy", label="Color (mood)")
        led_status = gr.Markdown()
        with gr.Row():
            gr.Button("Set LED").click(lambda c: (player.led.set_mood(c),
                                       f"LED -> {c} {LEDController.COLORS.get(c)}")[1],
                                       inputs=led_choice, outputs=led_status)
            gr.Button("LED Off").click(lambda: (player.led.off(), "LED off.")[1],
                                       outputs=led_status)

        gr.Markdown("### LCD")
        lcd_status = gr.Markdown()
        gr.Button("Test LCD").click(
            lambda: (player.lcd.show_message("LCD Test", "Working!"), "LCD updated.")[1],
            outputs=lcd_status)

        gr.Markdown("### Camera")
        cam_img = gr.Image(label="Captured frame")
        cam_status = gr.Markdown()
        def test_camera():
            frame = player.capture_frame()
            return (frame, "Frame captured.") if frame is not None else (None, "Camera read failed.")
        gr.Button("Capture Frame").click(test_camera, outputs=[cam_img, cam_status])

    # ---------------- HISTORY ----------------
    with gr.Tab("History"):
        gr.Markdown("## Detection History (recent 50)")
        history_df = gr.Dataframe(
            headers=["Time", "Emotion", "Status", "Music", "LED Color"], interactive=False)
        gr.Button("Refresh", variant="primary").click(load_history, outputs=history_df)

    # ---------------- initial load ----------------
    demo.load(refresh_pl_dropdowns, outputs=[add_pl_dd, view_pl_dd, music_pl_dd, upload_pl_dd])
    demo.load(refresh_song_dropdowns, outputs=[add_song_dd, song_dd])
    demo.load(load_dashboard, outputs=[stat_cards, bar_plot, donut_plot])
    demo.load(load_history, outputs=history_df)


if __name__ == "__main__":
    demo.launch(server_name="0.0.0.0", server_port=7860, theme=THEME)
from fastapi import FastAPI
from database import Database
from models import EventIn, PlaylistIn, SongIn, SettingIn

app = FastAPI(title="MoodAI API")
db = Database()   


@app.get("/health")
def health():
    return {"status": "ok"}


# history and stats
@app.post("/events")
def log_event(e: EventIn):
    db.log_event(e.emotion, e.status, e.music, e.led_color)
    return {"ok": True}

@app.get("/history")
def get_history(limit: int = 50):
    return [list(r) for r in db.get_history(limit)]

@app.get("/stats")
def get_stats():
    return db.get_stats()


# playlists
@app.post("/playlists")
def create_playlist(p: PlaylistIn):
    db.create_playlist(p.name)
    return {"ok": True}

@app.get("/playlists")
def list_playlists():
    return [list(r) for r in db.list_playlists()]

@app.delete("/playlists/{playlist_id}")
def delete_playlist(playlist_id: int):
    db.delete_playlist(playlist_id)
    return {"ok": True}

@app.post("/playlists/{playlist_id}/songs")
def add_song(playlist_id: int, s: SongIn):
    db.add_song_to_playlist(playlist_id, s.emotion, s.song)
    return {"ok": True}

@app.delete("/playlists/{playlist_id}/songs")
def remove_song(playlist_id: int, s: SongIn):
    db.remove_song_from_playlist(playlist_id, s.emotion, s.song)
    return {"ok": True}

@app.get("/playlists/{playlist_id}/songs")
def get_playlist_songs(playlist_id: int):
    return [list(r) for r in db.get_playlist_songs(playlist_id)]

@app.get("/playlists/{playlist_id}/songs/{emotion}")
def get_playlist_songs_for_emotion(playlist_id: int, emotion: str):
    return db.get_playlist_songs_for_emotion(playlist_id, emotion)


# settings
@app.post("/settings")
def set_setting(s: SettingIn):
    db.set_setting(s.key, s.value)
    return {"ok": True}

@app.get("/settings/{key}")
def get_setting(key: str):
    return {"key": key, "value": db.get_setting(key)}
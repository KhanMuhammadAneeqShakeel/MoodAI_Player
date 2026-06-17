import os
import psycopg2
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()


class Database:
    def __init__(self, dsn=None):
        self.dsn = dsn or os.environ.get(
            "MOODAI_DSN",
            "host=localhost port=5433 dbname=moodai user=moodai password=moodai123",
        )
        self._init_db()

    def _run(self, sql, params=None, fetch=None):
        conn = psycopg2.connect(self.dsn)
        try:
            with conn, conn.cursor() as cur:
                cur.execute(sql, params or ())
                if fetch == "one":
                    return cur.fetchone()
                if fetch == "all":
                    return cur.fetchall()
        finally:
            conn.close()

    def _init_db(self):
        # Detection history
        self._run("""
            CREATE TABLE IF NOT EXISTS events (
                id        SERIAL PRIMARY KEY,
                timestamp TEXT NOT NULL,
                emotion   TEXT,
                status    TEXT,
                music     TEXT,
                led_color TEXT
            )
        """)
        # Personal playlists
        self._run("""
            CREATE TABLE IF NOT EXISTS playlists (
                id   SERIAL PRIMARY KEY,
                name TEXT UNIQUE NOT NULL
            )
        """)
        # Songs inside a playlist, tagged by emotion
        self._run("""
            CREATE TABLE IF NOT EXISTS playlist_songs (
                id          SERIAL PRIMARY KEY,
                playlist_id INTEGER REFERENCES playlists(id) ON DELETE CASCADE,
                emotion     TEXT NOT NULL,
                song        TEXT NOT NULL
            )
        """)
        # App settings
        self._run("""
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT
            )
        """)

    # history 
    def log_event(self, emotion, status, music="", led_color=""):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._run(
            "INSERT INTO events (timestamp, emotion, status, music, led_color) "
            "VALUES (%s,%s,%s,%s,%s)",
            (ts, emotion, status, music, led_color),
        )

    def get_history(self, limit=50):
        return self._run(
            "SELECT timestamp, emotion, status, music, led_color "
            "FROM events ORDER BY id DESC LIMIT %s",
            (limit,), fetch="all",
        )

    def get_stats(self):
        total = self._run(
            "SELECT COUNT(*) FROM events WHERE emotion IS NOT NULL AND emotion <> ''",
            fetch="one",
        )[0]
        per = self._run(
            "SELECT emotion, COUNT(*) FROM events WHERE emotion <> '' GROUP BY emotion",
            fetch="all",
        )
        return {"total": total, "per_emotion": dict(per)}

    # song playlists
    def create_playlist(self, name):
        self._run(
            "INSERT INTO playlists (name) VALUES (%s) ON CONFLICT (name) DO NOTHING",
            (name,),
        )

    def list_playlists(self):
        """-> [(id, name), ...]"""
        return self._run("SELECT id, name FROM playlists ORDER BY name", fetch="all")

    def delete_playlist(self, playlist_id):
        self._run("DELETE FROM playlists WHERE id = %s", (playlist_id,))

    def add_song_to_playlist(self, playlist_id, emotion, song):
        exists = self._run(
            "SELECT 1 FROM playlist_songs WHERE playlist_id=%s AND emotion=%s AND song=%s",
            (playlist_id, emotion, song), fetch="one",
        )
        if not exists:
            self._run(
                "INSERT INTO playlist_songs (playlist_id, emotion, song) VALUES (%s,%s,%s)",
                (playlist_id, emotion, song),
            )

    def remove_song_from_playlist(self, playlist_id, emotion, song):
        self._run(
            "DELETE FROM playlist_songs WHERE playlist_id=%s AND emotion=%s AND song=%s",
            (playlist_id, emotion, song),
        )

    def get_playlist_songs(self, playlist_id):
        """Saare songs of a playlist -> [(emotion, song), ...]"""
        return self._run(
            "SELECT emotion, song FROM playlist_songs WHERE playlist_id=%s ORDER BY emotion, song",
            (playlist_id,), fetch="all",
        )

    def get_playlist_songs_for_emotion(self, playlist_id, emotion):
        """Ek emotion ke songs -> [song, ...]"""
        rows = self._run(
            "SELECT song FROM playlist_songs WHERE playlist_id=%s AND emotion=%s ORDER BY song",
            (playlist_id, emotion), fetch="all",
        )
        return [r[0] for r in rows]

    # for settings
    def set_setting(self, key, value):
        self._run(
            "INSERT INTO settings (key, value) VALUES (%s,%s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (key, str(value)),
        )

    def get_setting(self, key, default=None):
        row = self._run("SELECT value FROM settings WHERE key=%s", (key,), fetch="one")
        return row[0] if row else default
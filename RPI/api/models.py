from pydantic import BaseModel


class EventIn(BaseModel):
    emotion: str = ""
    status: str
    music: str = ""
    led_color: str = ""


class PlaylistIn(BaseModel):
    name: str


class SongIn(BaseModel):
    emotion: str
    song: str


class SettingIn(BaseModel):
    key: str
    value: str
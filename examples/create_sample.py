"""Create fictional JSON data and a tiny original PCM audio fixture."""
from pathlib import Path
import json
import math
import struct
import wave


def create(root):
    root = Path(root)
    assets = root / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "creature.json").write_text(json.dumps({"name": "Reed Runner", "health": 320, "speed": 900}, indent=2), encoding="utf-8")
    with wave.open(str(assets / "footstep.wav"), "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(22050)
        audio.writeframes(b"".join(struct.pack("<h", int(4000 * math.sin(i / 22050 * 140 * math.tau) * (1-i/2205))) for i in range(2205)))
    manifest = root / "mod.json"
    manifest.write_text(json.dumps({"id": "marsh_pack", "version": "1.0.0", "assets": [
        {"id": "runner_data", "path": "assets/creature.json", "kind": "data", "depends_on": ["runner_step"]},
        {"id": "runner_step", "path": "assets/footstep.wav", "kind": "audio"}
    ]}, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    print(create(Path(__file__).parents[1] / ".build/sample"))

from pathlib import Path
from secrets import token_hex

root = Path(__file__).resolve().parent
(root / "runtime").mkdir(exist_ok=True)
env = root / ".env"
if not env.exists():
    with env.open("x", encoding="ascii") as out:
        for name in ["DB_SECRET", "CACHE_SECRET"]:
            print(f"{name}={token_hex(24)}", file=out)

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import uvicorn
from dotenv import load_dotenv


def main():
    env_file = os.environ.get("ENV_FILE", ".env.staging")
    if not os.path.exists(env_file):
        print(f"Missing {env_file}", file=sys.stderr)
        print(f"Create it with: cp .env.staging.example {env_file}", file=sys.stderr)
        print("Then fill the second ERPNext site URL, API key, API secret, and sales-person values.", file=sys.stderr)
        raise SystemExit(1)

    load_dotenv(env_file, override=True)

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8002"))
    uvicorn.run("app.main:app", host=host, port=port)


if __name__ == "__main__":
    main()

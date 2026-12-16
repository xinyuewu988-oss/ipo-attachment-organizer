import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ipo_organizer.database import search


def main(argv=None):
    parser = argparse.ArgumentParser(description="Search an organizer SQLite index.")
    parser.add_argument("database", type=Path)
    parser.add_argument("query")
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args(argv)
    results = search(args.database, args.query, args.limit)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

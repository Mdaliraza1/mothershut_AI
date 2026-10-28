"""
Generate dish descriptions and food photos for the table screen.

  python scripts/generate_dish_assets.py              # descriptions, then all missing photos
  python scripts/generate_dish_assets.py --limit 3    # try a few photos first
  python scripts/generate_dish_assets.py --text-only
  python scripts/generate_dish_assets.py --images-only --categories

Resumable: dishes that already have a description / photo are skipped (use --force to redo).
Replace any file in static/dishes/ with a real photo (same name, .webp) and the UI picks it up.
"""
import argparse
import base64
import io
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from openai import OpenAI
from PIL import Image

from app.config import MENU
from app.dish_catalog import CATEGORY_IMAGES_DIR, DETAILS_PATH, DISHES_DIR, IMAGE_EXT, slugify

TEXT_MODEL = os.getenv("DISH_TEXT_MODEL", "gpt-4o-mini")
IMAGE_MODEL = os.getenv("DISH_IMAGE_MODEL", "gpt-image-2")
IMAGE_QUALITY = os.getenv("DISH_IMAGE_QUALITY", "medium")
IMAGE_SIZE_PX = 768  # saved size; plenty for cards and keeps static/ small

STYLE = (
    "Professional food photography for an upscale Indian and Bengali restaurant menu. "
    "45-degree angle, served in elegant brass or dark ceramic tableware on a dark walnut table, "
    "warm soft window light, shallow depth of field, steam where appropriate, rich natural colours, "
    "appetizing and realistic. No text, no logos, no hands, no people, no cutlery clutter."
)

client = OpenAI()


def load_details() -> dict:
    return json.loads(DETAILS_PATH.read_text(encoding="utf-8")) if DETAILS_PATH.exists() else {}


def save_details(details: dict) -> None:
    DETAILS_PATH.write_text(json.dumps(details, indent=2, ensure_ascii=False), encoding="utf-8")


def _key(name: str) -> str:
    return " ".join(name.lower().replace("(", " ").replace(")", " ").split())


def generate_text(force: bool) -> dict:
    details = load_details()
    for category, items in MENU.items():
        names = [n for n in items if force or n not in details]
        if not names:
            continue
        print(f"[text] {category}: {len(names)} dishes", flush=True)
        prompt = (
            f"You write menu copy for an upscale Indian & Bengali restaurant. Category: {category}.\n"
            "For each dish below return:\n"
            '- "description": one appetizing, accurate line (max 16 words) saying what it is and how it is made. No price, no hype words like "delicious".\n'
            '- "spice": integer 0-3 (0 not spicy, 3 very spicy). Desserts and drinks are 0.\n'
            '- "visual": what the dish looks like plated, for a photographer (max 25 words): colours, texture, garnish, serving vessel.\n'
            "Use the traditional preparation if the dish is regional (Bengali, Mughlai, etc.).\n"
            'Return JSON: {"dishes": {"<exact dish name>": {"description": ..., "spice": ..., "visual": ...}}}\n\n'
            "Dishes:\n" + "\n".join(f"- {n}" for n in names)
        )
        for attempt in range(3):
            try:
                resp = client.chat.completions.create(
                    model=TEXT_MODEL,
                    response_format={"type": "json_object"},
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.4,
                )
                raw = json.loads(resp.choices[0].message.content).get("dishes", {})
                # The model sometimes drops suffixes like "(6 pcs)" or changes case; match loosely.
                result = {_key(k): v for k, v in raw.items()}
                break
            except Exception as e:
                print(f"  retry {attempt + 1}: {e}", flush=True)
                time.sleep(2 * (attempt + 1))
        else:
            continue
        for n in names:
            d = result.get(_key(n)) or result.get(_key(n.split("(")[0]))
            if d:
                details[n] = {
                    "description": str(d.get("description", "")).strip(),
                    "spice": max(0, min(3, int(d.get("spice", 0) or 0))),
                    "visual": str(d.get("visual", "")).strip(),
                }
        save_details(details)
    return details


def generate_image(prompt: str, out: Path) -> None:
    for attempt in range(3):
        try:
            resp = client.images.generate(model=IMAGE_MODEL, prompt=prompt, size="1024x1024", quality=IMAGE_QUALITY, n=1)
            img = Image.open(io.BytesIO(base64.b64decode(resp.data[0].b64_json))).convert("RGB")
            img = img.resize((IMAGE_SIZE_PX, IMAGE_SIZE_PX), Image.LANCZOS)
            out.parent.mkdir(parents=True, exist_ok=True)
            img.save(out, "WEBP", quality=82, method=6)
            return
        except Exception as e:
            if attempt == 2:
                raise
            print(f"  retry {out.stem} ({attempt + 1}): {e}", flush=True)
            time.sleep(5 * (attempt + 1))


def run_jobs(jobs: list[tuple[str, Path]], workers: int) -> None:
    done = failed = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(generate_image, prompt, out): out for prompt, out in jobs}
        for fut in as_completed(futures):
            out = futures[fut]
            try:
                fut.result()
                done += 1
                print(f"[image {done + failed}/{len(jobs)}] {out.name}", flush=True)
            except Exception as e:
                failed += 1
                print(f"[image FAILED] {out.name}: {e}", flush=True)
    print(f"Images: {done} done, {failed} failed.", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--text-only", action="store_true")
    ap.add_argument("--images-only", action="store_true")
    ap.add_argument("--categories", action="store_true", help="Also make one fallback photo per category")
    ap.add_argument("--limit", type=int, default=0, help="Max dish photos to generate this run")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    details = load_details() if args.images_only else generate_text(args.force)
    if args.text_only:
        return

    jobs = []
    for category, items in MENU.items():
        for name in items:
            out = DISHES_DIR / f"{slugify(name)}{IMAGE_EXT}"
            if out.exists() and not args.force:
                continue
            visual = details.get(name, {}).get("visual", "")
            jobs.append((f"{name} ({category}). {visual} {STYLE}", out))
    if args.limit:
        jobs = jobs[: args.limit]
    if args.categories:
        for category in MENU:
            out = CATEGORY_IMAGES_DIR / f"{slugify(category)}{IMAGE_EXT}"
            if not out.exists() or args.force:
                jobs.append((f"An inviting spread of {category} dishes. {STYLE}", out))
    print(f"{len(jobs)} images to generate with {IMAGE_MODEL} ({IMAGE_QUALITY}).", flush=True)
    run_jobs(jobs, args.workers)


if __name__ == "__main__":
    main()

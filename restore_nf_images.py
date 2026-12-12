"""Recupera en local los PNG originales auditados de New Foundations."""

import argparse
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from send_daily_card import DEFAULT_CARDS_FILE, NEW_FOUNDATIONS

AUDIT_FILE = Path("local_cards/original-png-audit.json")


def restore_image(image: dict, directory: Path) -> bool:
    destination = directory / image["image"]
    if destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest() != image["sha256"]:
            raise ValueError(f"El original existente no coincide con la auditoría: {destination}")
        return False

    with urlopen(image["source_png"], timeout=30) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != image["sha256"]:
        raise ValueError(f"La descarga no coincide con la auditoría: {destination.name}")
    with NamedTemporaryFile(dir=directory) as output:
        output.write(data)
        output.flush()
        try:
            os.link(output.name, destination)
        except FileExistsError:
            if hashlib.sha256(destination.read_bytes()).hexdigest() != image["sha256"]:
                raise
            return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DEFAULT_CARDS_FILE.parent)
    args = parser.parse_args()

    catalog = json.loads(DEFAULT_CARDS_FILE.read_text(encoding="utf-8"))
    audit = json.loads(AUDIT_FILE.read_text(encoding="utf-8"))
    images = [image for image in audit["images"] if image["product"] == NEW_FOUNDATIONS]
    if {(card["id"], card["image"]) for card in catalog} != {
        (image["id"], image["image"]) for image in images
    }:
        parser.error("El catálogo y la auditoría no tienen las mismas imágenes de New Foundations.")

    args.directory.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=8) as executor:
        downloaded = sum(executor.map(restore_image, images, repeat(args.directory)))
    print(f"{len(images)} PNG verificados en {args.directory} ({downloaded} recuperados)")


if __name__ == "__main__":
    main()

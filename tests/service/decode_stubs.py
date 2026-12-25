"""Decoders that misbehave, for the decode worker to run: a test puts this folder on the
worker's path."""

import os
import time
from pathlib import Path

from recon.service import importing


def read_header(path: str):
    if Path(path).stem.startswith("hang"):
        time.sleep(3600)
    if Path(path).stem.startswith("crash"):
        os._exit(7)
    return importing.read_header(path)


def sleep(seconds: float):
    time.sleep(seconds)
    return None

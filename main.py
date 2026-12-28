#!/usr/bin/env python3
"""Grader entrypoint: copy the bind receipt to /output, nothing else."""
import os
import shutil

src = "/bot/PREDICTED.json" if os.path.exists("/bot/PREDICTED.json") else "PREDICTED.json"
os.makedirs("/output", exist_ok=True)
shutil.copyfile(src, "/output/PREDICTED.json")

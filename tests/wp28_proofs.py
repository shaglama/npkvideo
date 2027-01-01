#!/usr/bin/env python3
"""WP-VID-28 (AT-VID-01, 02): what can be known without running anything.

- NIKOS proves the functions that find their way through the bytes of strangers, the clock, the order of pictures, and what happens when a decoder dies.
- Nothing works with floating point."""

from pathlib import Path

import suite

program = suite.Program(Path(__file__).with_suffix(".npk"))
program.both()
program.prove("proof_order", "proof_clock", "proof_recovery", "proof_boxes", "proof_elements", "proof_units", "proof_numbers", "proof_tiles", domains="interval")
suite.Program(Path(__file__).with_name("wp19_player.npk")).no_floats()
print("WP-28 PASS: what reads the bytes of strangers stays within them, and nothing works with floating point")

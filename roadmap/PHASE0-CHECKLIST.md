Model: Neon
Date: 2026-12-27

# `shaglama/npkvideo` Phase-0 Bootstrap Checklist

- **Upstream Repository**: `https://github.com/shaglama/npkvideo` (skeleton commit `bcd6a8dc1051e47e1c308646ee800480338c0e6e`)
- **Ecosystem Build Tier**: `Tier 3` (Linux-only)
- **Scope**: `35` Work Packages | `12` Frozen Interface Ports | `27` Acceptance Gates

## Included Blueprints
- `research/NPKVIDEO-MASTER-BLUEPRINT.md`

## Phase-0 Seeds

Each seed compiles with `npkc --extra-picky=no-wildx`, links and exits `0` at `-O0` and `-O2`. A NIKOS pass covers the calls the seed's harness makes with its fixed arguments; it does not cover every input or Nitpick's own traps (`IntOverflow`, `ShiftRange`, ...). See the header of `scripts/verify_seed.sh`.

- `src/seed/npkvideo_seed.npk`: NIKOS `0` errors, `0` warnings (`88` checks: `82` `Ok`, `6` `Unreachable`)

## Quick Verification Command
```bash
./scripts/verify_seed.sh                  # skips NIKOS, out loud, when it is not installed
./scripts/verify_seed.sh --require-nikos  # CI and before landing
```

# First-update and ordinal robustness certificates

Andrei Toma and Antonio Clim · Version 1.6.0

This supplement accompanies *Same predictions, different updates: Certifying checkpoint restoration in adaptive decision-tree populations*. It includes a reference implementation, executable examples and checks for the retained evidence in Supplementary Sections S20–S22.

## What the archive can verify

| Component | Check | Evidence boundary |
|---|---|---|
| `certificate/` | First mandatory commit, exact finite binary64 predictor equality and adjacent-swap distances under fixed or independently varying scores | Small synthetic examples and an exhaustive oracle for the short test cases. The scope is a single mandatory stage. |
| `validation/first_update/` | Fixed-score and predictor checks for the MINIMAL and LC1 cases, with comparisons against saved boundary observations | Sort comparison counts, native replay outcomes and snapshot digests are retained observations. |
| `validation/recurrence/` | The paired count contrasts and the recorded stopping conditions in S21 | Completed branches stay paired within each source. The stock and full-prefix stops and both signs of interaction remain visible. Inference for the short-prefix design is descriptive. |
| `validation/calibration/` | Scores and predictor comparisons for the four fixed pre-update LC1 development checkpoints in S22.4 | Recomputed from the two exact version 1.5.0 archives. Calibration only. |

These checks use the saved evidence, execute zero learner calls and require no network once the inputs are in place. The restart function, future prequential loss and performance of a full benchmark campaign are outside the scope of this distribution.

## Run from a fresh extraction

Use Python 3.11 or later with binary64 floats and Node.js 22 or later. A package manager and Python or JavaScript dependencies are unnecessary.

PowerShell

```powershell
py -3 -I -S -B .\verify_release.py --fixtures-only
$LASTEXITCODE
```

Linux or macOS

```sh
python3 -I -S -B ./verify_release.py --fixtures-only
printf '%s\n' "$?"
```

Expect exit code 0 and `PASS_FIXTURES_AND_SAVED_EVIDENCE`. This checks the inventory and hashes, runs the Node.js tests and reproduces the S20 and S21 saved-evidence outputs. For the four LC1 checkpoints, obtain the two archives listed below and keep them zipped in one directory. Keep that directory outside this extracted supplement.

| Required v1.5.0 archive | SHA-256 |
|---|---|
| `ANDREI_1_5_0_SOURCE_PREPARED_R2.zip` | `b7b82ec0c05a8711ce5b6779d28b1c71808e6a4102cfd71022a0f5944fa1a6f9` |
| `ANDREI_1_5_0_EVIDENCE_RIGHTS_RECORDED_R1.zip` | `8058e2327df18aca4b142090cc2a88e3ce05f1f9e9998d3ae192fc506b58e079` |

Use either [the fixed Zenodo v1.5.0 record](https://doi.org/10.5281/zenodo.23867852) or [the GitHub v1.5.0 release](https://github.com/antonioclim/decision-tree-state-transfer/releases/tag/v1.5.0).

```powershell
py -3 -I -S -B .\verify_release.py --archives ..\archives
```

```sh
python3 -I -S -B ./verify_release.py --archives ../archives
```

Replace the example path with the actual archive directory if necessary. Expect `PASS_SUPPLEMENT`, four calibration cases and zero learner calls. A changed input, missing member or calculation mismatch returns a non-zero exit code. Use `--manifest-only` for integrity checking without Node.js.

The study data and previous analyses remain cited by their version-specific records. See [Citation](CITATION.md), [provenance](PROVENANCE.md) and [rights](RIGHTS.md).

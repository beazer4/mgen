# Installation Instructions

## Quick Install

```bash
# Install the package in development mode
pip install -e .
```

This will install `iimgen` as a package, making the relative imports work correctly.

## Verify Installation

After installation, you should be able to run:

```bash
python -m iimgen --help
```

## Dependencies

The package will automatically install:
- transformers
- torch
- mido
- pretty_midi
- pydantic
- pyyaml
- tqdm
- numpy

## Troubleshooting

If you see import errors, make sure you've installed the package:
```bash
pip install -e .
```

If models fail to load, that's expected - the pipeline will automatically use fallback generators.

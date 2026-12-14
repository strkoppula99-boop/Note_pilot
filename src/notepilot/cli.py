"""Command-line interface.

Commands:
  notepilot validate FILE
  notepilot transcribe FILE [--provider fake|groq] [--allow-cloud] [--language en]
                            [--prompt TEXT] [--model M] [--fake-text FILE] [--out DIR]
  notepilot wer --ref REF.txt --hyp HYP.(txt|transcript.json) [--json]
  notepilot ledger [--json] [--recent N]
  notepilot providers
  notepilot models list | download SIZE [--yes] [--revision SHA] | verify SIZE
  notepilot benchmark --manifest M.json --model base [--model small] [--variant wav|flac|opus]
  notepilot integrity [--input REAL_RECORDING] [--out DIR]
  notepilot sysinfo

Exit codes: 0 ok, 1 other error, 2 invalid input, 3 cloud consent required,
4 quota/rate limit, 5 provider error, 6 FFmpeg problem, 7 insufficient memory,
8 local model not installed.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from notepilot import __version__
from notepilot.audio.validate import validate_media
from notepilot.config import Settings
from notepilot.errors import NotePilotError
from notepilot.evaluation.wer import compute_wer, load_text
from notepilot.ledger import Ledger
from notepilot.limits import GROQ_FREE_TIER
from notepilot.pipeline import transcribe_file, write_outputs
from notepilot.schemas import TranscriptionOptions
from notepilot.stt.registry import PROVIDERS, build_provider


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="notepilot", description="NotePilot AI - transcription foundation")
    p.add_argument("--version", action="version", version=f"notepilot {__version__}")
    p.add_argument("--data-dir", type=Path, default=None, help="Local data folder (default ./data)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="Check a media file without processing it")
    v.add_argument("file", type=Path)

    t = sub.add_parser("transcribe", help="Transcribe a recording")
    t.add_argument("file", type=Path)
    t.add_argument("--provider", choices=sorted(PROVIDERS), default="fake")
    t.add_argument("--allow-cloud", action="store_true",
                   help="Authorise sending THIS recording to a cloud provider for this run")
    t.add_argument("--model", default=None)
    t.add_argument("--language", default=None, help="ISO-639-1 code, e.g. en; default auto-detect")
    t.add_argument("--prompt", default=None, help="Vocabulary hints: names, product terms")
    t.add_argument("--fake-text", type=Path, default=None, help="(fake provider) text to return")
    t.add_argument("--out", type=Path, default=Path("output"))

    w = sub.add_parser("wer", help="Word error rate of a hypothesis against a reference")
    w.add_argument("--ref", type=Path, required=True)
    w.add_argument("--hyp", type=Path, required=True)
    w.add_argument("--json", action="store_true")

    lg = sub.add_parser("ledger", help="Show usage and cost ledger")
    lg.add_argument("--json", action="store_true")
    lg.add_argument("--recent", type=int, default=0, help="Also list the N most recent entries")

    sub.add_parser("providers", help="List providers and free-tier limits")

    m = sub.add_parser("models", help="Local model management (explicit downloads only)")
    msub = m.add_subparsers(dest="models_command", required=True)
    msub.add_parser("list", help="Show catalog, approval state and installed models")
    md = msub.add_parser("download", help="Download one approved model into ./models")
    md.add_argument("size", choices=["tiny", "base", "small"])
    md.add_argument("--revision", default=None, help="Commit hash to pin (default: current main)")
    md.add_argument("--yes", action="store_true", help="Confirm the download shown in the plan")
    mv = msub.add_parser("verify", help="Re-hash an installed model against model-info.json")
    mv.add_argument("size", choices=["tiny", "base", "small"])

    b = sub.add_parser("benchmark", help="Benchmark local models on an authorised dataset manifest")
    b.add_argument("--manifest", type=Path, required=True)
    b.add_argument("--model", action="append", required=True, choices=["tiny", "base", "small"])
    b.add_argument("--variant", choices=["wav", "flac", "opus"], default="wav",
                   help="Audio given to the model (ISS-010 comparison); default canonical WAV")
    b.add_argument("--passes", type=int, default=2, choices=[1, 2], help="1 = cold only; 2 = cold + warm")
    b.add_argument("--threads", type=int, default=None, help="CPU threads (default: physical cores)")
    b.add_argument("--out", type=Path, default=Path("eval") / "results")

    ig = sub.add_parser("integrity", help="ISS-010: check that preprocessing preserves the timeline")
    ig.add_argument("--input", type=Path, default=None, help="Optional authorised real recording")
    ig.add_argument("--out", type=Path, default=Path("eval") / "results")

    sub.add_parser("sysinfo", help="Print machine, Python, package and FFmpeg information")
    return p


def _cmd_validate(args: argparse.Namespace, settings: Settings) -> int:
    media = validate_media(args.file, settings)
    print(media.model_dump_json(indent=2))
    return 0


def _cmd_transcribe(args: argparse.Namespace, settings: Settings) -> int:
    script = args.fake_text.read_text(encoding="utf-8-sig") if args.fake_text else None
    provider = build_provider(args.provider, allow_cloud=args.allow_cloud, fake_script=script, settings=settings)
    if provider.is_cloud:
        print(f"NOTICE: audio from '{args.file.name}' will be sent to {provider.name} (cloud) "
              "because --allow-cloud was given.", file=sys.stderr)
    options = TranscriptionOptions(model=args.model, language=args.language, prompt=args.prompt)
    ledger = Ledger(settings.ledger_path)
    result = transcribe_file(args.file, provider, settings, ledger, options)
    json_path, md_path = write_outputs(result, args.out)
    t = result.transcript
    print(f"{'Cache hit' if result.cache_hit else 'Transcribed'}: {t.source.file_name}")
    print(f"  provider={t.provider_run.provider} model={t.provider_run.model} "
          f"segments={len(t.segments)} duration={t.duration_seconds:.1f}s")
    print(f"  {json_path}\n  {md_path}")
    return 0


def _cmd_wer(args: argparse.Namespace, settings: Settings) -> int:
    result = compute_wer(load_text(args.ref), load_text(args.hyp))
    if args.json:
        print(result.model_dump_json(indent=2))
    else:
        print(f"WER {result.wer:.2%}  CER {result.cer:.2%}  "
              f"(S={result.substitutions} D={result.deletions} I={result.insertions} "
              f"ref_words={result.reference_words}, normalisation={result.normalisation})")
    return 0


def _cmd_ledger(args: argparse.Namespace, settings: Settings) -> int:
    ledger = Ledger(settings.ledger_path)
    summary = ledger.summary()
    recent = ledger.entries(args.recent) if args.recent else []
    if args.json:
        print(json.dumps({"summary": summary, "recent": recent}, indent=2))
        return 0
    if not summary:
        print("Ledger is empty.")
    for row in summary:
        print(f"{row['provider']}/{row['model']} [{row['status']}] runs={row['runs']} "
              f"audio_h={row['audio_hours']} billed_h={row['billed_hours']} "
              f"est_if_billed=${row['est_usd_if_billed']} actual=${row['actual_usd']}")
    for row in recent:
        print(f"  {row['ts']} {row['provider']} {row['status']} {row['audio_seconds']:.1f}s {row['note'] or ''}")
    return 0


def _cmd_providers(args: argparse.Namespace, settings: Settings) -> int:
    for name, meta in PROVIDERS.items():
        print(f"{name:6} {'cloud' if meta['is_cloud'] else 'local'}  {meta['description']}")
    for model, lim in GROQ_FREE_TIER.items():
        print(f"  groq/{model}: {lim.requests_per_minute} RPM, {lim.requests_per_day} RPD, "
              f"{lim.audio_seconds_per_hour} audio s/h, {lim.audio_seconds_per_day} audio s/day "
              f"(source {lim.source}, checked {lim.verified_on})")
    return 0


def _cmd_models(args: argparse.Namespace, settings: Settings) -> int:
    from notepilot import localmodels

    if args.models_command == "list":
        for row in localmodels.installed_models(settings):
            state = f"installed rev {row['revision'][:12]} ({row['total_bytes'] / 1e6:.1f} MB)" if row["installed"] \
                else "not installed"
            print(f"{row['size']:6} {row['repo_id']:32} ~{row['expected_download_mb']:g} MB  "
                  f"approved={row['approved']}  {state}")
        return 0
    if args.models_command == "verify":
        info = localmodels.verify_model(settings, args.size)
        print(f"OK: {info['repo_id']}@{info['revision']} - {len(info['files'])} files match model-info.json")
        return 0
    entry = localmodels.catalog_entry(args.size)
    if not entry.approved:
        localmodels.download_model(settings, args.size, confirmed=False)  # raises with the approval message
    plan = localmodels.plan_download(args.size, args.revision)
    print(f"Download plan: {plan['repo_id']} @ {plan['revision']} ({plan['licence']})")
    for f in plan["files"]:
        print(f"  {f['name']:20} {f['bytes'] / 1e6:9.1f} MB")
    print(f"  total {plan['total_bytes'] / 1e6:.1f} MB -> {localmodels.model_dir(settings, args.size)}")
    if not args.yes:
        print("Nothing downloaded. Re-run with --yes to confirm.")
        return 0
    info = localmodels.download_model(settings, args.size, confirmed=True, plan=plan)
    print(f"Installed {info['repo_id']}@{info['revision']} ({info['total_bytes'] / 1e6:.1f} MB); "
          "provenance in model-info.json")
    return 0


def _cmd_benchmark(args: argparse.Namespace, settings: Settings) -> int:
    from notepilot.evaluation.benchmark import run_benchmark

    overrides = {"cpu_threads": args.threads} if args.threads else None
    jp, mp = run_benchmark(args.manifest, args.model, settings, variant=args.variant, passes=args.passes,
                           out_dir=args.out, config_overrides=overrides)
    print(f"Benchmark report:\n  {jp}\n  {mp}")
    return 0


def _cmd_integrity(args: argparse.Namespace, settings: Settings) -> int:
    from notepilot.evaluation.audio_integrity import run_integrity

    jp, mp = run_integrity(settings, args.out, args.input)
    print(f"Integrity report:\n  {jp}\n  {mp}")
    return 0


def _cmd_sysinfo(args: argparse.Namespace, settings: Settings) -> int:
    from notepilot.evaluation.benchmark import machine_info

    print(json.dumps(machine_info(settings), indent=2))
    return 0


_COMMANDS = {
    "validate": _cmd_validate,
    "transcribe": _cmd_transcribe,
    "wer": _cmd_wer,
    "ledger": _cmd_ledger,
    "providers": _cmd_providers,
    "models": _cmd_models,
    "benchmark": _cmd_benchmark,
    "integrity": _cmd_integrity,
    "sysinfo": _cmd_sysinfo,
}


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = Settings.from_env(args.data_dir)
    try:
        return _COMMANDS[args.command](args, settings)
    except NotePilotError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return exc.exit_code
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

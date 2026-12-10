# Benchmark datasets

Each dataset is a folder with audio files, reference transcripts and `manifest.json`.
Audio files are not committed to Git (see `.gitignore`). Results go to `eval/results/` (also not committed).

## Rules

- Only recordings you are authorised to use, with consent from every speaker. No employer meetings. No confidential content.
- Reference transcripts must be checked by hand against the audio, word by word, before the benchmark is run.
- Do not change a reference after results exist for it; create a new dataset version instead.

## Required coverage (Review 006)

| Category | Suggested item |
|---|---|
| clear-english | 1-3 min, one speaker, quiet room |
| indian-accent | 1-3 min, Indian-accented English |
| technical-terms | 1-3 min with product and technical names; list them in `terms` |
| multi-speaker | 2-5 min, two or more speakers |
| background-noise | 1-3 min with fan, traffic or cafe noise |
| silent | 60 s with no speech (reference = null, speech_regions = []) |
| extended-pauses | 1-3 min speech with pauses of 10-30 s; mark the speech regions |

One recording may cover several categories.

A silent clip with a low noise floor can be made with the project's portable FFmpeg:

```
tools\ffmpeg\<build>\bin\ffmpeg.exe -f lavfi -i "anoisesrc=d=60:c=pink:a=0.002" -ar 16000 -ac 1 eval\datasets\pilot\silent.wav
```

## Manifest fields

See `example/manifest.example.json`. `speech_regions` are [start, end] seconds of speech in the reference
(used for hallucinated and missing speech). `timestamp_marks` are words or short phrases with the time
(seconds) at which they start, measured by hand (used for timestamp accuracy). Both are optional per item
but should be filled for at least two items.

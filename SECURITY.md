# Security Policy

## Reporting a vulnerability

Please do **not** open a public issue for security problems. Use GitHub's
**Security → Report a vulnerability** (private advisory) on this repository, or
contact the maintainer privately. Include reproduction steps and the affected
version. You can expect an initial reply within a few days.

## Secrets in this repository

- **No API keys are shipped.** Local speech recognition is the default and needs
  no key. The optional cloud API key is stored locally in `API_KEY.txt` (next to
  the executable / project root), which is listed in `.gitignore`.
- `API_KEY.example.txt` is a template only.
- `src/config.yaml` is a local runtime file and is git-ignored; the tracked
  default is `src/config.example.yaml`.
- CI and `scripts/check_secrets.py` scan every file that would be committed for
  common key formats (`gsk_`, `sk-`, `xai-`, `AIza`, GitHub/Hugging Face tokens,
  private key blocks) and fail on runtime files such as `API_KEY.txt`.

If you believe a key was committed or shared:

1. **Revoke and rotate it immediately** with the provider (for Groq:
   <https://console.groq.com/keys>). Deleting the file or commit is not enough —
   assume any exposed key is compromised.
2. Remove the secret from the working tree and from git history (for example
   with `git filter-repo`), force-push the cleaned history, and tell collaborators
   to re-clone.
3. Run `python scripts/check_secrets.py` and confirm it is clean.

## Model downloads

Models are downloaded only from official Hugging Face repositories under
[`handy-computer`](https://huggingface.co/handy-computer) over HTTPS. Every file
is checked against a pinned size and SHA-256 in `src/local_models.py`; a
mismatch deletes the partial file and reports an error.

## Local data

- Audio is processed locally by default. Nothing is sent anywhere unless you
  explicitly enable the cloud API backend.
- Every take is saved to `unsent_recordings/` (rolling buffer, 5 files by
  default) as a crash-safe backup. Disable or reduce it with
  `misc.unsent_keep`.
- Successfully inserted transcriptions are kept locally in `history.jsonl`
  (last 200 entries) so they can be copied again from the tray menu
  («История диктовок» → «Очистить историю» removes the file). Both
  `history.jsonl` and `unsent_recordings/` are git-ignored.
- Logs (`logs/flow.log`, `logs/errors.log`) scrub API keys, bearer tokens and
  proxy credentials, but may still contain dictation text. Do not attach logs
  publicly without reviewing them first.
- The app has no telemetry and makes no network requests except: downloading a
  model you requested, and (only if you enable the cloud backend) sending audio
  to the API server you configured.

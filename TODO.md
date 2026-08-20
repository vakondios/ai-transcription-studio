# TODO

## Transcription providers
- [ ] Speaker diarization for OpenAI and Amazon (currently AssemblyAI only)
- [ ] Configurable speech models per provider
- [ ] Local Faster-Whisper integration (offline mode)

## Capture
- [ ] Real-time / streaming transcription while recording
- [ ] System audio loopback auto-setup (virtual audio cable detection/install guidance)
- [ ] PyAudioWPatch loopback capture on Windows

## Workspace
- [ ] Transcript editing in the Workspace tab
- [ ] Per-segment language tagging for mixed-language audio
- [ ] Search inside transcripts (not only file names/comments)

## Platform & packaging
- [ ] Cross-platform packaging (macOS, Linux)
- [ ] Reduce bundle size (~380 MB currently due to PySide6 + AWS SDK)

## Repo hygiene
- [ ] GitHub Actions CI (pytest on push)
- [ ] CONTRIBUTING.md and CODE_OF_CONDUCT.md
- [ ] Screenshots in README
- [ ] GitHub release with packaged executable

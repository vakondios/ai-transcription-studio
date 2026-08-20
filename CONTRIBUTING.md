# Contributing to AI Transcription Studio

Thank you for your interest in contributing to AI Transcription Studio! This document provides guidelines for contributing to the project.

## Getting Started

1. **Fork the repository** on GitHub.
2. **Clone your fork**:
   ```powershell
   git clone https://github.com/YOUR_USERNAME/ai-transcription-studio.git
   cd ai-transcription-studio
   ```
3. **Set up the development environment**:
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -e ".[dev]"
   ```
4. **Create a branch** for your change:
   ```powershell
   git checkout -b feature/my-change
   ```

## Development Guidelines

### Code Style
- Follow PEP 8 conventions.
- Use type hints where practical.
- Keep changes minimal and focused — one concern per pull request.
- Match the existing code style (no external linters are enforced yet).

### Project Structure
- `transcription_studio/models.py` — data models
- `transcription_studio/services.py` — business logic (recording, transcription providers, media, summary)
- `transcription_studio/ui.py` — PySide6 GUI
- `transcription_studio/exporters.py` — TXT/SRT/DOCX export
- `tests/` — pytest test suite

### Adding a Transcription Provider
1. Create a new service class in `services.py` following the pattern of `TranscriptionService` / `AmazonTranscriptionService` / `AssemblyAITranscriptionService`.
2. Accept credentials as parameters (never read env vars directly in the service — the UI passes settings values).
3. Add the provider to the dropdown and settings page in `ui.py`, with provider-specific field visibility.
4. Add validation tests in `tests/test_models.py`.

### Testing
Run the full test suite before submitting:
```powershell
python -m pytest
```
All tests must pass. Add tests for new functionality.

### Documentation
- Update `README.md` for user-facing changes.
- Update `TECHNICAL_DOCUMENTATION.md` for architectural or service-layer changes.
- Update `claude.md` if project structure or conventions change.

## Submitting Changes

1. Ensure all tests pass (`python -m pytest`).
2. Verify the app builds: `.\build_windows.ps1` (for packaging changes).
3. Commit with a clear, concise message describing the change.
4. Push to your fork and open a **Pull Request** against `main`.
5. In the PR description, explain:
   - What changed and why
   - How it was tested
   - Any breaking changes or migration steps

## Reporting Issues

Open a GitHub issue with:
- Steps to reproduce
- Expected vs actual behavior
- Windows version and app version
- Relevant error messages or screenshots
- Which transcription provider was in use (if applicable)

## Security

- **Never commit API keys, tokens, or credentials.** The app stores them in QSettings (user registry), not in source code.
- If you discover a security vulnerability, please report it privately rather than opening a public issue.

## Code of Conduct

All contributors must follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## License

By contributing, you agree that your contributions will be licensed under the [MIT License](LICENSE).

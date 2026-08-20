try:
    from .ui import run
except ImportError:
    from transcription_studio.ui import run


def main() -> int:
    return run()


if __name__ == "__main__":
    raise SystemExit(main())

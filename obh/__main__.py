from .cli import main

if __name__ == "__main__":  # guard needed for Windows multiprocessing (spawn)
    raise SystemExit(main())

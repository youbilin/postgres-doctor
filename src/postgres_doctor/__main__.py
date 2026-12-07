"""Module entrypoint for `python -m postgres_doctor`."""

from postgres_doctor.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

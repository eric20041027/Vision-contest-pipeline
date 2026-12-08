"""Allow ``python -m mlverify`` wherever the ``mlverify`` console script is not on PATH.

Same app, same VERDICT lines and exit codes as the ``mlverify`` entry point.
"""

from mlverify.cli import main

if __name__ == "__main__":
    main()

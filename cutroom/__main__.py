"""python -m cutroom VERB [ARGS...]: the cutroom command, which cli/cutroom runs."""
import sys

from cutroom.cli import main

sys.exit(main(sys.argv[1:]))

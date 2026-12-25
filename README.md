# Hotel day operator

Run with Python 3.10 or later. No packages to install. In a terminal, run `python -m unittest test_v5` to exercise the simulated API. Then run `python hotel_v5.py`. Paste only the private hotel key at the hidden prompt. Start a practice day on the website and press Enter here immediately. Check that the Bookings line shows all pages and no missing pages. Watch for missing room requirements or a notice. Use a fresh run for every new day. Only use `python hotel_v5.py --resume` after an interruption in the SAME V5 day. Never start two instances together.

## Design

The program reads the paginated booking snapshot, applies newer events in order, checks live rooms, then plans assignments using minimum-cost matching. It considers upcoming arrivals to preserve scarce rooms. Wheelchair comments require floor 1 and bigger-bed comments require at least a double. If the report still lacks a room type, it logs a fallback and favors larger rooms. This cannot guarantee suitability. Replies use topic rules. Repair and cleaning queues limit staff assignments. A local checkpoint tracks the cursor and work. Server errors, uncertain POST outcomes and unfamiliar language can still require attention.

## Notices

The known inspection format triggers automatic relocation, priority cleaning and a timed hold. Other notices require manual review. Read the full text and deadline. Enter commands in the terminal. Use show for occupancy, notice to repeat the instruction, move B1 204 for a justified move, block 301 302 to exclude rooms from automatic allocation and jobs, unblock 301 302 to release them, clean 201 for a dirty vacancy, repair 204 to queue work, and allow B1 101 102 to restrict an arrival. Pause automatic actions with pause and restart with resume. The timer continues. Use ack only after verifying the result. It clears the local alert only.

## Submission

Only commit the Python code, tests, README and .gitignore. Never commit local checkpoints, logs, screenshots or credentials. Give the reviewer access to the repository. Explain the practice result for the version actually run, the notice and how you responded. The live API and final score are not verified by offline tests.

## now
- new command `snippets <name>` that prints out cheat-sheet notes for various topics (the `name` argument). For now, just implement one topic; `snippets paths` that prints out example pathes to workspace user directory, filestore, repos, and other common places. The problem this solves is that I always forget the file structure, and when to use "dbfs:/" vs "/dbfs/" vs "/".

## later
- `sql --out <csv_path>` only writes first chunk, and doesn't handle paginated response, though undecided on how to handle cleanly

## now
- new `propagate-file <profile> <databricks_path> <profile_list>` command, that takes one profile and one databricks path, and writes/overwrites that file in the other workspaces mentioned in `profile_list`. Example: `sleepybricks propagate-file dev /Users/dingus@bingus.com/my_notebook "qa,stg"` would take the specified `my_notebook` file and write it to the `qa` and `stg` workspaces, and if already exists, overwrite them. the command should log out wether it wrote a new file or had to overwrite an existing file.

## later
- `sql --out <csv_path>` only writes first chunk, and doesn't handle paginated response, though undecided on how to handle cleanly

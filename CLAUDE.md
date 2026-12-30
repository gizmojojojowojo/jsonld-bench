# Instructions for Claude

## Commit authorship

Every commit in this repository is authored by the owner, with Claude as co-author:

- Before committing, set the author for this clone:
  `git config user.name "Joe Unhammer"` and
  `git config user.email "84601084+gizmojojojowojo@users.noreply.github.com"`.
- Never pass `-c user.name=Claude`, `--author="Claude ..."` or any other override that makes Claude the author.
- End each commit message with a `Co-Authored-By: Claude ...` trailer (and any other attribution lines the session asks for).
- Before pushing, check with `git log -1 --format='%an <%ae>'` that the author is `Joe Unhammer <84601084+gizmojojojowojo@users.noreply.github.com>`.

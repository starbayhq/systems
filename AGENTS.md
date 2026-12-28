# Working on Systems

## Commit messages

Write every commit as `type(scope): summary`.

- **Type:** `feat`, `fix`, `docs`, `test`, `perf`, `refactor` or `chore`, for the main purpose of the change.
- **Scope:** the subject the change is about, in lowercase and usually one word. Common ones here are `panel`, `desktop`, `overview`, `tasks`, `insights`, `sampling`, `traffic`, `history`, `storage` and `gpu`. Reuse one before adding another. Don't use file names or issue numbers.
- Leave the scope out only when the change covers the whole repo or no single subject fits.
- **Summary:** start with a lowercase imperative verb, such as `add`, `record` or `remove`. Be specific and concise. Keep the case of names and acronyms, and don't end with a period.
- When the reason isn't obvious, explain it in a body after a blank line.

Examples:

- `perf(tasks): reuse process readings across refreshes`
- `fix(panel): keep the footer visible when opening Insights`
- `test(traffic): check download totals across sleep and resume`
- `docs(storage): explain when Systems can unmount a drive`

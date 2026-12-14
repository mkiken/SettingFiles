# Browser Review

Before opening the browser, tell the user which plan file to review and what to
check. Use a dedicated plan artifact, not an unrelated or newest file, and keep
the viewer open until the user says review is finished.

`mdv` walks upward from a requested port when needed. Never search for a free
port first. Parse the real URL printed on startup instead of assuming the port:

```bash
mdv -d -n -q <path> 2>&1 | grep -o 'http://127\.0\.0\.1:[0-9]*'
```

Plan pages should use a 1600px content width. Before starting `mdv`, copy the
configured `MDV_CSS` stylesheet (or `.mdv.css` from the served root when
`MDV_CSS` is unset) to a session-owned CSS file, append
`:root { --mdv-max-width: 1600px; }`, and pass it with `-c <css-file>`. This
keeps the existing theme rules while widening the document. Keep the CSS file
until the viewer stops; do not edit the shared stylesheet. Creating only a
`.mdv.css` may not work because `MDV_CSS` takes precedence.

For a small self-contained directory, run `mdv -d -n -q <directory>`, parse the
printed port, and stop that instance with `mdv stop --port <parsed-port>` after
the user finishes. Never close it on a timer.
